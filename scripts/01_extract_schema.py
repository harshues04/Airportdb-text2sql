"""Stage 1: extract the airportdb schema, keys, row counts and sample values.

Outputs (all under data/raw/):
  ddl.sql            SHOW CREATE TABLE for every table
  schema.json        columns, primary/foreign keys, row counts, value stats, sample rows
  prompt_schema.txt  compact schema text used in the model prompt (Stages 2-7)

Reads the password from AIRPORTDB_PASSWORD. Read-only queries with a server-side timeout.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import os
import re
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

DB = dict(host="localhost", port=3306, user="sql_reader", database="airportdb")
TIMEOUT_MS = 10_000
BIG_TABLE_ROWS = 1_000_000  # above this, stats only on indexed columns / samples
N_SAMPLE_ROWS = 3
N_SAMPLE_VALUES = 8

# Columns whose values must never be written out or used in the dataset.
SENSITIVE = {("employee", "password"), ("employee", "username")}
# Columns kept out of the prompt schema (sensitive, or long free text / binary).
PROMPT_EXCLUDE = SENSITIVE | {("airport_geo", "geolocation")}

# Short hints appended to prompt-schema columns whose values are not guessable from the type.
PROMPT_COMMENTS = {
    ("airport", "iata"): "3-letter code, NULL for many small airfields",
    ("airport", "icao"): "4-letter code",
    ("airport_geo", "country"): "upper case, e.g. 'GERMANY'",
    ("airport_geo", "city"): "upper case",
    ("booking", "seat"): "e.g. '25F'",
    ("employee", "sex"): "'m' or 'f'",
    ("employee", "department"): "German: Buchhaltung=accounting, Logistik=logistics, Flugfeld=airfield",
    ("flight", "departure"): "flights exist from 2015-06-01 to 2015-09-01",
    ("flightschedule", "monday"): "1 if the flight operates that weekday (same for the other weekday columns)",
    ("passengerdetails", "sex"): "'m' or 'w' (w = female)",
    ("weatherdata", "station"): "weather station number 1-4, not an airport id",
    ("weatherdata", "temp"): "degrees Celsius",
    ("weatherdata", "weather"): "German: Regen=rain, Schneefall=snow, Nebel=fog, Gewitter=thunderstorm; may be NULL",
}

# Real relationships that the DDL does not declare as foreign keys.
LOGICAL_FKS = [
    {"table": "airplane", "column": "airline_id", "ref_table": "airline", "ref_column": "airline_id"},
]


def connect() -> pymysql.connections.Connection:
    password = os.environ.get("AIRPORTDB_PASSWORD")
    if not password:
        sys.exit("AIRPORTDB_PASSWORD is not set")
    conn = pymysql.connect(**DB, password=password, read_timeout=60, charset="utf8mb4")
    with conn.cursor() as cur:
        cur.execute(f"SET SESSION MAX_EXECUTION_TIME={TIMEOUT_MS}")
        cur.execute("SET SESSION TRANSACTION READ ONLY")
    return conn


def q(conn, sql: str, args=None) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return list(cur.fetchall())


def to_json(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat(sep=" ") if isinstance(v, dt.datetime) else v.isoformat()
    if isinstance(v, dt.timedelta):  # MySQL TIME
        s = int(v.total_seconds())
        return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
    if isinstance(v, (bytes, bytearray)):
        return None
    return v


def ident(name: str) -> str:
    return f"`{name}`"


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    conn = connect()
    log: list[str] = []

    tables = [r[0] for r in q(conn, "SELECT table_name FROM information_schema.tables "
                                    "WHERE table_schema=%s AND table_type='BASE TABLE' "
                                    "ORDER BY table_name", (DB["database"],))]

    # DDL
    ddl_parts = []
    for t in tables:
        ddl_parts.append(q(conn, f"SHOW CREATE TABLE {ident(t)}")[0][1] + ";\n")
    (RAW / "ddl.sql").write_text("\n".join(ddl_parts), encoding="utf-8")

    columns = q(conn, "SELECT table_name, column_name, column_type, data_type, is_nullable, column_key "
                      "FROM information_schema.columns WHERE table_schema=%s "
                      "ORDER BY table_name, ordinal_position", (DB["database"],))
    pks = q(conn, "SELECT table_name, column_name FROM information_schema.key_column_usage "
                  "WHERE table_schema=%s AND constraint_name='PRIMARY' "
                  "ORDER BY table_name, ordinal_position", (DB["database"],))
    fks = q(conn, "SELECT table_name, column_name, referenced_table_name, referenced_column_name "
                  "FROM information_schema.key_column_usage WHERE table_schema=%s "
                  "AND referenced_table_name IS NOT NULL ORDER BY table_name, column_name",
            (DB["database"],))
    indexed = {(r[0], r[1]) for r in q(conn, "SELECT table_name, column_name FROM information_schema.statistics "
                                             "WHERE table_schema=%s AND seq_in_index=1", (DB["database"],))}
    estimates = dict(q(conn, "SELECT table_name, table_rows FROM information_schema.tables "
                             "WHERE table_schema=%s", (DB["database"],)))

    schema: dict = {"database": DB["database"], "tables": {}}
    for t in tables:
        tcols = [c for c in columns if c[0] == t]
        est = int(estimates.get(t) or 0)

        # Row count: exact if it finishes within the timeout, else the InnoDB estimate.
        try:
            rows, exact = int(q(conn, f"SELECT COUNT(*) FROM {ident(t)}")[0][0]), True
        except pymysql.err.OperationalError as e:
            rows, exact = est, False
            log.append(f"{t}: COUNT(*) timed out ({e.args[0]}), using estimate {est}")
        big = rows > BIG_TABLE_ROWS

        col_info = []
        for _, c, ctype, dtype, nullable, ckey in tcols:
            info = {"name": c, "type": ctype, "nullable": nullable == "YES",
                    "key": ckey or None, "indexed": (t, c) in indexed}
            if (t, c) in SENSITIVE:
                info["sensitive"] = True
                col_info.append(info)
                continue
            if dtype == "enum":
                info["enum_values"] = re.findall(r"'((?:[^']|'')*)'", ctype)
            if dtype in ("point", "geometry"):
                col_info.append(info)
                continue
            try:
                if not big:
                    nd, nn, mn, mx = q(conn, f"SELECT COUNT(DISTINCT {ident(c)}), SUM({ident(c)} IS NULL), "
                                             f"MIN({ident(c)}), MAX({ident(c)}) FROM {ident(t)}")[0]
                    info.update(distinct=int(nd), nulls=int(nn or 0))
                    if dtype not in ("text", "varchar", "char"):
                        info.update(min=to_json(mn), max=to_json(mx))
                elif (t, c) in indexed:
                    mn, mx = q(conn, f"SELECT MIN({ident(c)}), MAX({ident(c)}) FROM {ident(t)}")[0]
                    info.update(min=to_json(mn), max=to_json(mx))
                # Sample distinct values from a bounded prefix so big tables stay cheap.
                src = f"(SELECT {ident(c)} AS v FROM {ident(t)} LIMIT 5000) s"
                if dtype == "text":
                    src = f"(SELECT LEFT({ident(c)}, 80) AS v FROM {ident(t)} LIMIT 5000) s"
                vals = q(conn, f"SELECT DISTINCT v FROM {src} WHERE v IS NOT NULL LIMIT {N_SAMPLE_VALUES}")
                info["sample_values"] = [to_json(v[0]) for v in vals]
            except pymysql.err.OperationalError as e:
                log.append(f"{t}.{c}: stats skipped ({e.args[0]})")
            col_info.append(info)

        safe_cols = [c[1] for c in tcols if (t, c[1]) not in SENSITIVE and c[3] not in ("point", "geometry")]
        sel = ", ".join(ident(c) for c in safe_cols)
        sample_rows = [dict(zip(safe_cols, map(to_json, r)))
                       for r in q(conn, f"SELECT {sel} FROM {ident(t)} LIMIT {N_SAMPLE_ROWS}")]

        schema["tables"][t] = {
            "row_count": rows,
            "row_count_exact": exact,
            "primary_key": [r[1] for r in pks if r[0] == t],
            "foreign_keys": [{"column": r[1], "ref_table": r[2], "ref_column": r[3], "declared": True}
                             for r in fks if r[0] == t]
                            + [{"column": f["column"], "ref_table": f["ref_table"],
                                "ref_column": f["ref_column"], "declared": False}
                               for f in LOGICAL_FKS if f["table"] == t],
            "columns": col_info,
            "sample_rows": sample_rows,
        }
        print(f"{t:20s} rows={rows:>10,} {'exact' if exact else 'approx'}")

    schema["log"] = log
    (RAW / "schema.json").write_text(json.dumps(schema, indent=2, ensure_ascii=False), encoding="utf-8")
    (RAW / "prompt_schema.txt").write_text(build_prompt_schema(schema), encoding="utf-8")
    conn.close()
    for line in log:
        print("NOTE:", line)


def build_prompt_schema(schema: dict) -> str:
    """Compact CREATE TABLE-style text. Empty tables and sensitive/binary columns are left out."""
    out = []
    for t, info in schema["tables"].items():
        if info["row_count"] == 0:
            continue
        fk_by_col = {f["column"]: f for f in info["foreign_keys"]}
        cols = []
        for c in info["columns"]:
            if (t, c["name"]) in PROMPT_EXCLUDE:
                continue
            line = f"  {ident(c['name'])} {c['type']}"
            if c["name"] in info["primary_key"]:
                line += " PRIMARY KEY" if len(info["primary_key"]) == 1 else ""
            if c["name"] in fk_by_col:
                f = fk_by_col[c["name"]]
                line += f" REFERENCES {f['ref_table']}({f['ref_column']})"
            cols.append((line, PROMPT_COMMENTS.get((t, c["name"]))))
        if len(info["primary_key"]) > 1:
            cols.append((f"  PRIMARY KEY ({', '.join(info['primary_key'])})", None))
        body = []
        for i, (line, comment) in enumerate(cols):
            line += "," if i < len(cols) - 1 else ""
            body.append(f"{line} -- {comment}" if comment else line)
        out.append(f"CREATE TABLE {t} (\n" + "\n".join(body) + "\n);")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
