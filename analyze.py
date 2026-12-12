"""Exact small-instance sensitivity and recovery counterexamples."""

import hashlib
import json
from itertools import product
from pathlib import Path

from checker import execute, verify, verify_obstruction
from reserve import caps, decide, edf, intervals, menu, recovery_profile, search


def read(name):
    return list(
        map(json.loads, Path("results/" + name + ".jsonl").read_text().splitlines())
    )


def save(name, d):
    Path("results/" + name + ".json").write_text(json.dumps(d, indent=2) + "\n")


def conflict():
    c = json.loads(Path("data/conflict.json").read_text())
    plans = []
    tests = {}
    for events in ([], c["requests"][:1], c["requests"][1:], c["requests"]):
        key = "".join(e["id"] for e in events) or "reference"
        model = dict(c, requests=events)
        result = decide(model)
        verify(model, result)
        tests[key] = result
        plan = search(c, caps(c, events))[1]
        if plan:
            plans.append(plan)
    minimal = menu(plans)
    for witness in minimal:
        execute(c, [], witness)
    save("conflict", tests["AB"])
    for k in ("A", "B"):
        save(
            "single_" + k, dict(c, requests=[e for e in c["requests"] if e["id"] == k])
        )
        save("schedule_" + k, tests[k])
    obstruction = dict(
        mode="obstruction", evidence="discrete model", **edf([(0, 3, 2)], [0, 0, 1])
    )
    verify_obstruction(c, obstruction)
    save("obstruction", obstruction)
    save(
        "example",
        {
            "evidence": "simulated, one hour per slot",
            "runs": tests,
            "facets": intervals([(0, 3, 2)], 3),
            "obstruction": obstruction,
            "minimal": minimal,
        },
    )


def battery():
    # In order: urgent, loose, later. After two slots each history has one unit of debt.
    jobs = [(1, 3, 1), (0, 4, 1), (2, 5, 1)]
    result = {}
    for label, prefix in [("cut0", [0, 1]), ("cut1", [1, 0])]:
        old = edf(jobs, prefix + [1, 1, 1])
        residual = [
            (max(0, r - 2), d - 2, n - sum(row[j] for row in old[:2]))
            for j, (r, d, n) in enumerate(jobs)
        ]
        word = {
            "".join(map(str, x)): isinstance(edf(residual, x), list)
            for x in product(range(2), repeat=3)
        }
        result[label] = {
            "first_schedule": old,
            "remaining": residual,
            "minimum_prefix_service": recovery_profile(residual, [1, 1, 1]),
            "next_cut_wait_slots": next(
                (t for t in range(3) if word["1" * t + "0" + "1" * (2 - t)]), None
            ),
            "continuations": word,
            "repeat": edf(residual, [0, 1, 1]),
        }
    return result


def quotients():
    """Enumerate every 4-slot binary suffix for each due-count vector."""
    maximum = (1, 1, 1, 1)
    result = []
    for future in ([], [(1, 3, 1)]):
        by_profile = {}
        by_word = {}
        feasible = 0
        for counts in product(range(5), repeat=4):
            jobs = [(0, t + 1, n) for t, n in enumerate(counts)] + future
            signature = recovery_profile(jobs, maximum)
            if signature is None:
                continue
            feasible += 1
            words = tuple(
                isinstance(edf(jobs, x), list) for x in product([0, 1], repeat=4)
            )
            if (
                by_profile.setdefault(signature, words) != words
                or by_word.setdefault(words, signature) != signature
            ):
                raise ValueError("profile is not the predictive quotient")
        result.append(
            {
                "future": future,
                "feasible_backlogs": feasible,
                "distinct_predictions": len(by_word),
                "bits": (len(by_word) - 1).bit_length(),
            }
        )
    return result


def energy_only(c, lim):
    # Optimistic battery with one energy balance, no backlog timing.
    needed = 0
    for j in c["jobs"]:
        energy = [0]
        for n in range(1, j["work"] + 1):
            energy.append(min(w + energy[max(0, n - k)] for k, w, _ in j["modes"]))
        needed += energy[-1]
    return min(lim) >= c["idle"] and sum(w - c["idle"] for w in lim) >= needed


def ablate(b):
    c = b["case"]
    lim = caps(c, c["requests"])

    def feasible(jobs):
        return search(dict(c, jobs=jobs), lim)[1] is not None

    jobs = c["jobs"]
    exact = feasible(jobs)

    def relax(**kwargs):
        return exact or feasible([dict(j, **kwargs) for j in jobs])

    realized = exact or (not b["burst"] and feasible(jobs[:-1]))
    return {
        "block": b["block"],
        "scenario": b["scenario"],
        "robust": exact,
        "realized": realized,
        "no_restart": relax(restart=0),
        "no_quality": relax(budget=100),
        "final_deadline": relax(d=c["slots"]),
        "battery": energy_only(c, lim),
    }


def main():
    conflict()
    out = {
        "evidence": "simulation and finite enumeration",
        "battery": battery(),
        "quotients": quotients(),
        "sensitivity": {},
    }
    blocks = read("blocks")
    rows = [ablate(b) for b in blocks]
    for scenario in ("random", "stress"):
        sub = [r for r in rows if r["scenario"] == scenario]
        out["sensitivity"][scenario] = {
            k: sum(r[k] for r in sub)
            for k in (
                "robust",
                "realized",
                "no_restart",
                "no_quality",
                "final_deadline",
                "battery",
            )
        }
    save("sensitivity", rows)
    out["sensitivity_sha256"] = hashlib.sha256(
        Path("results/sensitivity.json").read_bytes()
    ).hexdigest()
    save("analysis", out)


if __name__ == "__main__":
    main()
