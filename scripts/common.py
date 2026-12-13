"""Shared helpers: read-only airportdb connection with a server-side query timeout."""

from __future__ import annotations

import datetime as dt
import decimal
import os
import sys
import time
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]

# Experiment tracking uses MLflow's local file store under mlruns/ (project requirement). MLflow 3.x
# keeps that backend only behind this opt-in; it must be set before mlflow opens the store.
os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
DB = dict(host="localhost", port=3306, user="sql_reader", database="airportdb")
TIMEOUT_MS = 10_000
SEED = 3407


def connect(timeout_ms: int = TIMEOUT_MS) -> pymysql.connections.Connection:
    password = os.environ.get("AIRPORTDB_PASSWORD")
    if not password:
        sys.exit("AIRPORTDB_PASSWORD is not set")
    conn = pymysql.connect(**DB, password=password, charset="utf8mb4",
                           read_timeout=max(30, timeout_ms // 1000 * 3))
    with conn.cursor() as cur:
        cur.execute(f"SET SESSION MAX_EXECUTION_TIME={int(timeout_ms)}")
        cur.execute("SET SESSION TRANSACTION READ ONLY")
    return conn


def execute(conn, sql: str) -> tuple[list[str], list[tuple], float]:
    """Run one statement; returns (column names, rows, elapsed ms)."""
    t0 = time.perf_counter()
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = list(cur.fetchall())
        cols = [d[0] for d in cur.description] if cur.description else []
    return cols, rows, (time.perf_counter() - t0) * 1000


def to_json(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, dt.timedelta):  # MySQL TIME
        s = int(v.total_seconds())
        sign, s = ("-", -s) if s < 0 else ("", s)
        return f"{sign}{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
    if isinstance(v, (bytes, bytearray)):
        return None
    return v
