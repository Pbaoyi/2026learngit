from db.auth import seed_users
from db.conn import ROOT, DS, session, stamp


def _migrate(db):
    """Older revisions exposed model_registry as a VIEW. Promote it to a table.

    SQLite has no conditional DROP, so the type has to be checked in Python;
    `DROP VIEW IF EXISTS` on an existing table raises "use DROP TABLE".
    """
    row = db.execute("SELECT type FROM sqlite_master WHERE name='model_registry'").fetchone()
    if row is not None and row[0] == "view":
        db.execute("DROP VIEW model_registry")
        return ["model_registry: view -> table"]
    return []


def run():
    with session() as db:
        notes = _migrate(db)
        db.executescript((ROOT / "db/schema.sql").read_text(encoding="utf8"))
        db.execute("INSERT OR IGNORE INTO datasets VALUES(?,?,?)",
                   (DS, DS, '{"source":"City of Chicago","dataset":"ijzp-q8t2"}'))
        seed_users(db)
        # Sessions store Chicago wall time; SQLite's 'localtime' is the host time zone
        # (UTC+8 here), so comparing against it would delete every live session.
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (stamp(),))
        tables = db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        return "tables=" + str(tables) + ("" if not notes else " " + "; ".join(notes))
