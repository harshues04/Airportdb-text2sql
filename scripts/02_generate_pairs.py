"""Stage 2: generate question -> SQL pairs from templates and validate them against airportdb.

  python scripts/02_generate_pairs.py            full run
  python scripts/02_generate_pairs.py --smoke    one instance per template (quick template check)

Outputs:
  data/processed/pairs.jsonl            accepted pairs (input to Stage 3 split)
  data/processed/rejected.jsonl         rejected candidates with reason
  data/processed/generation_stats.json  counts per tier/template/reason
  data/processed/spotcheck_sample.md    50 random pairs for manual review

Every accepted pair executed successfully within the timeout and returned a non-empty,
non-degenerate result. Deterministic for a fixed database and SEED.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import random
import re
import sys
import time
from collections import Counter, defaultdict

import pymysql

from common import ROOT, SEED, connect, execute, to_json
from pair_templates import TEMPLATES

OUT = ROOT / "data" / "processed"
TIER_TARGETS = {"easy": 765, "medium": 1020, "hard": 765}  # train+val+test after split
OVERGEN = 1.15            # generate extra so template-level splitting has slack
MAX_COPIES_PER_SQL = 3    # same SQL may appear with up to 3 different phrasings
MAX_ROWS = 5000
FLIGHT_START, FLIGHT_END = dt.date(2015, 6, 1), dt.date(2015, 8, 31)
WX_START, WX_END = dt.date(2005, 1, 1), dt.date(2015, 12, 30)
FORBIDDEN = re.compile(r"\b(NOW|CURDATE|CURRENT_DATE|CURRENT_TIMESTAMP|SYSDATE|UTC_DATE)\b|"
                       r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|GRANT|TRUNCATE)\b", re.I)


# --------------------------------------------------------------------------- value pools

def tc(s: str) -> str:
    """Title-case an upper-case DB value for use in a question ('NEW YORK' -> 'New York')."""
    return " ".join(w.capitalize() for w in s.split(" "))


def clean(*vals) -> bool:
    return all(v is not None and "'" not in str(v) and "\\" not in str(v) and str(v).strip() == str(v)
               and str(v) != "" for v in vals)


def rows(conn, sql):
    return execute(conn, sql)[1]


def fmt_date(d: dt.date, rng: random.Random, year: bool = False) -> str:
    opts = [d.isoformat(), f"{d:%B} {d.day}, {d.year}", f"{d.day} {d:%B} {d.year}",
            f"{d.month}/{d.day}/{d.year}"]
    if not year:  # flight data is summer 2015 only, so a year-less date is unambiguous
        opts += [f"{d:%b} {d.day}", f"{d:%B} {d.day}"]
    return rng.choice(opts)


def month_info(y: int, m: int):
    start = dt.date(y, m, 1)
    end = dt.date(y + (m == 12), m % 12 + 1, 1)
    return start, end


def load_pools(conn, rng: random.Random) -> dict:
    P: dict = {}
    dup_names = {r[0] for r in rows(conn, "SELECT name FROM airport GROUP BY name HAVING COUNT(*) > 1")}
    busy = [r[0] for r in rows(conn, "SELECT `from`, COUNT(*) AS n FROM flight GROUP BY `from` "
                                     "ORDER BY n DESC, `from` LIMIT 400")]
    ap = rows(conn, "SELECT a.airport_id, a.iata, a.name, g.city, g.country FROM airport a "
                    "JOIN airport_geo g ON g.airport_id = a.airport_id "
                    f"WHERE a.iata IS NOT NULL AND a.airport_id IN ({','.join(map(str, busy))}) "
                    "ORDER BY a.airport_id")
    P["ap"] = [dict(iata=i, name=n, name_q=tc(n), city=c, city_q=tc(c), country=co, country_q=tc(co))
               for _, i, n, c, co in ap if clean(i, n, c, co) and n not in dup_names]
    P["city"] = sorted({(a["city"], a["country"]) for a in P["ap"]})
    P["city"] = [dict(city=c, city_q=tc(c), country=co, country_q=tc(co)) for c, co in P["city"]]

    rt = rows(conn, "SELECT s.flightno, a1.iata, a2.iata, g1.city, g2.city, g1.country, g2.country, "
                    "l.airlinename, l.iata FROM flightschedule s "
                    "JOIN airport a1 ON a1.airport_id = s.`from` JOIN airport a2 ON a2.airport_id = s.`to` "
                    "JOIN airport_geo g1 ON g1.airport_id = s.`from` JOIN airport_geo g2 ON g2.airport_id = s.`to` "
                    "JOIN airline l ON l.airline_id = s.airline_id "
                    "WHERE a1.iata IS NOT NULL AND a2.iata IS NOT NULL ORDER BY s.flightno")
    P["route"] = [dict(flightno=f, from_iata=a, to_iata=b, from_city_q=tc(c1), to_city_q=tc(c2),
                       from_country=k1, to_country=k2, from_country_q=tc(k1), to_country_q=tc(k2),
                       airline=al, airline_iata=ai)
                  for f, a, b, c1, c2, k1, k2, al, ai in rt if clean(f, a, b, c1, c2, k1, k2, al)]

    P["al"] = [dict(iata=i, name=n) for i, n in rows(conn, "SELECT iata, airlinename FROM airline ORDER BY airline_id")
               if clean(i, n) and len(n) < 30]  # 30-char names are truncated in the DB
    P["gc"] = [dict(country=c, q=tc(c)) for (c,) in rows(
        conn, "SELECT country FROM airport_geo GROUP BY country HAVING COUNT(*) >= 15 ORDER BY country") if clean(c)]
    P["pc"] = [dict(country=c) for (c,) in rows(
        conn, "SELECT country FROM passengerdetails GROUP BY country HAVING COUNT(*) >= 50 ORDER BY country") if clean(c)]
    P["pcity"] = [dict(city=c) for (c,) in rows(
        conn, "SELECT city FROM passengerdetails GROUP BY city HAVING COUNT(*) BETWEEN 2 AND 20 ORDER BY city") if clean(c)]
    P["ec"] = [dict(country=c) for (c,) in rows(
        conn, "SELECT country FROM employee GROUP BY country HAVING COUNT(*) >= 3 ORDER BY country") if clean(c)]

    pax = rows(conn, "SELECT p.passenger_id, p.firstname, p.lastname, p.passportno FROM passenger p "
                     "JOIN (SELECT firstname, lastname FROM passenger GROUP BY firstname, lastname "
                     "HAVING COUNT(*) = 1) u ON u.firstname = p.firstname AND u.lastname = p.lastname "
                     "ORDER BY p.passenger_id")
    pax = [r for r in pax if clean(r[1], r[2], r[3]) and '"' not in r[1] + r[2]]
    P["pax"] = [dict(id=i, firstname=f, lastname=l, full=f"{f} {l}", passportno=pp)
                for i, f, l, pp in rng.sample(pax, 3000)]
    emp = rows(conn, "SELECT firstname, lastname FROM employee GROUP BY firstname, lastname "
                     "HAVING COUNT(*) = 1 ORDER BY firstname, lastname")
    P["emp"] = [dict(firstname=f, lastname=l, full=f"{f} {l}") for f, l in emp if clean(f, l)]
    P["fno"] = [dict(flightno=f) for (f,) in rows(conn, "SELECT flightno FROM flightschedule ORDER BY flightno")]

    ids = [r[0] for r in rows(conn, "SELECT flight_id FROM flight ORDER BY flight_id")]
    pick = sorted(rng.sample(ids, 3000))
    P["fid"] = []
    for i in range(0, len(pick), 500):
        chunk = ",".join(map(str, pick[i:i + 500]))
        for fid, fno, dep in rows(conn, f"SELECT flight_id, flightno, departure FROM flight "
                                        f"WHERE flight_id IN ({chunk}) ORDER BY flight_id"):
            d = dep.date()
            P["fid"].append(dict(id=fid, flightno=fno, date=d.isoformat(),
                                 next=(d + dt.timedelta(days=1)).isoformat(), date_q=fmt_date(d, rng)))

    max_bid = rows(conn, "SELECT MAX(booking_id) FROM booking")[0][0]
    bids = sorted(rng.sample(range(1, max_bid + 1), 6000))
    P["trip"] = []
    for i in range(0, len(bids), 500):
        chunk = ",".join(map(str, bids[i:i + 500]))
        for r in rows(conn, "SELECT b.flight_id, p.passportno, p.firstname, p.lastname, f.flightno, f.departure, "
                            "a1.iata, a2.iata, l.airlinename FROM booking b "
                            "JOIN passenger p ON p.passenger_id = b.passenger_id "
                            "JOIN flight f ON f.flight_id = b.flight_id "
                            "JOIN airport a1 ON a1.airport_id = f.`from` JOIN airport a2 ON a2.airport_id = f.`to` "
                            "JOIN airline l ON l.airline_id = f.airline_id "
                            f"WHERE b.booking_id IN ({chunk}) ORDER BY b.booking_id"):
            fid, pp, fn, ln, fno, dep, fi, ti, al = r
            if not clean(pp, fn, ln, fi, ti, al) or '"' in fn + ln:
                continue
            d = dep.date()
            ms, me = month_info(d.year, d.month)
            P["trip"].append(dict(flight_id=fid, passportno=pp, firstname=fn, lastname=ln, full=f"{fn} {ln}",
                                  flightno=fno, date=d.isoformat(), next=(d + dt.timedelta(days=1)).isoformat(),
                                  date_q=fmt_date(d, rng), from_iata=fi, to_iata=ti, airline=al,
                                  m_start=ms.isoformat(), m_end=me.isoformat(),
                                  m_q=rng.choice([f"{d:%B} {d.year}", f"{d:%B}"])))

    types = rows(conn, "SELECT DISTINCT t.identifier FROM airplane p JOIN airplane_type t ON t.type_id = p.type_id "
                       "ORDER BY t.identifier")
    alias = {"Airbus-A320-Familie": "Airbus A320 family", "Embraer-ERJ-145-Familie": "Embraer ERJ-145 family"}
    P["atype"] = [dict(identifier=t, q=alias.get(t, t)) for (t,) in types]
    return P


DEPTS = [("Marketing", ["marketing"]), ("Buchhaltung", ["accounting", "accounts", "finance/accounting"]),
         ("Management", ["management"]), ("Logistik", ["logistics"]),
         ("Flugfeld", ["airfield", "airfield operations"])]
WEATHER = [("weather LIKE '%Regen%'", ["rain", "rainfall"]), ("weather LIKE '%Schneefall%'", ["snow", "snowfall"]),
           ("weather LIKE '%Nebel%'", ["fog"]), ("weather LIKE '%Gewitter%'", ["thunderstorms", "a thunderstorm"])]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def sample_slot(kind: str, P: dict, rng: random.Random):
    if kind in P:
        return dict(rng.choice(P[kind]))
    if kind == "d":
        d = FLIGHT_START + dt.timedelta(days=rng.randrange((FLIGHT_END - FLIGHT_START).days + 1))
        return dict(iso=d.isoformat(), next=(d + dt.timedelta(days=1)).isoformat(), q=fmt_date(d, rng))
    if kind == "dr":
        n = rng.randint(3, 10)
        s = FLIGHT_START + dt.timedelta(days=rng.randrange((FLIGHT_END - FLIGHT_START).days - n))
        e = s + dt.timedelta(days=n - 1)
        return dict(start=s.isoformat(), end=(e + dt.timedelta(days=1)).isoformat(),
                    start_q=fmt_date(s, rng), end_q=fmt_date(e, rng))
    if kind == "m":
        m = rng.choice([6, 7, 8])
        s, e = month_info(2015, m)
        return dict(start=s.isoformat(), end=e.isoformat(),
                    q=rng.choice([f"{s:%B} 2015", f"{s:%B}", f"{s:%b} 2015", f"2015-{m:02d}"]))
    if kind == "wd":
        c = rng.choice(WEEKDAYS)
        return dict(col=c, name=c.capitalize())
    if kind == "dept":
        de, ens = rng.choice(DEPTS)
        return dict(de=de, en=rng.choice(ens))
    if kind == "wx":
        cond, ens = rng.choice(WEATHER)
        return dict(cond=cond, en=rng.choice(ens))
    if kind == "y":
        y = rng.randint(2005, 2015)
        return dict(y=y, start=f"{y}-01-01", end=f"{y + 1}-01-01")
    if kind == "yy":
        y = rng.randint(2005, 2014)
        return dict(y1=y, y2=y + 1, start=f"{y}-01-01", end=f"{y + 2}-01-01")
    if kind == "ym":
        y, m = rng.randint(2005, 2015), rng.randint(1, 12)
        s, e = month_info(y, m)
        return dict(start=s.isoformat(), end=e.isoformat(), q=rng.choice([f"{s:%B} {y}", f"{s:%b} {y}", f"{y}-{m:02d}"]))
    if kind == "wdate":
        d = WX_START + dt.timedelta(days=rng.randrange((WX_END - WX_START).days + 1))
        return dict(iso=d.isoformat(), q=fmt_date(d, rng, year=True))
    if kind == "hour":
        h = rng.randint(0, 22)
        lab = lambda x: f"{x % 12 or 12} {'am' if x < 12 else 'pm'}"
        return dict(start=f"{h:02d}:00:00", end=f"{h + 1:02d}:00:00",
                    q=rng.choice([f"{h:02d}:00 and {h + 1:02d}:00", f"{lab(h)} and {lab(h + 1)}"]))
    raise KeyError(f"unknown slot pool {kind}")


# --------------------------------------------------------------------------- question noise

FILLERS = ["hey, ", "quick q: ", "can you tell me ", "pls ", "I need to know ", "hi - ", "so ", "question: "]
ABBREV = [(r"\bpassengers\b", "pax"), (r"\bnumber of\b", "# of"), (r"\baverage\b", "avg"),
          (r"\bflights\b", "flts"), (r"\bplease\b", "pls"), (r"\bdepartures\b", "deps"),
          (r"\bemployees\b", "staff")]
TYPO_WORDS = {"flights", "passengers", "airport", "airports", "airline", "airlines", "bookings", "between",
              "average", "number", "which", "employees", "departed", "scheduled", "department", "temperature",
              "weather", "highest", "different", "aircraft", "capacity", "booking", "revenue"}


def add_typo(word: str, rng: random.Random) -> str:
    i = rng.randrange(1, len(word) - 2)
    return word[:i] + word[i + 1] + word[i] + word[i + 2:] if rng.random() < 0.6 else word[:i] + word[i + 1:]


def slot_words(vals) -> set[str]:
    """Lower-cased words of every string slot value; noise never edits these (entity names stay exact)."""
    if isinstance(vals, dict):
        return set().union(*(slot_words(v) for v in vals.values())) if vals else set()
    return {w.lower() for w in str(vals).split()}


def add_noise(q: str, rng: random.Random, protected: set[str] = frozenset()) -> tuple[str, list[str]]:
    applied = []
    if rng.random() < 0.12:
        pat, rep = rng.choice(ABBREV)
        q2 = re.sub(pat, rep, q, count=1, flags=re.I)
        if q2 != q:
            q, applied = q2, applied + ["abbrev"]
    if rng.random() < 0.10:
        words = q.split(" ")
        cands = [i for i, w in enumerate(words)
                 if w.lower().strip("?,.") in TYPO_WORDS and w.lower().strip("?,.") not in protected]
        if cands:
            i = rng.choice(cands)
            core = words[i].rstrip("?,.")
            words[i] = add_typo(core, rng) + words[i][len(core):]
            q, applied = " ".join(words), applied + ["typo"]
    if rng.random() < 0.12:
        q, applied = rng.choice(FILLERS) + q[0].lower() + q[1:], applied + ["filler"]
    if rng.random() < 0.20:
        q, applied = q.rstrip("?. "), applied + ["no_punct"]
    if rng.random() < 0.18:
        q, applied = q.lower(), applied + ["lowercase"]
    return q, applied


# --------------------------------------------------------------------------- generation

def render(t: dict, P: dict, rng: random.Random):
    vals = {}
    for name, spec in t["slots"].items():
        vals[name] = rng.choice(spec[1]) if isinstance(spec, tuple) else sample_slot(spec, P, rng)
    return t["sql"].format_map(vals), vals


def check_result(conn, t: dict, sql: str) -> tuple[str | None, dict]:
    """Run gold SQL. Returns (reject reason or None, info)."""
    try:
        cols, res, ms = execute(conn, sql)
    except pymysql.err.OperationalError as e:
        code = e.args[0]
        if code in (3024, 1317):
            return "timeout", {"error": str(e.args[1])[:200]}
        if code in (2006, 2013):
            raise
        return "sql_error", {"error": f"{code}: {e.args[1]}"[:300]}
    except pymysql.MySQLError as e:
        return "sql_error", {"error": str(e)[:300]}
    info = {"columns": cols, "row_count": len(res), "exec_ms": round(ms, 1),
            "result_preview": [[to_json(v) for v in r] for r in res[:5]]}
    if not res:
        return "empty_result", info
    if len(res) == 1 and all(v is None or v == 0 for v in res[0]):
        return "degenerate_result", info
    if len(res) > MAX_ROWS:
        return "too_many_rows", info
    if t["tie"] is not None:
        m = re.search(r"LIMIT (\d+)$", sql)
        k = int(m.group(1))
        _, more, _ = execute(conn, sql[:m.start()] + f"LIMIT {k + 1}")
        if len(more) > k and more[k - 1][t["tie"]] == more[k][t["tie"]]:
            return "tie_at_limit", info
    norm = sorted(json.dumps([to_json(v) for v in r], default=str) for r in res)
    info["result_hash"] = hashlib.sha1("\n".join(norm).encode()).hexdigest()[:16]
    return None, info


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="one instance per template, no output files")
    args = ap.parse_args()

    for t in TEMPLATES:
        assert not FORBIDDEN.search(t["sql"]), f"forbidden keyword in {t['id']}"
        assert t["id"][0] == t["tier"][0], f"tier/prefix mismatch: {t['id']}"
    ids = [t["id"] for t in TEMPLATES]
    assert len(ids) == len(set(ids)), "duplicate template ids"

    conn = connect()
    P = load_pools(conn, random.Random(SEED))
    print("pools:", {k: len(v) for k, v in P.items()}, flush=True)

    by_tier = defaultdict(list)
    for t in TEMPLATES:
        by_tier[t["tier"]].append(t)
    per_template = {tier: math.ceil(TIER_TARGETS[tier] * OVERGEN / len(ts)) for tier, ts in by_tier.items()}
    print("templates per tier:", {k: len(v) for k, v in by_tier.items()}, "instances per template:", per_template,
          flush=True)

    accepted, rejected = [], []
    dup_skips = Counter()
    t_start = time.time()
    for n_t, t in enumerate(TEMPLATES, 1):
        rng = random.Random(f"{SEED}-{t['id']}")
        want = 1 if args.smoke else per_template[t["tier"]]
        attempts_max = 3 if args.smoke else want * 4
        got, attempts = 0, 0
        sql_copies, seen_pairs = Counter(), set()
        phrasings = list(range(len(t["qs"])))
        rng.shuffle(phrasings)
        while got < want and attempts < attempts_max:
            attempts += 1
            sql, vals = render(t, P, rng)
            pi = phrasings[(got + attempts) % len(phrasings)]
            question = t["qs"][pi].format_map(vals)
            question, noise = add_noise(question, rng, slot_words(vals))
            if sql_copies[sql] >= MAX_COPIES_PER_SQL or (sql, question) in seen_pairs:
                dup_skips[t["id"]] += 1
                continue
            try:
                reason, info = check_result(conn, t, sql)
            except pymysql.err.OperationalError:
                conn = connect()
                reason, info = "connection_lost", {}
            rec = dict(template_id=t["id"], family=t["family"], tier=t["tier"], question=question, sql=sql,
                       phrasing=pi, noise=noise, slots=vals, order_sensitive=bool(re.search(r"\bORDER BY\b", sql)),
                       tie_key=t["tie"], **info)
            if reason:
                rejected.append({"reason": reason, **rec})
                if args.smoke:
                    print(f"  REJECT {t['id']}: {reason} {info.get('error', '')}", flush=True)
                continue
            sql_copies[sql] += 1
            seen_pairs.add((sql, question))
            accepted.append(rec)
            got += 1
        line = f"[{n_t}/{len(TEMPLATES)}] {t['id']:40s} accepted {got}/{want} attempts {attempts}"
        if args.smoke and got == 0:
            line += "  <-- NO ACCEPTED INSTANCE"
        print(line, f"elapsed {time.time() - t_start:.0f}s", flush=True)

    conn.close()
    reasons = Counter(r["reason"] for r in rejected)
    tiers = Counter(a["tier"] for a in accepted)
    total = len(accepted) + len(rejected)
    print(f"\naccepted {len(accepted)}  rejected {len(rejected)}  "
          f"rejection rate {len(rejected) / max(total, 1):.1%}  reasons {dict(reasons)}")
    print("accepted per tier:", dict(tiers))
    if args.smoke:
        return

    for i, a in enumerate(accepted):
        a["id"] = f"q{i:05d}"
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "pairs.jsonl", "w", encoding="utf-8") as f:
        for a in accepted:
            f.write(json.dumps({"id": a.pop("id"), **a}, ensure_ascii=False, default=str) + "\n")
    with open(OUT / "rejected.jsonl", "w", encoding="utf-8") as f:
        for r in rejected:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")

    per_tpl = defaultdict(lambda: {"accepted": 0, "rejected": Counter()})
    for a in accepted:
        per_tpl[a["template_id"]]["accepted"] += 1
    for r in rejected:
        per_tpl[r["template_id"]]["rejected"][r["reason"]] += 1
    stats = {
        "seed": SEED, "templates": len(TEMPLATES), "families": len({t["family"] for t in TEMPLATES}),
        "templates_per_tier": {k: len(v) for k, v in by_tier.items()},
        "accepted": len(accepted), "rejected": len(rejected),
        "rejection_rate": round(len(rejected) / max(total, 1), 4),
        "rejected_by_reason": dict(reasons), "duplicate_skips": sum(dup_skips.values()),
        "accepted_per_tier": dict(tiers),
        "noise_applied": dict(Counter(n for a in accepted for n in a["noise"])),
        "pairs_with_noise": sum(1 for a in accepted if a["noise"]),
        "per_template": {k: {"accepted": v["accepted"], "rejected": dict(v["rejected"])} for k, v in per_tpl.items()},
    }
    (OUT / "generation_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")

    lines = ["# Stage 2 spot-check sample", "", f"50 random accepted pairs (seed {SEED}).", ""]
    for a in random.Random(SEED).sample(accepted, min(50, len(accepted))):
        lines += [f"### {a['template_id']} ({a['tier']})", f"**Q:** {a['question']}", "",
                  f"```sql\n{a['sql']}\n```", f"rows: {a['row_count']}, preview: `{a['result_preview'][:2]}`", ""]
    (OUT / "spotcheck_sample.md").write_text("\n".join(lines), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
