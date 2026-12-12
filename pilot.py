"""Randomized paired replay. An event is first disclosed at its start slot."""

import argparse
import hashlib
import json
import random
import statistics as stats
from collections import Counter
from pathlib import Path

from checker import execute, validate
from reserve import caps, initial, interpret, moves, pack, propose, search

ARMS = [
    "reference",
    "static",
    "queue",
    "elastic",
    "equal",
    "pfi",
    "original",
    "reserve",
    "exact",
    "offline",
]
SEED = 431902
COUNT = 160
BUDGET = 13
H = 8


def job(name, work, deadline, modes, restart=0, budget=0, release=0):
    return {
        "name": name,
        "r": release,
        "d": deadline,
        "work": work,
        "modes": modes,
        "restart": restart,
        "budget": budget,
    }


def workload(level, rng):
    return {
        "slots": H,
        "idle": 60,
        "limit": 360,
        "workers": 2,
        "requests": [],
        "jobs": [
            job(
                "dense",
                rng.randint(5, 7) + level,
                rng.randint(5, 7),
                [[1, 65, 0], [2, 145, 0]],
                85,
            ),
            job("adapter", rng.randint(6, 8) + level, 8, [[1, 82, 0], [2, 115, 0]], 70),
            job(
                "serve",
                rng.randint(3, 5),
                rng.choice([4, 5]),
                [[1, 42, 1], [1, 85, 0], [2, 135, 0]],
                budget=rng.choice([0, 1, 2]),
                release=1,
            ),
            job(
                "burst",
                rng.randint(2, 4),
                rng.choice([7, 8]),
                [[1, 58, 1], [2, 122, 0]],
                budget=1,
                release=4,
            ),
        ],
    }


def event(label, t, n, watts):
    return {"id": label, "start": t, "end": t + n, "watts": watts}


def proportional(c, t, s, limit, choices, kind):
    """Discrete projection of job-power elasticity weights onto legal actions."""
    _, ref, peak, _ = moves(c, t, s, c["limit"])[0]
    if peak <= limit:
        return choices[0]
    weights, powers = [], []
    for j, a in zip(c["jobs"], ref):
        if a <= 0:
            weights.append(0)
            powers.append(j["restart"] if a else 0)
            continue
        top, w, _ = max(j["modes"])
        ratios = [(1 - p / w) / (1 - r / top) for r, p, _ in j["modes"] if r < top]
        weights.append(
            w if kind == "equal" else w / top * stats.mean(ratios) if ratios else 0
        )
        powers.append(j["modes"][a - 1][1])
    if not sum(weights):
        return choices[0]
    targets = [
        p - (peak - limit) * weight / sum(weights) for p, weight in zip(powers, weights)
    ]

    def distance(row):
        points = [
            j["restart"] if a == -1 else j["modes"][a - 1][1] if a else 0
            for j, a in zip(c["jobs"], row[1])
        ]
        return sum((x - y) ** 2 for x, y in zip(points, targets))

    return min(choices, key=distance)


def greedy(c, limits, start, s, kind):
    plan = []
    for t in range(start, c["slots"]):
        choices = moves(c, t, s, limits[t], kind)
        if not choices:
            return "cap", None
        _, a, w, s = (
            proportional(c, t, s, limits[t], choices, kind)
            if kind in ("pfi", "equal")
            else choices[0]
        )
        plan.append((a, w, s))
        if any(j["d"] == t + 1 and cell[0] for j, cell in zip(c["jobs"], s)):
            return "deadline", None
    return "accepted", tuple(plan)


def prefix_state(c, prefix):
    return prefix[-1][2] if prefix else initial(c)


def online(c, base, arm, events):
    """Only the new request is passed to the active policy. Audits never steer it."""
    plan, accepted, log = base, [], []
    for e in events:
        t = e["start"]
        trial = accepted + [e]
        counters = {}
        if arm in ("original", "reserve", "exact"):
            status, candidate = propose(
                c,
                trial,
                plan,
                t,
                None if arm == "exact" else BUDGET,
                prune=arm != "original",
                stats=counters,
            )
        else:
            status, tail = greedy(c, caps(c, trial), t, prefix_state(c, plan[:t]), arm)
            candidate = None if tail is None else plan[:t] + tail
        entry = {"id": e["id"], "status": status, **counters}
        if candidate is not None:
            plan = candidate
            accepted = trial
            execute(c, accepted, pack(plan))
            entry["witness"] = pack(plan)
        else:
            # Counterfactual for evaluation only. No audit result reaches propose().
            lost = propose(c, trial, plan, t)[0] == "accepted"
            if lost:
                cause = "feasible"
            elif search(c, caps(c, [e]))[0] == "proved":
                cause = "standalone"
            elif search(c, caps(c, trial))[0] == "proved":
                cause = "earlier cap"
            else:
                cause = "executed prefix"
            entry.update(lost=lost, diagnosis=cause)
        log.append(entry)
    return plan, accepted, log


def offline(c, base, es):
    # Maximum count with perfect request foresight, ties favor A.
    for subset in (es, es[:1], es[1:], []):
        p = search(c, caps(c, subset))[1] if subset else base
        if p:
            return (
                p,
                subset,
                [
                    {"id": e["id"], "status": "accepted" if e in subset else "omitted"}
                    for e in es
                ],
            )


def worst(c, base, first, times):
    plan, yes, _ = online(c, base, "exact", [first])
    margin = {}
    for t in times:
        # Absolute minimum feasible draw via binary search, given executed history.
        lo, hi = c["idle"], c["limit"]
        while lo < hi:
            mid = (lo + hi) // 2
            lim = caps(c, yes)
            lim[t] = mid
            if search(c, lim, t, plan[t - 1][2])[1] is None:
                lo = mid + 1
            else:
                hi = mid
        margin[t] = c["baseline"][t] - lo
    return min(times, key=margin.get), margin


def realized(c, plan, burst):
    if burst:
        return c, pack(plan)
    # The optional arrival is revealed at 4. Remove its commands only.
    rows = [a[:-1] for a, _, _ in plan]
    watts = [
        w - (c["jobs"][-1]["modes"][a[-1] - 1][1] if a[-1] else 0) for a, w, _ in plan
    ]
    return dict(c, jobs=c["jobs"][:-1]), {"actions": rows, "power": watts}


def score(c, base, plan, burst, es, yes):
    rc, ref = realized(c, base, burst)
    _, act = realized(c, plan, burst)
    b = execute(rc, [], ref)
    a = execute(rc, yes, act)
    delta = [u - v for u, v in zip(ref["power"], act["power"])]
    stop = max(e["end"] for e in es)
    delivery, credit, short = [], [], 0
    for e in es:
        d = delta[e["start"] : e["end"]]
        delivery.append(min(d))
        credit.append(min(min(d), e["watts"]) if e in yes else 0)
        short += int(e in yes and min(d) < e["watts"])
    # Recovery means sustained componentwise catch-up in useful work.
    last_debt = max(
        [stop - 2]
        + [
            t
            for t in range(stop - 1, c["slots"])
            if any(x[0] < y[0] for x, y in zip(a[t], b[t]))
        ]
    )
    lag = last_debt + 2 - stop
    missed = sum(
        x[0] != j["work"] or x[1] > j["budget"] for x, j in zip(a[-1], rc["jobs"])
    )
    return {
        "power": act["power"],
        "actions": act["actions"],
        "reference": ref["power"],
        "signed_min_W": delivery,
        "credit_W": credit,
        "missed": missed,
        "unfinished": sum(j["work"] - x[0] for j, x in zip(rc["jobs"], a[-1])),
        "rejected": [e["id"] for e in es if e not in yes],
        "short": short,
        "Wh": sum(act["power"]),
        "extra_Wh": -sum(delta),
        "rebound_W": max([0] + [-x for x in delta[stop:]]),
        "rebound_Wh": sum(max(0, -x) for x in delta[stop:]),
        "recovery_h": lag,
        "work": sum(x[0] for x in a[-1]),
        "low": sum(x[1] for x in a[-1]),
        "restarts": sum(row.count(-1) for row in act["actions"]),
        "both": int(len(yes) == 2 and not short and not missed),
    }


def generate(excluded, seed=SEED, count=COUNT):
    order_rng = random.Random(seed + 1)
    for i in range(count):
        # A separate stream per case avoids shifting the other cases when one
        # baseline fails. Workload, event sizes and burst draw precede screening.
        rng = random.Random(f"power-reserve/{seed}/{i}")
        c = workload(rng.randrange(2), rng)
        first = event("A", 0, rng.choice([1, 2]), rng.randint(45, 180))
        times = list(range(first["end"], 4))
        random_t = rng.choice(times)
        size_b = rng.randint(45, 180)
        burst = bool(rng.getrandbits(1))
        base = search(c, [c["limit"]] * H)[1]
        if not base:
            excluded.append(
                {"block": i, "case": c, "reason": "infeasible before requests"}
            )
            continue
        c.update(baseline=pack(base)["power"], reference_actions=pack(base)["actions"])
        validate(c)
        stressed, margin = worst(c, base, first, times)
        for scenario, t in [("random", random_t), ("stress", stressed)]:
            order = ARMS.copy()
            order_rng.shuffle(order)
            es = [first, event("B", t, 1, size_b)]
            yield {
                "block": i,
                "scenario": scenario,
                "order": order,
                "burst": burst,
                "margin": margin,
                "case": dict(c, requests=es),
            }


def run(block):
    c = block["case"]
    es = c["requests"]
    c = dict(c, requests=[])  # Do not leak future events to the policies.
    base = interpret(c, c["reference_actions"])
    if pack(base)["power"] != c["baseline"]:
        raise ValueError("reference drift")
    for k, arm in enumerate(block["order"]):
        if arm == "reference":
            p, yes, log = base, [], []
        elif arm == "offline":
            p, yes, log = offline(c, base, es)
        else:
            p, yes, log = online(c, base, arm, es)
        execute(c, yes, pack(p))
        metrics = score(c, base, p, block["burst"], es, yes)
        if arm == "reference":
            metrics["rejected"] = []  # control has no admission decisions
        yield dict(
            block=block["block"],
            evidence="simulated",
            robust=pack(p),
            scenario=block["scenario"],
            arm=arm,
            order=k,
            log=log,
            accepted=[e["id"] for e in yes],
            **metrics,
        )


def ci(diff):
    rng = random.Random(SEED + 2)
    means = sorted(sum(rng.choices(diff, k=len(diff))) / len(diff) for _ in range(2000))
    return [round(x, 4) for x in (stats.mean(diff), means[49], means[1949])]


def summary(trials):
    out = {}
    for scenario in ("random", "stress"):
        by = {
            a: [r for r in trials if r["scenario"] == scenario and r["arm"] == a]
            for a in ARMS
        }
        out[scenario] = {}
        for arm, rows in by.items():
            decisions = [d for r in rows for d in r["log"]]
            result = {
                k: round(stats.mean(r[k] for r in rows), 3)
                for k in (
                    "Wh",
                    "extra_Wh",
                    "rebound_W",
                    "rebound_Wh",
                    "work",
                    "low",
                    "recovery_h",
                    "restarts",
                )
            }
            for k in ("credit_W", "signed_min_W"):
                result[k] = round(stats.mean(x for r in rows for x in r[k]), 3)
            result.update(
                n=len(rows),
                both=sum(r["both"] for r in rows),
                accepted=sum(len(r["accepted"]) for r in rows),
                second=sum("B" in r["accepted"] for r in rows),
                missed_jobs=sum(r["missed"] for r in rows),
                short_events=sum(r["short"] for r in rows),
                unfinished=sum(r["unfinished"] for r in rows),
                rejected=sum(len(r["rejected"]) for r in rows),
                worst_recovery_h=max(r["recovery_h"] for r in rows),
                worst_rebound_W=max(r["rebound_W"] for r in rows),
                refusals=dict(
                    sorted(
                        Counter(
                            f"{d['status']} / {d['diagnosis']}"
                            for d in decisions
                            if "diagnosis" in d
                        ).items()
                    )
                ),
                nodes=sum(d.get("nodes", 0) for d in decisions),
                pruned=sum(d.get("pruned", 0) for d in decisions),
                lost=sum(d.get("lost", False) for d in decisions),
                cutoff=sum(d["status"] == "unknown" for d in decisions),
                paired_vs_reserve=ci(
                    [r["both"] - p["both"] for r, p in zip(rows, by["reserve"])]
                ),
            )
            diff = [
                r["both"] - p["both"] for r, p in zip(rows, by["reserve"], strict=True)
            ]
            result.update(
                wins_vs_reserve=diff.count(1), losses_vs_reserve=diff.count(-1)
            )
            out[scenario][arm] = result
    return out


def dump(folder, name, rows):
    path = folder / (name + ".jsonl")
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def simulate(folder, seed=SEED, count=COUNT):
    folder.mkdir(parents=True, exist_ok=True)
    excluded = []
    blocks = list(generate(excluded, seed, count))
    if not blocks:
        raise ValueError("no eligible workloads")
    digests = {
        name: dump(folder, name, rows)
        for name, rows in [("excluded", excluded), ("blocks", blocks)]
    }
    trials = [row for block in blocks for row in run(block)]
    digests["trials"] = dump(folder, "trials", trials)
    random_blocks = blocks[::2]
    result = {
        "evidence": "synthetic paired simulation, one hour per slot",
        "seed": seed,
        "bootstrap_seed": SEED + 2,
        "budget": BUDGET,
        "draws": count,
        "eligible": len(random_blocks),
        "excluded": [r["block"] for r in excluded],
        "arrivals": sum(r["burst"] for r in random_blocks),
        "same_onset": sum(
            b["case"]["requests"] == a["case"]["requests"]
            for a, b in zip(random_blocks, blocks[1::2], strict=True)
        ),
        "mean_request_W": round(
            stats.mean(
                e["watts"] for b in random_blocks for e in b["case"]["requests"]
            ),
            3,
        ),
        "sha256": digests,
        "results": summary(trials),
    }
    (folder / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(
        f"Simulated {len(trials)} schedules. {len(excluded)} excluded before admission."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--count", type=int, default=COUNT)
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    if (args.seed, args.count) != (SEED, COUNT) and args.out.resolve() == Path(
        "results"
    ).resolve():
        parser.error("use a separate --out directory for fresh draws")
    simulate(args.out, args.seed, args.count)
