"""Chiffrement des données d'enquête et opérations SQLite sur les dossiers."""
from __future__ import annotations

import json
import time
from uuid import uuid4

from app.core.sessions import _cipher

MAX_DOSSIERS = 30
MAX_HISTORY = 500
MAX_DOSSIER_BYTES = 16 * 1024 * 1024

SCHEMA = """
CREATE INDEX IF NOT EXISTS history_sid_id ON history (sid, id DESC);
CREATE TABLE IF NOT EXISTS history_results (
    history_id INTEGER PRIMARY KEY REFERENCES history(id) ON DELETE CASCADE,
    payload BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS investigations (
    id TEXT PRIMARY KEY, sid TEXT NOT NULL, payload BLOB NOT NULL, summary BLOB NOT NULL, updated_at REAL NOT NULL,
    archived_at REAL);
CREATE INDEX IF NOT EXISTS investigations_sid ON investigations (sid);
CREATE TABLE IF NOT EXISTS investigation_preferences (
    sid TEXT PRIMARY KEY, active_id TEXT REFERENCES investigations(id) ON DELETE SET NULL,
    migrated INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS investigation_history (
    dossier_id TEXT REFERENCES investigations(id) ON DELETE CASCADE,
    history_id INTEGER REFERENCES history(id) ON DELETE CASCADE,
    PRIMARY KEY (dossier_id, history_id));
CREATE INDEX IF NOT EXISTS investigation_history_search ON investigation_history (history_id);
"""


class QuotaExceeded(ValueError):
    pass


class MissingDossier(ValueError):
    pass


class MissingHistory(ValueError):
    pass


def seal(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    return _cipher().encrypt(raw)


def unseal(value):
    # Lecture des lignes écrites avant la migration, y compris durant une mise à niveau.
    return json.loads(_cipher().decrypt(value) if isinstance(value, bytes) else value)


def dossier_row(con, sid, dossier_id):
    return con.execute("SELECT id, payload, updated_at, archived_at FROM investigations WHERE sid=? AND id=?",
                       (sid, dossier_id)).fetchone()


def dossier_value(row):
    if row is None:
        return None
    return {**unseal(row[1]), "id": row[0], "updated_at": row[2], "archived": row[3] is not None}


def set_active(con, sid, dossier_id):
    con.execute("INSERT INTO investigation_preferences (sid, active_id) VALUES (?, ?) "
                "ON CONFLICT(sid) DO UPDATE SET active_id=excluded.active_id", (sid, dossier_id))


def active_id(con, sid):
    row = con.execute("SELECT active_id FROM investigation_preferences WHERE sid=?", (sid,)).fetchone()
    if row and row[0]:
        return row[0]
    row = con.execute("SELECT id FROM investigations WHERE sid=? AND archived_at IS NULL "
                      "ORDER BY updated_at DESC, id LIMIT 1", (sid,)).fetchone()
    return row[0] if row else None


def linked_history_ids(data):
    ids = {item["history_id"] for _, item in data.get("items", []) if item.get("history_id")}
    ids.update(data.get("review_history", {}).values())
    ids.update(hid for delivery in data.get("deliveries", []) for hid in delivery.get("history_ids", []))
    return ids


def write_dossier(con, sid, dossier_id, data, *, importing_legacy=False, timestamp=None):
    ids = linked_history_ids(data)
    if ids:
        owned = {row[0] for row in con.execute("SELECT id FROM history WHERE sid=?", (sid,))}
        if ids - owned and not importing_legacy:
            raise MissingHistory
        if ids - owned:
            for _, item in data.get("items", []):
                if item.get("history_id") in ids - owned:
                    item["history_id"] = None
            ids &= owned
    payload = seal(data)
    if len(payload) > MAX_DOSSIER_BYTES * 4 // 3:
        raise QuotaExceeded("Le dossier est trop volumineux.")
    summary = seal({"name": data["name"], "count": len(data.get("items", []))})
    con.execute("UPDATE investigations SET payload=?, summary=?, updated_at=? WHERE sid=? AND id=?",
                (payload, summary, time.time() if timestamp is None else timestamp, sid, dossier_id))
    con.execute("DELETE FROM investigation_history WHERE dossier_id=?", (dossier_id,))
    con.executemany("INSERT INTO investigation_history VALUES (?, ?)", ((dossier_id, hid) for hid in ids))


def new_dossier(con, sid, name, data=None, *, importing_legacy=False):
    if con.execute("SELECT count(*) FROM investigations WHERE sid=?", (sid,)).fetchone()[0] >= MAX_DOSSIERS:
        raise QuotaExceeded(f"Quota atteint. Supprimez un dossier avant d’en créer un autre ({MAX_DOSSIERS} maximum).")
    dossier_id = uuid4().hex
    con.execute("INSERT INTO investigations (id, sid, payload, summary, updated_at) VALUES (?, ?, ?, ?, ?)",
                (dossier_id, sid, b"", b"", time.time()))
    write_dossier(con, sid, dossier_id, {**(data or {}), "name": name}, importing_legacy=importing_legacy)
    set_active(con, sid, dossier_id)
    return dossier_id


def remove_searches(con, searches):
    """Retire les éléments, leurs relectures liées et les traces de remise associées."""
    for sid, ids in searches.items():
        dossiers = con.execute(
            "SELECT DISTINCT i.id, i.payload, i.updated_at FROM investigations i "
            "JOIN investigation_history l ON l.dossier_id=i.id "
            "JOIN history h ON h.id=l.history_id WHERE i.sid=? AND h.sid=? AND h.id IN "
            "(SELECT value FROM json_each(?))", (sid, sid, json.dumps(list(ids)))).fetchall()
        for dossier_id, payload, updated in dossiers:
            data = unseal(payload)
            retained, removed_keys, retained_keys = [], set(), set()
            for entry_key, item in data.get("items", []):
                key = item["result"].get("data", {}).get("_key")
                removed = item.get("history_id") in ids
                if isinstance(key, str):
                    (removed_keys if removed else retained_keys).add(key)
                if not removed:
                    retained.append((entry_key, item))
            data["items"] = retained
            review_history = data.get("review_history", {})
            linked = {key for key, hid in review_history.items() if hid in ids}
            for key in (removed_keys | linked) - retained_keys:
                data.get("reviews", {}).pop(key, None)
            for key in linked:
                review_history.pop(key, None)
            data["deliveries"] = [d for d in data.get("deliveries", []) if not ids.intersection(d.get("history_ids", []))]
            write_dossier(con, sid, dossier_id, data, timestamp=updated)
        con.executemany("DELETE FROM history WHERE sid=? AND id=?", ((sid, hid) for hid in ids))
