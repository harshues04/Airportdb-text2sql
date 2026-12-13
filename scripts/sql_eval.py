"""Scoring helpers shared by Stage 5 (evaluation) and Stage 7 (serving correctness check).

Execution accuracy follows Spider/BIRD practice: run predicted and gold SQL on the database and
compare result sets. Rows are compared as multisets (order-insensitive) unless the gold query has
ORDER BY; numbers are rounded to 4 decimals; column order may differ (a permutation of the gold
columns is accepted) but extra or missing columns count as wrong.
"""

from __future__ import annotations

import datetime as dt
import decimal
import itertools
import re
from collections import Counter

import pymysql
import sqlglot
from sqlglot import exp

FORBIDDEN = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|GRANT|REVOKE|TRUNCATE|"
                       r"RENAME|LOAD|HANDLER|CALL|LOCK|UNLOCK|SET|INTO\s+OUTFILE|INTO\s+DUMPFILE)\b", re.I)


# --------------------------------------------------------------------------- execution

def is_safe_select(sql: str) -> bool:
    s = sql.strip().rstrip(";")
    return bool(s) and ";" not in s and bool(re.match(r"^\s*(SELECT|WITH)\b", s, re.I)) and not FORBIDDEN.search(s)


def norm_value(v):
    if isinstance(v, (decimal.Decimal, float)):
        return round(float(v), 4)
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return float(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    return v


def run_sql(conn, sql: str) -> dict:
    """Execute; returns {"ok", "rows", "error_code", "error"}. Rows are normalized tuples."""
    if not is_safe_select(sql):
        return {"ok": False, "rows": None, "error_code": "unsafe", "error": "not a single SELECT statement"}
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = [tuple(norm_value(v) for v in r) for r in cur.fetchall()]
        return {"ok": True, "rows": rows, "error_code": None, "error": None}
    except pymysql.MySQLError as e:
        code = e.args[0] if e.args else None
        return {"ok": False, "rows": None, "error_code": code, "error": str(e.args[1] if len(e.args) > 1 else e)[:300]}


# --------------------------------------------------------------------------- result comparison

def _key(r):
    return tuple((0, "") if v is None else (1, v) if isinstance(v, float) else (2, str(v)) for v in r)


def results_match(gold: list[tuple], pred: list[tuple], ordered: bool, tie_key: int | None = None,
                  allow_extra_cols: bool = False) -> bool:
    """Strict by default. allow_extra_cols=True (secondary metric) accepts predictions that return
    every gold column plus additional ones."""
    if len(gold) != len(pred):
        return False
    if not gold:
        return True
    ncol = len(gold[0])
    pcol = len(pred[0])
    if any(len(r) != pcol for r in pred) or pcol < ncol or (pcol > ncol and not allow_extra_cols):
        return False
    if pcol > 8:
        perms = [tuple(range(ncol))]
    else:
        perms = list(itertools.permutations(range(pcol), ncol))
    for perm in perms:
        p = [tuple(r[i] for i in perm) for r in pred]
        if Counter(p) != Counter(gold):
            continue
        if not ordered or p == gold:
            return True
        # ordered and same multiset but different sequence: accept if only tied rows were swapped
        if tie_key is not None and [r[tie_key] for r in p] == [r[tie_key] for r in gold]:
            return True
    return False


# --------------------------------------------------------------------------- SQL structure

def normalize_sql(sql: str) -> str | None:
    try:
        return sqlglot.transpile(sql, read="mysql", write="mysql", pretty=False, normalize=True,
                                 identify=False)[0].lower().replace("`", "")
    except Exception:
        return None


def exact_match(pred: str, gold: str) -> bool:
    a, b = normalize_sql(pred), normalize_sql(gold)
    return a is not None and a == b


def _parts(sql: str) -> dict | None:
    try:
        tree = sqlglot.parse_one(sql, read="mysql")
    except Exception:
        return None
    alias = {}
    for t in tree.find_all(exp.Table):
        alias[(t.alias or t.name).lower()] = t.name.lower()

    def col(c: exp.Column) -> str:
        tbl = alias.get(c.table.lower(), c.table.lower()) if c.table else ""
        return f"{tbl}.{c.name.lower()}"

    joins = set()
    for j in tree.find_all(exp.Join):
        on = j.args.get("on")
        if on is not None:
            for eq in on.find_all(exp.EQ):
                cols = sorted(col(c) for c in eq.find_all(exp.Column))
                if len(cols) == 2:
                    joins.add(tuple(cols))
        for u in j.args.get("using") or []:
            joins.add(("using", u.name.lower()))
    aggs = Counter(type(a).__name__.lower() for a in tree.find_all(exp.AggFunc))
    group = {c for g in tree.find_all(exp.Group) for c in map(col, g.find_all(exp.Column))}
    filt_cols, filt_lits = set(), set()
    for w in list(tree.find_all(exp.Where)) + list(tree.find_all(exp.Having)):
        filt_cols |= {col(c) for c in w.find_all(exp.Column)}
        filt_lits |= {str(l.this).lower() for l in w.find_all(exp.Literal)}
    return {"tables": set(alias.values()), "joins": joins, "aggs": aggs, "group": group,
            "filter_cols": filt_cols, "filter_lits": filt_lits}


def classify_error(pred_sql: str, gold_sql: str, exec_result: dict) -> str:
    """Error type for a wrong prediction."""
    if not pred_sql:
        return "no_sql"
    if exec_result["error_code"] == "unsafe":
        return "unsafe"
    if exec_result["error_code"] in (3024, 1317):
        return "timeout"
    if exec_result["error_code"] == 1146:  # table does not exist
        return "wrong_table"
    if exec_result["error_code"] in (1054, 1052):  # column does not exist / ambiguous (schema hallucination)
        return "unknown_column"
    if not exec_result["ok"]:
        return "syntax"
    p, g = _parts(pred_sql), _parts(gold_sql)
    if p is None:
        return "syntax"
    if g is None:
        return "other"
    if p["tables"] != g["tables"]:
        return "wrong_table"
    if p["joins"] != g["joins"]:
        return "wrong_join"
    if p["aggs"] != g["aggs"] or p["group"] != g["group"]:
        return "wrong_aggregation"
    if p["filter_cols"] != g["filter_cols"] or p["filter_lits"] != g["filter_lits"]:
        return "wrong_filter"
    return "other"
