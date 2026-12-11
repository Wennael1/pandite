"""Stockage SQLite unique du serveur : cache, quotas, santé des sites, historique.

- cache : réponses réutilisées pendant un TTL, isolées par session lors d'une demande visiteur ;
- quota : fenêtres de comptage pour ne jamais dépasser une limite d'API gratuite ;
- site_health : sites toujours sans réponse (sautés un temps) et sites « non fiables » (témoin négatif) ;
- reviews : relecture de l'analyste par résultat (validé / faux positif, motif, note), clé stable du résultat ;
- captures : preuves capturées à la demande (PNG + HTML, SHA-256, heure UTC), par session ;
- dossier : notes du dossier et fiche de cadrage (objectif, base légale, consentement, destinataire, fin) ;
- ai_audit : métadonnées des envois IA, par session, avec la durée de conservation de l'historique ;
- history : requêtes passées (cible, type, durée, résumé), avec le journal d'audit de la collecte
  (audit.py) et un relevé minimal des observations (clé stable, existe, niveau, URL, empreinte des données)
  qui sert à comparer deux recherches ; chaque visiteur ne voit que les siennes (rattachées à sa session).
  Conservées HISTORY_DAYS jours (RGPD, minimisation), effaçables à tout moment (« Effacer mes données »).

sqlite3 est synchrone : les appels passent par asyncio.to_thread (une connexion par appel).
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

from cryptography.fernet import InvalidToken

from app.core.audit import record_cache_hit
from app.core.config import DATA_DIR, HISTORY_DAYS
from app.core.exclusions import excluded_site
from app.core.models import Result
from app.core import investigation_storage as inv
from app.core.sessions import _cipher, current_session
from app.core.status import INFO_MODULES, LINK_MODULES

DB_PATH = Path(os.environ.get("PANDITE_DB", str(DATA_DIR / "pandite.db")))

CACHE_SCHEMA = """CREATE TABLE IF NOT EXISTS cache (
    sid TEXT NOT NULL, module TEXT, key TEXT, value_json TEXT, expires_at REAL,
    PRIMARY KEY (sid, module, key))"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS access_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1), salt BLOB NOT NULL, password_hash BLOB NOT NULL,
    enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS access_sessions (token_hash BLOB PRIMARY KEY, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS access_failures (
    ip TEXT PRIMARY KEY, failures INTEGER NOT NULL, blocked_until REAL NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS quota (name TEXT PRIMARY KEY, window_start REAL, count INTEGER);
CREATE TABLE IF NOT EXISTS site_health (module TEXT, site TEXT, consecutive_unknown INTEGER DEFAULT 0,
                                        searches TEXT DEFAULT '[]', last_ok REAL, last_try REAL,
                                        unreliable INTEGER DEFAULT 0, witness_at REAL,
                                        PRIMARY KEY (module, site));
CREATE TABLE IF NOT EXISTS site_health_samples (
    module TEXT NOT NULL, site TEXT NOT NULL, collected REAL NOT NULL,
    status TEXT NOT NULL, latency REAL NOT NULL,
    FOREIGN KEY (module, site) REFERENCES site_health (module, site));
CREATE INDEX IF NOT EXISTS site_health_samples_collected ON site_health_samples (collected);
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, query TEXT, type TEXT,
                                    started_at REAL, duration REAL, summary_json TEXT);
CREATE TABLE IF NOT EXISTS personas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT NOT NULL, profile_json TEXT NOT NULL,
    objective TEXT NOT NULL, investigation TEXT NOT NULL, end_date TEXT NOT NULL, journal_json TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS personas_sid ON personas (sid);
CREATE TABLE IF NOT EXISTS reviews (
    sid TEXT NOT NULL, key TEXT NOT NULL, verdict TEXT, reason TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL, PRIMARY KEY (sid, key));
CREATE TABLE IF NOT EXISTS dossier (sid TEXT PRIMARY KEY, data_json TEXT NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT NOT NULL, result_key TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL, png BLOB NOT NULL, html BLOB NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS captures_sid ON captures (sid);
CREATE TABLE IF NOT EXISTS ai_audit (
    id INTEGER PRIMARY KEY, sid TEXT NOT NULL, created REAL NOT NULL, meta_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ai_audit_sid ON ai_audit (sid, id);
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
                    con.execute("PRAGMA secure_delete=ON")
                    con.executescript(SCHEMA + inv.SCHEMA)
                    if not any(c[1] == "data_json" for c in con.execute("PRAGMA table_info(personas)")):
                        con.execute("ALTER TABLE personas ADD COLUMN data_json TEXT NOT NULL DEFAULT '{}'")
                    con.execute("BEGIN IMMEDIATE")
                    columns = con.execute("PRAGMA table_info(cache)").fetchall()
                    if columns and not any(c[1] == "sid" for c in columns):
                        # Les anciennes réponses n'ont pas de propriétaire fiable.
                        con.execute("DROP TABLE cache")
                    con.execute(CACHE_SCHEMA)
                    if not any(c[1] == "dossier_id" for c in con.execute("PRAGMA table_info(captures)")):
                        con.execute("ALTER TABLE captures ADD COLUMN dossier_id TEXT REFERENCES investigations(id) ON DELETE CASCADE")
                    if not any(c[1] == "history_id" for c in con.execute("PRAGMA table_info(captures)")):
                        con.execute("ALTER TABLE captures ADD COLUMN history_id INTEGER REFERENCES history(id) ON DELETE CASCADE")
                    con.execute("CREATE INDEX IF NOT EXISTS captures_dossier ON captures(dossier_id)")
                    con.execute("CREATE INDEX IF NOT EXISTS captures_history ON captures(history_id)")
                    history = {c[1] for c in con.execute("PRAGMA table_info(history)").fetchall()}
                    for column, kind in (("audit_json", "TEXT"), ("observations_json", "TEXT"),
                                         ("cancelled", "INTEGER NOT NULL DEFAULT 0"), ("relaunch_json", "TEXT")):
                        if column not in history:
                            con.execute(f"ALTER TABLE history ADD COLUMN {column} {kind}")
                    for column in ("audit_json", "observations_json", "relaunch_json"):
                        for row_id, value in con.execute(
                            f"SELECT id, {column} FROM history WHERE typeof({column})='text'"
                        ).fetchall():
                            con.execute(f"UPDATE history SET {column}=? WHERE id=?", (inv.seal(json.loads(value)), row_id))
                    for sid, value in con.execute("SELECT sid, data_json FROM dossier WHERE typeof(data_json)='text'"):
                        con.execute("UPDATE dossier SET data_json=? WHERE sid=?", (inv.seal(json.loads(value)), sid))
                    for sid, key, verdict, reason, note in con.execute(
                        "SELECT sid, key, verdict, reason, note FROM reviews WHERE typeof(note)='text'"
                    ).fetchall():
                        con.execute("UPDATE reviews SET key=?, verdict=NULL, reason='', note=? WHERE sid=? AND key=?",
                                    (_private_key(sid, key), inv.seal((key, verdict, reason, note)), sid, key))
                    for sid, module, key, value in con.execute(
                        "SELECT sid, module, key, value_json FROM cache WHERE typeof(value_json)='text'"
                    ).fetchall():
                        con.execute("UPDATE cache SET key=?, value_json=? WHERE sid=? AND module=? AND key=?",
                                    (_private_key(sid, key), inv.seal(json.loads(value)), sid, module, key))
                    for cid, key, meta, png, html in con.execute(
                        "SELECT id, result_key, meta_json, png, html FROM captures WHERE typeof(meta_json)='text'"
                    ):
                        cipher = _cipher()
                        con.execute("UPDATE captures SET result_key='', meta_json=?, png=?, html=? WHERE id=?",
                                    (inv.seal({**json.loads(meta), "result_key": key}), cipher.encrypt(png),
                                     cipher.encrypt(html), cid))
                    con.commit()
                    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                _initialised.add(DB_PATH)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA secure_delete=ON")
    return con


def init() -> None:
    with _connect() as con:
        con.executescript(SCHEMA)
    purge()


def purge(now: float | None = None) -> None:
    """Supprime l'historique ancien, les personas, le cache et les connexions expirées."""
    now = time.time() if now is None else now
    with _connect() as con:
        con.execute("DELETE FROM site_health_samples WHERE collected < ?", (now - SITE_HEALTH_DAYS * 86400,))
        cutoff = now - HISTORY_DAYS * 86400
        con.execute("DELETE FROM investigations WHERE COALESCE(archived_at, updated_at) < ?", (cutoff,))
        expired = {}
        for sid, history_id in con.execute("SELECT sid, id FROM history WHERE started_at < ?", (cutoff,)):
            expired.setdefault(sid, set()).add(history_id)
        inv.remove_searches(con, expired)
        con.execute("DELETE FROM ai_audit WHERE created < ?", (now - HISTORY_DAYS * 86400,))
        # La date de fin est incluse, jusqu'à la fin de la journée UTC.
        con.execute("DELETE FROM personas WHERE unixepoch(end_date) + 86400 < ?", (now - HISTORY_DAYS * 86400,))
        con.execute("DELETE FROM reviews WHERE updated_at < ?", (now - HISTORY_DAYS * 86400,))
        con.execute("DELETE FROM dossier WHERE updated_at < ?", (now - HISTORY_DAYS * 86400,))
        con.execute("DELETE FROM captures WHERE created < ?", (now - HISTORY_DAYS * 86400,))
        con.execute("DELETE FROM cache WHERE expires_at < ?", (now,))
        con.execute("DELETE FROM access_sessions WHERE expires_at <= ?", (now,))
        con.execute("DELETE FROM access_failures WHERE expires_at <= ?", (now,))
        con.commit()
        con.execute("PRAGMA wal_checkpoint(PASSIVE)")


async def run(fn, *args):
    return await asyncio.to_thread(fn, *args)


async def _write(fn, *args):
    task = asyncio.create_task(run(fn, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Le thread SQLite peut encore écrire après la déconnexion du navigateur.
        await asyncio.gather(task, return_exceptions=True)
        raise


# --- cache ---
def _private_key(sid: str, key: str) -> str:
    return sha256(f"{sid}\0{key}".encode()).hexdigest()


def _cache_get(sid: str, module: str, key: str) -> Any:
    with _connect() as con:
        row = con.execute("SELECT value_json, expires_at FROM cache WHERE sid=? AND module=? AND key=?",
                          (sid, module, _private_key(sid, key))).fetchone()
    if not row or row[1] < time.time():
        return None
    try:
        return inv.unseal(row[0])
    except InvalidToken:
        # Une entrée de cache illisible se recalcule sans interrompre la recherche.
        return None


def _cache_set(sid: str, module: str, key: str, value: Any, ttl: float) -> None:
    with _connect() as con:
        con.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?, ?)",
                    (sid, module, _private_key(sid, key), inv.seal(value), time.time() + ttl))


async def cache_get(module: str, key: str) -> Any:
    session = current_session()
    value = await run(_cache_get, session.sid if session else "", module, key)
    if value is not None:
        record_cache_hit(module, key)  # journal d'audit : réponse relue, pas collectée à nouveau
    return value


async def cache_set(module: str, key: str, value: Any, ttl: float) -> None:
    session = current_session()
    if session:
        ttl = min(ttl, HISTORY_DAYS * 86400)
    await _write(_cache_set, session.sid if session else "", module, key, value, ttl)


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
    return await _write(_take_quota, name, limit, per)


# --- santé des sites ---
SITE_HEALTH_DAYS = 7


def _record_site_health(module: str, samples: list[tuple[str, str, float]], now: float) -> None:
    with _connect() as con:
        con.executemany("""
            INSERT INTO site_health (module, site, consecutive_unknown, last_ok, last_try)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (module, site) DO UPDATE SET
                consecutive_unknown = CASE WHEN excluded.last_ok IS NULL
                    THEN site_health.consecutive_unknown + 1 ELSE 0 END,
                last_ok = COALESCE(excluded.last_ok, site_health.last_ok),
                last_try = excluded.last_try
        """, [(module, site, int(status != "success"), now if status == "success" else None, now)
              for site, status, _ in samples])
        con.executemany("INSERT INTO site_health_samples VALUES (?, ?, ?, ?, ?)",
                        [(module, site, now, status, latency) for site, status, latency in samples])


async def record_site_health(module: str, results: list[Result], elapsed: float) -> None:
    samples = []
    for r in results:
        if (module in LINK_MODULES or r.category == "link" or r.status_detail == "not_applicable"
                or r.data.get("action") == "login_required"):
            continue
        # Les libellés d'infrastructure peuvent contenir la cible. La télémétrie ne conserve que la source.
        site = module if module in INFO_MODULES or r.category == "info" else r.platform
        status = "success" if r.exists is not None else "error" if r.error else "unknown"
        samples.append((site, status, elapsed if r.latency is None else r.latency))
    if samples:
        await _write(_record_site_health, module, samples, time.time())


def _site_health(now: float) -> list[dict]:
    with _connect() as con:
        con.row_factory = sqlite3.Row
        rows = con.execute("""
            SELECT module, site, COUNT(*) AS total,
                   SUM(status = 'success') AS success, SUM(status = 'unknown') AS unknown,
                   SUM(status = 'error') AS error, ROUND(AVG(latency) * 1000, 1) AS avg_latency_ms
            FROM site_health_samples WHERE collected >= ?
            GROUP BY module, site ORDER BY module, site
        """, (now - SITE_HEALTH_DAYS * 86400,)).fetchall()
    return [dict(row) for row in rows]


async def site_health() -> list[dict]:
    return await run(_site_health, time.time())


# --- historique ---
def _history_add(sid: str, query: str, type_: str, started_at: float, duration: float, summary: dict,
                 audit: list | None, observations: list | None, cancelled: bool = False, relaunch: dict | None = None,
                 results: dict | None = None) -> int:
    with _connect() as con:
        cur = con.execute("INSERT INTO history (sid, query, type, started_at, duration, summary_json, audit_json, "
                          "observations_json, cancelled, relaunch_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (sid, query, type_, started_at, duration, json.dumps(summary),
                           inv.seal(audit or []), inv.seal(observations or []), int(cancelled), inv.seal(relaunch)))
        if results is not None:
            con.execute("INSERT INTO history_results VALUES (?, ?)", (cur.lastrowid, inv.seal(results)))
        expired = {r[0] for r in con.execute(
            "SELECT id FROM history WHERE sid=? AND started_at < ? "
            "UNION SELECT id FROM (SELECT id FROM history WHERE sid=? ORDER BY id DESC LIMIT -1 OFFSET ?)",
            (sid, time.time() - HISTORY_DAYS * 86400, sid, inv.MAX_HISTORY))}
        if expired:
            inv.remove_searches(con, {sid: expired})
        return cur.lastrowid


async def history_add(sid: str, query: str, type_: str, started_at: float, duration: float, summary: dict,
                      audit: list | None = None, observations: list | None = None, cancelled: bool = False, relaunch: dict | None = None,
                 results: dict | None = None) -> int:
    """Range une recherche ; `cancelled` : arrêtée avant la fin (résultats partiels, comptes non confirmés)."""
    return await _write(_history_add, sid, query, type_, started_at, duration, summary, audit, observations,
                        cancelled, relaunch, results)


def _history_get(sid: str, id_: int) -> dict | None:
    with _connect() as con:
        r = con.execute("SELECT id, query, type, started_at, duration, summary_json, audit_json, observations_json, relaunch_json "
                        "FROM history WHERE sid=? AND id=?", (sid, id_)).fetchone()
    if not r:
        return None
    observations = [item for item in inv.unseal(r[7] or "[]")
                    if not excluded_site(item.get("module", ""), item.get("platform", ""))]
    return {"id": r[0], "query": r[1], "type": r[2], "started_at": r[3], "duration": r[4],
            "summary": json.loads(r[5] or "{}"), "audit": inv.unseal(r[6] or "[]"),
            "observations": observations, "relaunch": inv.unseal(r[8] or "null")}


async def history_get(sid: str, id_: int) -> dict | None:
    """Une recherche de CE visiteur avec son journal et ses observations, None si elle n'est pas à lui."""
    return await run(_history_get, sid, id_)


def _history_results(sid: str, id_: int) -> dict | None:
    with _connect() as con:
        row = con.execute("SELECT r.payload, h.started_at FROM history h JOIN history_results r ON r.history_id=h.id "
                          "WHERE h.sid=? AND h.id=?", (sid, id_)).fetchone()
    return {**inv.unseal(row[0]), "started_at": row[1]} if row else None


async def history_results(sid: str, id_: int) -> dict | None:
    return await run(_history_results, sid, id_)


def _history_list(sid: str, limit: int, offset: int) -> list[dict]:
    with _connect() as con:
        rows = con.execute("SELECT h.id, query, type, started_at, duration, summary_json, cancelled, relaunch_json, "
                           "r.history_id IS NOT NULL FROM history h LEFT JOIN history_results r ON h.id=r.history_id "
                           "WHERE sid=? ORDER BY h.id DESC LIMIT ? OFFSET ?", (sid, limit, offset)).fetchall()
    return [
        {"id": row[0], "query": row[1], "type": row[2], "started_at": row[3], "duration": row[4],
         "summary": json.loads(row[5] or "{}"), "cancelled": bool(row[6]),
         "keyword": (inv.unseal(row[7] or "null") or {}).get("keyword"), "has_results": bool(row[8])}
        for row in rows
    ]


async def history_list(sid: str, limit: int = 50, offset: int = 0) -> list[dict]:
    return await run(_history_list, sid, limit, offset)


def _history_delete(sid: str, id_: int) -> bool:
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT 1 FROM history WHERE sid=? AND id=?", (sid, id_)).fetchone():
            return False
        inv.remove_searches(con, {sid: {id_}})
        return True


async def history_delete(sid: str, id_: int) -> bool:
    """Supprime une recherche de CE visiteur (et son journal) ; False si elle n'est pas à lui."""
    return await _write(_history_delete, sid, id_)


# --- journal des envois IA ---
def _ai_audit_add(sid: str, entry: dict) -> None:
    with _connect() as con:
        con.execute("INSERT INTO ai_audit (sid, created, meta_json) VALUES (?, ?, ?)",
                    (sid, time.time(), json.dumps(entry)))


async def ai_audit_add(sid: str, entry: dict) -> None:
    await _write(_ai_audit_add, sid, entry)


def _ai_audit_list(sid: str) -> list[dict]:
    with _connect() as con:
        rows = con.execute("SELECT meta_json FROM ai_audit WHERE sid=? AND created>=? ORDER BY id DESC LIMIT 100",
                           (sid, time.time() - HISTORY_DAYS * 86400)).fetchall()
    return [json.loads(row[0]) for row in rows]


async def ai_audit_list(sid: str) -> list[dict]:
    return await run(_ai_audit_list, sid)


# --- relecture et dossier (preuve) ---
def _legacy_reviews(con, sid):
    reviews = {}
    for key, verdict, reason, note, updated in con.execute(
        "SELECT key, verdict, reason, note, updated_at FROM reviews WHERE sid=?", (sid,)
    ):
        if isinstance(note, bytes):
            key, verdict, reason, note = inv.unseal(note)
        reviews[key] = {"verdict": verdict, "reason": reason, "note": note, "updated_at": updated}
    return reviews


def _reviews_list(sid: str) -> dict[str, dict]:
    with _connect() as con:
        active = inv.active_id(con, sid)
        if active:
            row = inv.dossier_row(con, sid, active)
            return inv.unseal(row[1]).get("reviews", {}) if row else {}
        return _legacy_reviews(con, sid)


async def reviews_list(sid: str) -> dict[str, dict]:
    """Relectures de CE visiteur, par clé stable de résultat."""
    return await run(_reviews_list, sid)


def _review_set(sid: str, key: str, verdict: str | None, reason: str, note: str) -> dict | None:
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        active = inv.active_id(con, sid)
        now = time.time()
        saved = {"verdict": verdict, "reason": reason, "note": note, "updated_at": now} if verdict or reason or note else None
        if active:
            data = inv.unseal(inv.dossier_row(con, sid, active)[1])
            reviews = data.setdefault("reviews", {})
            if saved:
                reviews[key] = saved
            else:
                reviews.pop(key, None)
                data.get("review_history", {}).pop(key, None)
            inv.write_dossier(con, sid, active, data)
        elif saved:
            con.execute("INSERT OR REPLACE INTO reviews VALUES (?, ?, NULL, '', ?, ?)",
                        (sid, _private_key(sid, key), inv.seal((key, verdict, reason, note)), now))
        else:
            con.execute("DELETE FROM reviews WHERE sid=? AND key IN (?, ?)", (sid, key, _private_key(sid, key)))
    return saved


async def review_set(sid: str, key: str, verdict: str | None, reason: str = "", note: str = "") -> dict | None:
    """Enregistre (ou efface, si tout est vide) la relecture d'un résultat."""
    return await _write(_review_set, sid, key, verdict, reason, note)


def _dossier_get(sid: str) -> dict:
    with _connect() as con:
        active = inv.active_id(con, sid)
        if active:
            found = inv.dossier_value(inv.dossier_row(con, sid, active))
            if found:
                return found
        return _dossier_data(con.execute("SELECT data_json, updated_at FROM dossier WHERE sid=?", (sid,)).fetchone())


def _framing_version(framing: dict, timestamp: float) -> dict:
    return {"at": datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z"),
            "framing": framing}


def _dossier_data(row) -> dict:
    if not row:
        return {}
    data = inv.unseal(row[0])
    # Le dernier enregistrement du dossier est le seul horodatage disponible pour l'ancienne fiche.
    if "framing_versions" not in data and any(data.get("framing", {}).values()):
        data["framing_versions"] = [_framing_version(data["framing"], row[1])]
    return {**data, "updated_at": row[1]}


async def dossier_get(sid: str) -> dict:
    return await run(_dossier_get, sid)


def _dossier_save(sid: str, changes: dict, delivery: dict | None = None) -> dict:
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        active = inv.active_id(con, sid)
        previous = (inv.unseal(inv.dossier_row(con, sid, active)[1]) if active else
                    _dossier_data(con.execute("SELECT data_json, updated_at FROM dossier WHERE sid=?", (sid,)).fetchone()))
        now = time.time()
        previous.pop("updated_at", None)
        data = {**previous, **changes}
        if "framing" in changes:
            old = previous.get("framing", {})
            framing = {**old, **changes["framing"]}
            data["framing"] = framing
            if {k: v for k, v in old.items() if v} != {k: v for k, v in framing.items() if v}:
                data["framing_versions"] = [*previous.get("framing_versions", []), _framing_version(framing, now)]
        if delivery is not None:
            data["deliveries"] = [*previous.get("deliveries", []), delivery][-50:]
        if active:
            inv.write_dossier(con, sid, active, data, timestamp=now)
        else:
            con.execute("INSERT OR REPLACE INTO dossier VALUES (?, ?, ?)", (sid, inv.seal(data), now))
    return data


async def dossier_save(sid: str, data: dict, *, delivery: dict | None = None) -> dict:
    return await _write(_dossier_save, sid, data, delivery)


def _dossier_delete(sid: str) -> None:
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        active = inv.active_id(con, sid)
        if active:
            data = inv.unseal(inv.dossier_row(con, sid, active)[1])
            inv.write_dossier(con, sid, active, {"name": data["name"]})
        else:
            con.execute("DELETE FROM dossier WHERE sid=?", (sid,))
            con.execute("DELETE FROM reviews WHERE sid=?", (sid,))
        con.execute("DELETE FROM captures WHERE sid=? AND dossier_id IS ?", (sid, active))


async def dossier_delete(sid: str) -> None:
    """« Nouvelle analyse » : notes, cadrage, relectures et captures du dossier en cours."""
    await _write(_dossier_delete, sid)


MAX_CAPTURES = 50  # par session : la capture reste un geste choisi, pas une collecte


def _capture_add(sid, result_key, meta, png, html, dossier_id, history_id):
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if dossier_id is not None and inv.dossier_row(con, sid, dossier_id) is None:
            raise inv.MissingDossier
        if history_id is not None and not con.execute("SELECT 1 FROM history WHERE sid=? AND id=?",
                                                     (sid, history_id)).fetchone():
            raise inv.MissingHistory
        if con.execute("SELECT COUNT(*) FROM captures WHERE sid=?", (sid,)).fetchone()[0] >= MAX_CAPTURES:
            return None
        return _insert_capture(con, sid, result_key, meta, png, html, dossier_id, history_id)


def _insert_capture(con, sid, result_key, meta, png, html, dossier_id, history_id=None):
    cipher = _cipher()
    meta = {**meta, "result_key": result_key}
    cur = con.execute("INSERT INTO captures (sid, meta_json, png, html, created, dossier_id, history_id) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (sid, inv.seal(meta), cipher.encrypt(png), cipher.encrypt(html), time.time(),
                       dossier_id, history_id))
    return {"id": cur.lastrowid, **meta}


async def capture_add(sid, result_key, meta, png, html, dossier_id=None, history_id=None):
    """Range une capture ; None si le visiteur a atteint MAX_CAPTURES."""
    return await _write(_capture_add, sid, result_key, meta, png, html, dossier_id, history_id)


def _captures_list(sid, dossier_id):
    with _connect() as con:
        if dossier_id is not None and inv.dossier_row(con, sid, dossier_id) is None:
            raise inv.MissingDossier
        rows = con.execute("SELECT id, result_key, meta_json FROM captures WHERE sid=? AND dossier_id IS ? ORDER BY id",
                           (sid, dossier_id)).fetchall()
    return [{"id": r[0], "result_key": r[1], **inv.unseal(r[2])} for r in rows]


async def captures_list(sid, dossier_id=None):
    return await run(_captures_list, sid, dossier_id)


def _capture_file(sid, id_, kind, dossier_id, scoped):
    column = {"png": "png", "html": "html"}[kind]
    with _connect() as con:
        row = con.execute(f"SELECT id, result_key, meta_json, {column} FROM captures WHERE sid=? AND id=? "
                          "AND (?=0 OR dossier_id IS ?)", (sid, id_, scoped, dossier_id)).fetchone()
    if row is None:
        return None
    content = _cipher().decrypt(row[3]) if isinstance(row[2], bytes) else bytes(row[3])
    return {"id": row[0], "result_key": row[1], **inv.unseal(row[2])}, content


async def capture_file(sid, id_, kind, dossier_id=None, *, scoped=False):
    """(métadonnées, contenu) du PNG ou du HTML d'une capture de CE visiteur."""
    return await run(_capture_file, sid, id_, kind, dossier_id, scoped)


def _capture_delete(sid: str, id_: int) -> bool:
    with _connect() as con:
        return con.execute("DELETE FROM captures WHERE sid=? AND id=?", (sid, id_)).rowcount > 0


async def capture_delete(sid: str, id_: int) -> bool:
    return await _write(_capture_delete, sid, id_)


# --- personas ---
# v2 : toute la fiche (identité, comptes, enquêtes, assistant, notes, date de revue) dans data_json.
# Les colonnes objective / investigation / end_date viennent de la v1 : lues pour migrer les anciennes fiches.
_PERSONA_COLUMNS = "id, profile_json, objective, investigation, end_date, journal_json, data_json"
_JOURNAL_ENTRY = "json_object('at', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), 'action', ?)"


def _persona(row: tuple) -> dict:
    id_, profile, objective, investigation, end_date, journal, data = row
    data = json.loads(data or "{}")
    if not data:  # fiche v1
        data = {"profile": json.loads(profile), "notes": objective,
                "investigations": [investigation] if investigation else [], "review_date": end_date,
                "accounts": [], "checklist": {}, "email_created": "", "status": "actif", "version": 1}
    review = data.get("review_date") or ""
    return {"id": id_, **data, "journal": json.loads(journal),
            "review_due": bool(review) and review < datetime.now(timezone.utc).date().isoformat()}


def _personas_list(sid: str) -> list[dict]:
    with _connect() as con:
        rows = con.execute(f"SELECT {_PERSONA_COLUMNS} FROM personas WHERE sid=? ORDER BY id DESC", (sid,)).fetchall()
    return [_persona(row) for row in rows]


async def personas_list(sid: str) -> list[dict]:
    return await run(_personas_list, sid)


def _persona_get(sid: str, id_: int) -> dict | None:
    with _connect() as con:
        row = con.execute(f"SELECT {_PERSONA_COLUMNS} FROM personas WHERE sid=? AND id=?", (sid, id_)).fetchone()
    return _persona(row) if row else None


async def persona_get(sid: str, id_: int) -> dict | None:
    return await run(_persona_get, sid, id_)


def _persona_add(sid: str, data: dict) -> dict:
    with _connect() as con:
        row = con.execute(f"""
            INSERT INTO personas (sid, profile_json, objective, investigation, end_date, journal_json, data_json)
            VALUES (?, ?, '', '', '', json_array({_JOURNAL_ENTRY}), ?)
            RETURNING {_PERSONA_COLUMNS}
        """, (sid, json.dumps(data["profile"]), "Persona créé", json.dumps(data))).fetchone()
    return _persona(row)


async def persona_add(sid: str, data: dict) -> dict:
    return await _write(_persona_add, sid, data)


def _persona_update(sid: str, id_: int, action: str, data: dict | None) -> dict | None:
    # enregistrer en v2 vide les colonnes v1 : une fiche migrée n'est plus purgée sur son ancienne date de fin
    fields = "data_json=?, profile_json=?, end_date='', " if data is not None else ""
    values = (json.dumps(data), json.dumps(data["profile"])) if data is not None else ()
    with _connect() as con:
        row = con.execute(f"""
            UPDATE personas SET {fields}journal_json=json_insert(journal_json, '$[#]', {_JOURNAL_ENTRY})
            WHERE sid=? AND id=? RETURNING {_PERSONA_COLUMNS}
        """, (*values, action, sid, id_)).fetchone()
    return _persona(row) if row else None


async def persona_save(sid: str, id_: int, data: dict, action: str = "Fiche modifiée") -> dict | None:
    return await _write(_persona_update, sid, id_, action, data)


async def persona_log(sid: str, id_: int, action: str) -> dict | None:
    return await _write(_persona_update, sid, id_, action, None)


def _persona_delete(sid: str, id_: int) -> bool:
    with _connect() as con:
        return con.execute("DELETE FROM personas WHERE sid=? AND id=?", (sid, id_)).rowcount > 0


async def persona_delete(sid: str, id_: int) -> bool:
    return await _write(_persona_delete, sid, id_)


def _session_delete(sid: str) -> None:
    with _connect() as con:
        con.execute("DELETE FROM investigation_preferences WHERE sid=?", (sid,))
        con.execute("DELETE FROM investigations WHERE sid=?", (sid,))
        con.execute("DELETE FROM history WHERE sid=?", (sid,))
        con.execute("DELETE FROM ai_audit WHERE sid=?", (sid,))
        con.execute("DELETE FROM personas WHERE sid=?", (sid,))
        con.execute("DELETE FROM cache WHERE sid=?", (sid,))
        con.execute("DELETE FROM reviews WHERE sid=?", (sid,))
        con.execute("DELETE FROM dossier WHERE sid=?", (sid,))
        con.execute("DELETE FROM captures WHERE sid=?", (sid,))
        con.execute("DELETE FROM quota WHERE name=?", (f"github_search:{sid}",))


async def session_delete(sid: str) -> None:
    """Droit à l'effacement des données SQLite de ce visiteur."""
    await _write(_session_delete, sid)
