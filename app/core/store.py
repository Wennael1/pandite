"""Stockage SQLite unique du serveur : cache, quotas, santé des sites, historique.

- cache : réponses d'API réutilisées pendant un TTL (GitHub, XposedOrNot… limités par IP du serveur,
  donc partagés entre tous les visiteurs) ;
- quota : fenêtres de comptage pour ne jamais dépasser une limite d'API gratuite ;
- site_health : sites toujours sans réponse (sautés un temps) et sites « non fiables » (témoin négatif) ;
- history : requêtes passées (cible, type, durée, résumé), sans le détail des résultats ; chaque
  visiteur ne voit que les siennes (rattachées à sa session). Conservées HISTORY_DAYS jours (RGPD,
  minimisation), effaçables à tout moment par le visiteur (« Effacer mes données »).

sqlite3 est synchrone : les appels passent par asyncio.to_thread (une connexion par appel).
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from app.core.config import DATA_DIR, HISTORY_DAYS

DB_PATH = Path(os.environ.get("PANDITE_DB", str(DATA_DIR / "pandite.db")))

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (module TEXT, key TEXT, value_json TEXT, expires_at REAL,
                                  PRIMARY KEY (module, key));
CREATE TABLE IF NOT EXISTS quota (name TEXT PRIMARY KEY, window_start REAL, count INTEGER);
CREATE TABLE IF NOT EXISTS site_health (module TEXT, site TEXT, consecutive_unknown INTEGER DEFAULT 0,
                                        searches TEXT DEFAULT '[]', last_ok REAL, last_try REAL,
                                        unreliable INTEGER DEFAULT 0, witness_at REAL,
                                        PRIMARY KEY (module, site));
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, query TEXT, type TEXT,
                                    started_at REAL, duration REAL, summary_json TEXT);
"""


_initialised: set[Path] = set()


_init_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH not in _initialised:  # base créée à la première utilisation (scripts, tests)
        # un seul thread crée la base : sinon « database is locked » quand plusieurs requêtes arrivent ensemble
        with _init_lock:
            if DB_PATH not in _initialised:
                with sqlite3.connect(DB_PATH, timeout=10) as con:
                    con.execute("PRAGMA journal_mode=WAL")
                    con.executescript(SCHEMA)
                _initialised.add(DB_PATH)
    return sqlite3.connect(DB_PATH, timeout=10)


def init() -> None:
    with _connect() as con:
        con.executescript(SCHEMA)
    purge()


def purge(now: float | None = None) -> None:
    """Supprime l'historique plus ancien que HISTORY_DAYS et le cache expiré."""
    now = time.time() if now is None else now
    with _connect() as con:
        con.execute("DELETE FROM history WHERE started_at < ?", (now - HISTORY_DAYS * 86400,))
        con.execute("DELETE FROM cache WHERE expires_at < ?", (now,))


async def run(fn, *args):
    return await asyncio.to_thread(fn, *args)


# --- cache ---
def _cache_get(module: str, key: str) -> Any:
    with _connect() as con:
        row = con.execute("SELECT value_json, expires_at FROM cache WHERE module=? AND key=?", (module, key)).fetchone()
    if not row or row[1] < time.time():
        return None
    return json.loads(row[0])


def _cache_set(module: str, key: str, value: Any, ttl: float) -> None:
    with _connect() as con:
        con.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?)",
                    (module, key, json.dumps(value), time.time() + ttl))


async def cache_get(module: str, key: str) -> Any:
    return await run(_cache_get, module, key)


async def cache_set(module: str, key: str, value: Any, ttl: float) -> None:
    await run(_cache_set, module, key, value, ttl)


# --- quotas ---
def _take_quota(name: str, limit: int, per: float) -> bool:
    now = time.time()
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT window_start, count FROM quota WHERE name=?", (name,)).fetchone()
        if not row or now - row[0] >= per:
            con.execute("INSERT OR REPLACE INTO quota VALUES (?, ?, 1)", (name, now))
            return True
        if row[1] >= limit:
            return False
        con.execute("UPDATE quota SET count = count + 1 WHERE name=?", (name,))
        return True


async def take_quota(name: str, limit: int, per: float) -> bool:
    """True si une requête est encore permise dans la fenêtre courante (et la compte)."""
    return await run(_take_quota, name, limit, per)


# --- historique ---
def _history_add(sid: str, query: str, type_: str, started_at: float, duration: float, summary: dict) -> None:
    with _connect() as con:
        con.execute("INSERT INTO history (sid, query, type, started_at, duration, summary_json) VALUES (?, ?, ?, ?, ?, ?)",
                    (sid, query, type_, started_at, duration, json.dumps(summary)))
        con.execute("DELETE FROM history WHERE started_at < ?", (time.time() - HISTORY_DAYS * 86400,))


async def history_add(sid: str, query: str, type_: str, started_at: float, duration: float, summary: dict) -> None:
    await run(_history_add, sid, query, type_, started_at, duration, summary)


def _history_list(sid: str, limit: int) -> list[dict]:
    with _connect() as con:
        rows = con.execute("SELECT id, query, type, started_at, duration, summary_json FROM history "
                           "WHERE sid=? ORDER BY id DESC LIMIT ?", (sid, limit)).fetchall()
    return [{"id": r[0], "query": r[1], "type": r[2], "started_at": r[3], "duration": r[4],
             "summary": json.loads(r[5] or "{}")} for r in rows]


async def history_list(sid: str, limit: int = 50) -> list[dict]:
    return await run(_history_list, sid, limit)


def _history_delete(sid: str) -> None:
    with _connect() as con:
        con.execute("DELETE FROM history WHERE sid=?", (sid,))


async def history_delete(sid: str) -> None:
    """Droit à l'effacement : toutes les recherches de CE visiteur."""
    await run(_history_delete, sid)


def connect() -> sqlite3.Connection:
    """Accès direct pour app/core/health.py (même base)."""
    return _connect()
