"""Build virtual meter pairs and both exact offers. Does not require the pilot."""

import csv
import json
from pathlib import Path

from analyze import conflict, save
from checker import execute, verify, verify_frontier
from frontier import frontier
from meter import reconcile
from reserve import decide


def read(path):
    return json.loads(Path(path).read_text())


def write_csv(path, rows):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def simulated_pair(label, c, cert):
    """Generate simulated interval readings plus a per-job work ledger."""
    rows, ledger = [], []
    identity = {
        "source": "simulated",
        "boundary": "GPU",
        "meter": "virtual",
        "pair": label,
    }
    reference = {"actions": c["reference_actions"], "power": c["baseline"]}
    for run, plan in [("control", reference), ("response", cert)]:
        history = execute(c, [], plan)
        for slot, w in enumerate(plan["power"]):
            for i in range(4):
                rows.append(
                    dict(
                        **identity,
                        run=run,
                        start_s=3600 * slot + 900 * i,
                        duration_s=900,
                        mean_W=w,
                    )
                )
            for k, job in enumerate(c["jobs"]):
                prev = history[slot - 1][k] if slot else (0, 0, False)
                cell = history[slot][k]
                ledger.append(
                    dict(
                        **identity,
                        run=run,
                        start_s=3600 * slot,
                        duration_s=3600,
                        job=job["name"],
                        command=plan["actions"][slot][k],
                        units=cell[0] - prev[0],
                        degraded=cell[1] - prev[1],
                    )
                )
    write_csv(f"results/meter_{label}.csv", rows)
    write_csv(f"results/work_{label}.csv", ledger)
    return reconcile(rows, ledger, c, cert, 3600)


def main():
    Path("results").mkdir(exist_ok=True)
    conflict()
    c = read("data/conflict.json")
    rolling = decide(c, rolling=True)
    verify(c, rolling, "rolling", ["accepted", "proved"])
    save("rolling", rolling)
    scores = {}
    for label in ("A", "B"):
        single = read(f"results/single_{label}.json")
        cert = read(f"results/schedule_{label}.json")
        scores[label] = simulated_pair(label, single, cert)
        print(
            label,
            "only",
            cert["power"],
            "W | recovery",
            scores[label]["recovery_s"] / 3600,
            "h",
        )
    scores["AB"] = simulated_pair("AB", c, rolling)
    print("AB", rolling["log"][-1])
    print("Obstruction", read("results/obstruction.json"))
    case = read("data/cutoff.json")
    for name, budget, outcome in [
        ("bounded", 13, "unknown"),
        ("exact", None, "accepted"),
    ]:
        cert = decide(case, budget, rolling=True)
        verify(case, cert, "rolling", ["accepted", outcome])
        save("cutoff_" + name, cert)
    print("Case 97, B at slot 3 | 13 states: unknown | exact: accepted")
    print("All readings simulated. Physical validation pending.")
    save("meter_scores", scores)
    for name, case in [("small", c), ("mixed", read("data/mixed.json"))]:
        offer = frontier(case)
        verify_frontier(case, offer)
        print(name, [row["maximum"] for row in offer["corners"]])
        save(name + "_frontier", offer)


if __name__ == "__main__":
    main()
