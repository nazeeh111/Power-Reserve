"""Independent replay audit. No imports from the scheduler, generator or analysis."""

import hashlib
import itertools
import json
import random
from collections import Counter
from functools import cache
from pathlib import Path
from statistics import mean

from checker import bound, execute, reachable, require, step, validate

ARMS = {
    "reference",
    "static",
    "queue",
    "elastic",
    "pfi",
    "equal",
    "original",
    "reserve",
    "exact",
    "offline",
}


def load(name, digest=None):
    path = Path("results") / name
    data = path.read_bytes()
    if digest is not None:
        require(
            hashlib.sha256(data).hexdigest() == digest, f"digest mismatch in {name}"
        )
    if name.endswith("jsonl"):
        return [json.loads(r) for r in data.splitlines()]
    return json.loads(data)


def oracle(c):
    """Cache exact queries by ceilings and locked rows within one workload.

    Discard a command only when even this job alone could never finish.
    Then combine the surviving job transitions forward under shared limits.
    """
    jobs = c["jobs"]
    solo = [dict(c, jobs=[j], idle=0) for j in jobs]

    @cache
    def transitions(i, cell, t, caps):
        job = jobs[i]
        options = []
        for command in range(-1, len(job["modes"]) + 1):
            try:
                dest, w = step(solo[i], t, [cell], [command], caps[0] - c["idle"])
            except ValueError:
                continue
            if len(caps) == 1 or transitions(i, dest[0], t + 1, caps[1:]):
                options.append((int(command != 0), w, dest[0]))
        return options

    @cache
    def run(limits, prefix):
        state = ((0, 0, False),) * len(jobs)
        for t, a in enumerate(prefix):
            try:
                state = step(c, t, state, a, limits[t])[0]
            except ValueError:
                return False
        states = {state}
        for t in range(len(prefix), c["slots"]):
            layer = set()
            for s in states:
                choices = [
                    transitions(i, cell, t, limits[t:]) for i, cell in enumerate(s)
                ]
                for move in itertools.product(*choices):
                    if (
                        sum(p[0] for p in move) <= c["workers"]
                        and c["idle"] + sum(p[1] for p in move) <= limits[t]
                    ):
                        layer.add(tuple(p[2] for p in move))
            states = layer
            if not states:
                return False
        return True

    def possible(es, prefix=(), extra=None):
        limits = [bound(c, es, t) for t in range(c["slots"])]
        if extra is not None:
            t, w = extra
            limits[t] = min(limits[t], w)
        return run(tuple(limits), tuple(map(tuple, prefix)))

    return possible


def verify_decisions(c, r, possible):
    """Check the plan that existed before each decision, including declined events."""
    plan = {"actions": c["reference_actions"], "power": c["baseline"]}
    arm = r["arm"]
    es = c["requests"]
    yes = [e for e in es if e["id"] in r["accepted"]]
    require(r["accepted"] == [e["id"] for e in yes], "event IDs")
    execute(c, yes, r["robust"])
    if arm == "reference":
        require(
            not yes and not r["log"] and not r["rejected"] and r["robust"] == plan,
            "reference",
        )
        return 0
    require(r["rejected"] == [e["id"] for e in es if e not in yes], "rejections")
    require(len(r["log"]) == len(es), "log length")
    require([d["id"] for d in r["log"]] == [e["id"] for e in es], "log order")
    if arm == "offline":
        best = next(group for group in (es, es[:1], es[1:], []) if possible(group))
        require(
            yes == best
            and all(
                d["status"] == ("accepted" if e in yes else "omitted")
                for d, e in zip(r["log"], es)
            ),
            "advance optimum",
        )
        return 0
    accepted = []
    refusals = 0
    for e, d in zip(es, r["log"]):
        prefix = plan["actions"][: e["start"]]
        trial = accepted + [e]
        require((d["status"] == "accepted") == (e in yes), "acceptance log")
        if arm in ("reserve", "original"):
            require(0 < d["nodes"] <= 13, "state budget")
        if e in yes:
            plan = d["witness"]
            require(plan["actions"][: e["start"]] == prefix, "changed history")
            execute(c, trial, plan)
            accepted = trial
            continue
        refusals += 1
        lost = possible(trial, prefix)
        if arm in ("original", "reserve", "exact"):
            require(d["status"] in ("unknown", "proved"), "refusal status")
            if d["status"] == "proved":
                require(not lost, "false proof")
            else:
                require(arm != "exact" and d["nodes"] == 13, "invalid cutoff")
        else:
            require(d["status"] in ("cap", "deadline"), "heuristic status")
        cause = (
            "feasible"
            if lost
            else "standalone"
            if not possible([e])
            else "earlier cap"
            if not possible(trial)
            else "executed prefix"
        )
        require(d["lost"] is lost and d["diagnosis"] == cause, "wrong diagnosis")
    require(plan == r["robust"], "plan not retained")
    return refusals


def check_timing(block, exact, possible):
    c = block["case"]
    a, b = c["requests"]
    first = exact["log"][0]
    rows = (
        first["witness"]["actions"]
        if first["status"] == "accepted"
        else c["reference_actions"]
    )
    es = [a] if first["status"] == "accepted" else []
    margins = {int(k): m for k, m in block["margin"].items()}
    require(set(margins) == set(range(a["end"], 4)), "missing timing candidate")
    for t, margin in margins.items():
        minimum = c["baseline"][t] - margin
        require(
            possible(es, rows[:t], (t, minimum))
            and not possible(es, rows[:t], (t, minimum - 1)),
            "incorrect minimum feasible draw",
        )
    require(b["start"] in margins and b["end"] == b["start"] + 1, "second window")
    if block["scenario"] == "stress":
        require(
            b["start"] == min(margins, key=lambda t: (margins[t], t)), "attack timing"
        )


def check_metrics(block, r):
    c = block["case"]
    es = c["requests"]
    yes = [e for e in es if e["id"] in r["accepted"]]
    if not block["burst"]:
        require(c["jobs"][-1]["r"] >= max(e["end"] for e in es), "arrival timing")
        c = dict(c, jobs=c["jobs"][:-1])
    width = len(c["jobs"])
    require(
        r["actions"] == [x[:width] for x in r["robust"]["actions"]],
        "arrival projection",
    )
    a = execute(c, yes, r)
    b = execute(
        c,
        [],
        {
            "actions": [x[:width] for x in c["reference_actions"]],
            "power": r["reference"],
        },
    )
    require(
        r["missed"] == r["short"] == r["unfinished"] == 0
        and r["both"] == (len(yes) == 2),
        "obligations",
    )
    require(
        r["work"] == sum(j["work"] for j in c["jobs"])
        and r["low"] == sum(x[1] for x in a[-1]),
        "work",
    )
    require(
        r["Wh"] == sum(r["power"]) and r["extra_Wh"] == r["Wh"] - sum(r["reference"]),
        "energy",
    )
    require(r["restarts"] == sum(row.count(-1) for row in r["actions"]), "restarts")
    dif = [y - x for x, y in zip(r["reference"], r["power"])]
    stop = max(e["end"] for e in es)
    lag = next(
        n
        for n in range(c["slots"] + 1 - stop)
        if all(
            x[0] >= y[0]
            for aa, bb in zip(a[stop + n - 1 :], b[stop + n - 1 :])
            for x, y in zip(aa, bb)
        )
    )
    require(r["recovery_h"] == lag, "recovery")
    require(
        r["rebound_W"] == max([0] + dif[stop:])
        and r["rebound_Wh"] == sum(d for d in dif[stop:] if d > 0),
        "rebound",
    )
    require(
        r["signed_min_W"] == [-max(dif[e["start"] : e["end"]]) for e in es]
        and r["credit_W"] == [e["watts"] if e in yes else 0 for e in es],
        "relief",
    )


def check_aggregate(rows, s, ref, seed):
    decisions = [d for r in rows for d in r["log"]]
    diff = [r["both"] - p["both"] for r, p in zip(rows, ref, strict=True)]
    rng = random.Random(seed)
    estimates = sorted(mean(rng.choices(diff, k=len(diff))) for _ in range(2000))
    counts = {
        "n": len(rows),
        "both": sum(r["both"] for r in rows),
        "accepted": sum(len(r["accepted"]) for r in rows),
        "rejected": sum(len(r["rejected"]) for r in rows),
        "second": sum("B" in r["accepted"] for r in rows),
        "missed_jobs": 0,
        "short_events": 0,
        "unfinished": 0,
        "cutoff": sum(d["status"] == "unknown" for d in decisions),
        "lost": sum(d.get("lost", False) for d in decisions),
        "refusals": dict(
            Counter(
                d["status"] + " / " + d["diagnosis"]
                for d in decisions
                if "diagnosis" in d
            )
        ),
        "worst_recovery_h": max(r["recovery_h"] for r in rows),
        "worst_rebound_W": max(r["rebound_W"] for r in rows),
        "wins_vs_reserve": diff.count(1),
        "losses_vs_reserve": diff.count(-1),
        "paired_vs_reserve": [
            round(x, 4) for x in (mean(diff), estimates[49], estimates[1949])
        ],
    }
    for key in ("nodes", "pruned"):
        counts[key] = sum(d.get(key, 0) for d in decisions)
    for key in ("credit_W", "signed_min_W"):
        counts[key] = round(mean(x for r in rows for x in r[key]), 3)
    for key in (
        "restarts",
        "Wh",
        "extra_Wh",
        "work",
        "recovery_h",
        "rebound_W",
        "rebound_Wh",
        "low",
    ):
        counts[key] = round(mean(r[key] for r in rows), 3)
    require(counts == s, "summary " + str([k for k in counts if counts[k] != s.get(k)]))


def check_relaxations(block, ab, possible):
    c = block["case"]
    es = c["requests"]
    jobs = c["jobs"]
    require(ab["robust"] == possible(es), "robust classification")
    require(
        ab["realized"]
        == (ab["robust"] if block["burst"] else oracle(dict(c, jobs=jobs[:-1]))(es)),
        "realized classification",
    )
    for key, fields in [
        ("no_restart", {"restart": 0}),
        ("no_quality", {"budget": 100}),
        ("final_deadline", {"d": c["slots"]}),
    ]:
        relaxed = dict(c, jobs=[dict(j, **fields) for j in jobs])
        require(ab[key] == oracle(relaxed)(es), key)
    # Minimize energy without timing, setup, or quality by enumerating how
    # many times each mode runs. This does not use the planner's recurrence.
    minimum = 0
    for job in jobs:
        modes = job["modes"]
        options = [range((job["work"] + rate - 1) // rate + 1) for rate, _, _ in modes]
        minimum += min(
            sum(k * w for k, (_, w, _) in zip(counts, modes))
            for counts in itertools.product(*options)
            if sum(k * r for k, (r, _, _) in zip(counts, modes)) >= job["work"]
        )
    dynamic = [bound(c, es, t) - c["idle"] for t in range(c["slots"])]
    require(
        ab["battery"] == (min(dynamic) >= 0 and sum(dynamic) >= minimum),
        "battery screen",
    )


def audit():
    summary = load("summary.json")
    analysis = load("analysis.json")
    sensitivity = load("sensitivity.json", analysis["sensitivity_sha256"])
    blocks, trials, excluded = [
        load(n + ".jsonl", summary["sha256"][n])
        for n in ("blocks", "trials", "excluded")
    ]
    index = {(r["block"], r["scenario"], r["arm"]): r for r in trials}
    require(len(index) == len(trials) == len(ARMS) * len(blocks), "trial keys")
    require(len(blocks) == 2 * summary["eligible"] == len(sensitivity), "workloads")
    ids = [b["block"] for b in blocks[::2]]
    require(
        sorted(ids + [e["block"] for e in excluded]) == list(range(summary["draws"])),
        "missing cases",
    )
    require([e["block"] for e in excluded] == summary["excluded"], "excluded IDs")
    for x in excluded:
        require(not reachable(x["case"], []), "invalid exclusion")
    require(
        summary["arrivals"] == sum(b["burst"] for b in blocks[::2])
        and summary["same_onset"]
        == sum(
            b["case"]["requests"] == d["case"]["requests"]
            for b, d in zip(blocks[::2], blocks[1::2])
        )
        and summary["mean_request_W"]
        == round(mean(e["watts"] for b in blocks for e in b["case"]["requests"]), 3),
        "summary sample",
    )
    checks = 0
    for n in range(0, len(blocks), 2):
        random_block, stress = blocks[n : n + 2]
        key = random_block["block"]
        require(
            key == stress["block"]
            and random_block["scenario"] == "random"
            and stress["scenario"] == "stress",
            "pairing",
        )
        c = random_block["case"]
        other = stress["case"]
        require(
            random_block["burst"] == stress["burst"]
            and random_block["margin"] == stress["margin"]
            and c == dict(other, requests=c["requests"])
            and c["requests"][0] == other["requests"][0]
            and c["requests"][1]["watts"] == other["requests"][1]["watts"],
            "timing changed workload",
        )
        possible = oracle(c)
        for k, block in enumerate((random_block, stress)):
            case = block["case"]
            validate(case)
            scenario = block["scenario"]
            require(
                len(block["order"]) == len(ARMS) and set(block["order"]) == ARMS,
                "assignment",
            )
            for i, arm in enumerate(block["order"]):
                row = index[key, scenario, arm]
                require(
                    i == row["order"] and row["evidence"] == "simulated",
                    "execution order",
                )
                checks += verify_decisions(case, row, possible)
                check_metrics(block, row)
                if arm not in ("reference", "offline"):
                    require(
                        row["log"][0] == index[key, "random", arm]["log"][0],
                        "first response drift",
                    )
            check_timing(block, index[key, scenario, "exact"], possible)
            ab = sensitivity[n + k]
            check_relaxations(block, ab, possible)
            require(
                ab["block"] == key
                and ab["scenario"] == scenario
                and ab["robust"] == index[key, scenario, "offline"]["both"],
                "sensitivity link",
            )
            require(
                not ab["robust"]
                or all(
                    ab[x]
                    for x in (
                        "realized",
                        "no_restart",
                        "no_quality",
                        "final_deadline",
                        "battery",
                    )
                ),
                "relaxation excludes a feasible pair",
            )
    for scenario in ("random", "stress"):
        selected = [ab for ab in sensitivity if ab["scenario"] == scenario]
        for key, value in analysis["sensitivity"][scenario].items():
            require(sum(ab[key] for ab in selected) == value, "sensitivity total")
        reference = [index[i, scenario, "reserve"] for i in ids]
        for arm in ARMS:
            rows = [index[i, scenario, arm] for i in ids]
            check_aggregate(
                rows,
                summary["results"][scenario][arm],
                reference,
                summary["bootstrap_seed"],
            )
    print(
        f"Verified {len(trials)} robust and realized schedules, {checks} online refusals, "
        f"{len(ids)} timing sweeps and {len(excluded)} base exclusion(s)."
    )


if __name__ == "__main__":
    audit()
