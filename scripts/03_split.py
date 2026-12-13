"""Stage 3: split pairs into train/val/test by template family (never by random row).

Families whose SQL skeletons coincide after masking literals are merged into one group first,
so a query pattern can never appear in two splits. Groups are assigned whole, per tier, choosing
among many seeded random orderings the assignment closest to the tier targets.

Outputs: data/processed/{train,val,test}.jsonl, split_manifest.json, reports/SPLIT_REPORT.md
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict

from common import ROOT, SEED

DATA = ROOT / "data" / "processed"
TARGETS = {"test": {"easy": 90, "medium": 120, "hard": 90},
           "val": {"easy": 75, "medium": 100, "hard": 75}}
N_TRIALS = 20000


def skeleton(sql: str) -> str:
    s = re.sub(r"'(?:[^']|'')*'", "?", sql)
    s = re.sub(r"\b\d+(\.\d+)?\b", "?", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def merge_families(pairs) -> dict[str, str]:
    """Union-find over families that share a skeleton. Returns family -> group id."""
    parent = {p["family"]: p["family"] for p in pairs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first_family = {}
    for p in pairs:
        sk = skeleton(p["sql"])
        if sk in first_family:
            a, b = find(first_family[sk]), find(p["family"])
            if a != b:
                parent[max(a, b)] = min(a, b)
        else:
            first_family[sk] = p["family"]
    return {f: find(f) for f in parent}


# SQL building blocks. Anything used in val/test must also be seen in train (>= MIN_TRAIN_FEATURE
# times), so held-out failures measure generalization to new patterns, not unseen syntax.
FEATURES = {
    "TIMESTAMPDIFF": r"TIMESTAMPDIFF", "DAYNAME": r"DAYNAME", "DAYOFWEEK": r"DAYOFWEEK", "HOUR": r"\bHOUR\(",
    "MONTH": r"\bMONTH\(", "YEAR": r"\bYEAR\(", "DATE": r"\bDATE\(", "HAVING": r"\bHAVING\b",
    "NOT EXISTS": r"NOT EXISTS", "NOT IN": r"NOT IN \(", "IS NULL": r"IS NULL", "IS NOT NULL": r"IS NOT NULL",
    "LIKE": r"\bLIKE\b", "DISTINCT": r"\bDISTINCT\b", "ORDER BY": r"ORDER BY", "LIMIT": r"\bLIMIT\b",
    "GROUP BY": r"GROUP BY", "AVG": r"\bAVG\(", "SUM": r"\bSUM\(", "MIN": r"\bMIN\(", "MAX": r"\bMAX\(",
    "COUNT DISTINCT": r"COUNT\(DISTINCT", "subquery": r"\(SELECT", "OR": r"\bOR\b",
    "weekday column": r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
}
MIN_TRAIN_FEATURE = 5
VAL_REQUIRED = {"GROUP BY": 10, "ORDER BY": 5, "HAVING": 5}
TEST_REQUIRED = {"GROUP BY": 30, "ORDER BY": 10, "HAVING": 10, "subquery": 10}
MAX_GROUP_SHARE = 0.40  # no single family group may exceed this share of a tier's test set


def group_features(pairs, fam_group) -> dict[str, Counter]:
    feats = defaultdict(Counter)
    for p in pairs:
        g = fam_group[p["family"]]
        for name, pat in FEATURES.items():
            if re.search(pat, p["sql"]):
                feats[g][name] += 1
    return feats


def tier_candidate(tier, groups, rng) -> dict[str, str]:
    """Greedy fill of test then val from a random group order."""
    order = sorted(groups)
    rng.shuffle(order)
    split, counts, i = {}, {"test": 0, "val": 0}, 0
    for target_split in ("test", "val"):
        tgt = TARGETS[target_split][tier]
        while i < len(order) and counts[target_split] < tgt:
            g = order[i]
            i += 1
            # skip a group that would overshoot by more than it closes the gap
            if counts[target_split] + groups[g] - tgt > tgt - counts[target_split]:
                continue
            split[g] = target_split
            counts[target_split] += groups[g]
    return split


def cost(assignment, groups_by_tier, feats) -> float:
    c = 0.0
    split_feats = defaultdict(Counter)
    for tier, groups in groups_by_tier.items():
        counts = Counter()
        n_test = 0
        for g, n in groups.items():
            s = assignment.get(g, "train")
            counts[s] += n
            n_test += s == "test"
            split_feats[s].update(feats[g])
            if s == "test" and n > MAX_GROUP_SHARE * TARGETS["test"][tier]:
                c += 100
        c += sum(abs(counts[s] - TARGETS[s][tier]) for s in ("test", "val"))
        c += 0 if n_test >= 3 else 50  # several distinct patterns in test per tier
    for name in FEATURES:
        held_out = split_feats["val"][name] + split_feats["test"][name]
        if held_out and split_feats["train"][name] < MIN_TRAIN_FEATURE:
            c += 100
    for name, need in VAL_REQUIRED.items():
        c += 100 if split_feats["val"][name] < need else 0
    for name, need in TEST_REQUIRED.items():
        c += 100 if split_feats["test"][name] < need else 0
    return c


def assign(groups_by_tier: dict[str, dict[str, int]], feats) -> tuple[dict[str, str], float]:
    """Search seeded random assignments for the lowest cost. Returns (group -> split, cost)."""
    best, best_cost = None, None
    for trial in range(N_TRIALS):
        assignment = {}
        for tier, groups in groups_by_tier.items():
            assignment.update(tier_candidate(tier, groups, random.Random(f"{SEED}-{tier}-{trial}")))
        c = cost(assignment, groups_by_tier, feats)
        if best_cost is None or c < best_cost:
            best, best_cost = assignment, c
        if best_cost == 0:
            break
    all_groups = [g for groups in groups_by_tier.values() for g in groups]
    return {g: best.get(g, "train") for g in all_groups}, best_cost


def main() -> None:
    pairs = [json.loads(l) for l in open(DATA / "pairs.jsonl", encoding="utf-8")]
    fam_group = merge_families(pairs)

    group_tier = defaultdict(Counter)
    for p in pairs:
        group_tier[fam_group[p["family"]]][p["tier"]] += 1
    mixed = {g: dict(c) for g, c in group_tier.items() if len(c) > 1}
    groups_by_tier = defaultdict(dict)
    for g, c in group_tier.items():
        groups_by_tier[c.most_common(1)[0][0]][g] = sum(c.values())

    feats = group_features(pairs, fam_group)
    group_split, best_cost = assign(groups_by_tier, feats)
    print("best assignment cost:", best_cost)
    splits = defaultdict(list)
    for p in pairs:
        p["split_group"] = fam_group[p["family"]]
        splits[group_split[p["split_group"]]].append(p)

    for name in ("train", "val", "test"):
        rows = sorted(splits[name], key=lambda r: r["id"])
        random.Random(f"{SEED}-{name}").shuffle(rows)
        with open(DATA / f"{name}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- leakage checks
    def keyset(split, key):
        return {key(p) for p in splits[split]}
    checks = {}
    for a, b in (("train", "test"), ("train", "val"), ("val", "test")):
        for label, key in (("family", lambda p: p["family"]), ("template", lambda p: p["template_id"]),
                           ("identical SQL", lambda p: p["sql"]), ("SQL skeleton", lambda p: skeleton(p["sql"])),
                           ("identical question", lambda p: p["question"].lower())):
            checks[f"{a} vs {b}: shared {label}"] = len(keyset(a, key) & keyset(b, key))
    assert all(v == 0 for v in checks.values()), checks
    coverage = {}
    for name, pat in FEATURES.items():
        coverage[name] = {s: sum(bool(re.search(pat, p["sql"])) for p in splits[s]) for s in ("train", "val", "test")}

    manifest = {"seed": SEED, "family_to_group": fam_group, "group_to_split": group_split,
                "merged_groups": {g: sorted(f for f, gg in fam_group.items() if gg == g)
                                  for g in set(fam_group.values())
                                  if sum(1 for gg in fam_group.values() if gg == g) > 1},
                "mixed_tier_groups": mixed}
    (DATA / "split_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    write_report(splits, checks, manifest, coverage)
    for name in ("train", "val", "test"):
        print(name, len(splits[name]), dict(Counter(p["tier"] for p in splits[name])))
    print("all leakage checks passed:", checks)


def write_report(splits, checks, manifest, coverage) -> None:
    tiers = ("easy", "medium", "hard")
    L = ["# Stage 3 split report", "",
         "Pairs are split by **template family**: every pair of a family lands in the same split, so "
         "no question pattern in test or val is ever seen in training. Families whose SQL skeletons "
         "coincide after masking literals were merged before splitting.", "",
         "## Tier distribution", "",
         "| Split | Easy | Medium | Hard | Total | Families | Templates |",
         "|---|---|---|---|---|---|---|"]
    for name in ("train", "val", "test"):
        c = Counter(p["tier"] for p in splits[name])
        tot = len(splits[name])
        cells = [f"{c[t]} ({c[t] / tot:.0%})" for t in tiers]
        L.append(f"| {name} | {' | '.join(cells)} | {tot} | {len({p['family'] for p in splits[name]})} | "
                 f"{len({p['template_id'] for p in splits[name]})} |")
    L += ["", "Targets: train ~2,000, val ~250 (75/100/75), test ~300 (90/120/90).", "",
          "## Leakage checks", "", "| Check | Overlap |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in checks.items()]
    L += ["", "## SQL feature coverage (pairs using each feature)", "",
          f"Every feature used in val or test appears at least {MIN_TRAIN_FEATURE} times in train, so held-out "
          "errors reflect new query patterns rather than syntax the model never saw.", "",
          "| Feature | Train | Val | Test |", "|---|---|---|---|"]
    L += [f"| {k} | {v['train']} | {v['val']} | {v['test']} |" for k, v in coverage.items()]
    for name in ("val", "test"):
        L += ["", f"## {name.capitalize()} families", "", "| Tier | Family | Templates | Pairs |", "|---|---|---|---|"]
        fams = defaultdict(lambda: [set(), 0, ""])
        for p in splits[name]:
            f = fams[p["family"]]
            f[0].add(p["template_id"]); f[1] += 1; f[2] = p["tier"]
        for fam, (tpls, n, tier) in sorted(fams.items(), key=lambda kv: (tiers.index(kv[1][2]), kv[0])):
            L.append(f"| {tier} | {fam} | {', '.join(sorted(tpls))} | {n} |")
    if manifest["merged_groups"]:
        L += ["", "## Families merged because their SQL skeletons coincide", ""]
        L += [f"- {', '.join(v)}" for v in manifest["merged_groups"].values()]
    if manifest["mixed_tier_groups"]:
        L += ["", "## Groups spanning tiers (stratified by majority tier)", ""]
        L += [f"- {g}: {c}" for g, c in manifest["mixed_tier_groups"].items()]
    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    (out / "SPLIT_REPORT.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
