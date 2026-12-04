# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("WAXCOMB_DATA") or "/data")
DB_PATH = DATA / "waxcomb.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_registry(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hive_no TEXT NOT NULL, yard TEXT NOT NULL, frames REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS harvest_shift(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shift_no TEXT NOT NULL, hive_no TEXT NOT NULL, target_baum REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS comb_sample(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_no TEXT NOT NULL, shift_no TEXT NOT NULL, cells_pct REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS extract_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  extract_no TEXT NOT NULL, shift_no TEXT NOT NULL, kg REAL NOT NULL, gap_hours REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS moisture_refract(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  refract_no TEXT NOT NULL, shift_no TEXT NOT NULL, brix REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS adulteration_screen(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  screen_no TEXT NOT NULL, shift_no TEXT NOT NULL, flag TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS fill_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fill_no TEXT NOT NULL, shift_no TEXT NOT NULL, liters REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS label_seal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label_no TEXT NOT NULL, fill_no TEXT NOT NULL, batch_code TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- 掺假已清账册：清键捺进后，灌装门改读本集合，未清班次剔出。
CREATE TABLE IF NOT EXISTS adulteration_clear_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shift_no TEXT NOT NULL UNIQUE, screen_no TEXT, actor TEXT, created_at TEXT
);
-- 灌装批唯一槽：同班次只允许一份正式灌装，争用由 UNIQUE 索引落败。
CREATE TABLE IF NOT EXISTS fill_claim(
  shift_no TEXT PRIMARY KEY, fill_no TEXT NOT NULL, actor TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def write_conn() -> sqlite3.Connection:
    """写口专用连接：立即事务，避免并发立批读到同一旧快照。"""
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


@contextmanager
def atomic_write():
    """单事务包裹“查门禁 + 写行 + 占灌装槽”，异常回滚。"""
    conn = write_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()


def audit_detail(detail: str, actor: str) -> None:
    """账册级事件（冲突/拒立）没有对应表行，用 row_id=0 落审计。"""
    audit("gate", 0, "reject", detail, actor)
