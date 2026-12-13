"""Base SQLite locale de ClipMaker."""
import json, sqlite3, threading, time
from pathlib import Path

DB_PATH = Path(__file__).parent / "clipmaker.db"
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY, filename TEXT, duration REAL, status TEXT, stage TEXT, progress REAL,
  error TEXT, warning TEXT, opts TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS clips(
  id INTEGER PRIMARY KEY, source_id TEXT, idx INTEGER, title TEXT, description TEXT, hashtags TEXT,
  score REAL, start REAL, end REAL, file TEXT, thumb TEXT, account_id INTEGER, rendering INTEGER DEFAULT 0,
  created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS accounts(
  id INTEGER PRIMARY KEY, platform TEXT, remote_id TEXT, name TEXT, handle TEXT, avatar TEXT,
  followers INTEGER, token TEXT, created_at REAL, error TEXT, UNIQUE(platform, remote_id));
CREATE TABLE IF NOT EXISTS publications(
  id INTEGER PRIMARY KEY, clip_id INTEGER, account_id INTEGER, status TEXT, mode TEXT, privacy TEXT,
  scheduled_at REAL, published_at REAL, remote_id TEXT, url TEXT, error TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS stats(
  id INTEGER PRIMARY KEY, publication_id INTEGER, fetched_at REAL, views INTEGER, likes INTEGER,
  comments INTEGER, shares INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def conn():
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(clips)")}
        if "style" not in cols:  # migration : style de texte propre à chaque clip
            c.execute("ALTER TABLE clips ADD COLUMN style TEXT")
        scols = {r[1] for r in c.execute("PRAGMA table_info(sources)")}
        # infos de la vidéo importée ; url = import par lien ; source_deleted = vidéo d'origine supprimée (gain de place)
        for col in ("title", "creator", "people", "thumb", "url", "source_deleted"):
            if col not in scols:
                c.execute(f"ALTER TABLE sources ADD COLUMN {col} TEXT")
        if "title_options" not in cols:  # 3 titres proposés par Gemini
            c.execute("ALTER TABLE clips ADD COLUMN title_options TEXT")
        if "extras" not in cols:  # ouverture choc, mots-clés, partie de série, variante de titre (JSON)
            c.execute("ALTER TABLE clips ADD COLUMN extras TEXT")
        pcols = {r[1] for r in c.execute("PRAGMA table_info(publications)")}
        if "title" not in pcols:  # titre du clip au moment de la publication (comparaison des titres)
            c.execute("ALTER TABLE publications ADD COLUMN title TEXT")
        c.execute("""CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY, ts REAL, kind TEXT, title TEXT, body TEXT, link TEXT)""")


def q(sql, args=(), one=False):
    with _lock, conn() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    return (rows[0] if rows else None) if one else rows


def x(sql, args=()):
    with _lock, conn() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


def update(table, id_, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    x(f"UPDATE {table} SET {cols} WHERE id=?", (*fields.values(), id_))


def get_setting(key, default=""):
    r = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return r["value"] if r and r["value"] is not None else default


def set_setting(key, value):
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def now():
    return time.time()


def dumps(o):
    return json.dumps(o, ensure_ascii=False)
