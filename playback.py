"""Run a checked schedule on interchangeable simulated workers. No device I/O."""

import argparse
import json

from checker import bound, checked_run, execute, require


def playback(case, certificate, seconds=3600):
    """Assign stable worker numbers while a job stays active. Times are logical."""
    require(type(seconds) is int and seconds > 0, "invalid slot duration")
    case, certificate = checked_run(case, certificate)
    events = [
        e
        for e, verdict in zip(case["requests"], certificate["log"], strict=True)
        if verdict["status"] == "accepted"
    ]
    history = execute(case, events, certificate)
    previous = {}
    timeline = []
    for t, commands in enumerate(certificate["actions"]):
        active = [j for j, a in enumerate(commands) if a]
        owners = {j: previous[j] for j in active if j in previous}
        free = (i for i in range(case["workers"]) if i not in owners.values())
        operations = []
        for j in active:
            if j not in owners:
                owners[j] = next(free)
            job = case["jobs"][j]
            action = commands[j]
            before = history[t - 1][j] if t else (0, 0, False)
            now = history[t][j]
            operations.append(
                {
                    "worker": owners[j],
                    "job": job["name"],
                    "command": action,
                    "kind": "restart" if action == -1 else "run",
                    "dynamic_W": job["restart"]
                    if action == -1
                    else job["modes"][action - 1][1],
                    "units": now[0] - before[0],
                    "degraded": now[1] - before[1],
                    "remaining": job["work"] - now[0],
                }
            )
        watts = case["idle"] + sum(x["dynamic_W"] for x in operations)
        require(watts == certificate["power"][t], "worker power mismatch")
        timeline.append(
            {
                "slot": t,
                "start_s": t * seconds,
                "end_s": (t + 1) * seconds,
                "ceiling_W": bound(case, events, t),
                "power_W": watts,
                "relief_W": case["baseline"][t] - watts,
                "operations": sorted(operations, key=lambda x: x["worker"]),
            }
        )
        previous = owners
    return {
        "evidence": "simulated",
        "seconds_per_slot": seconds,
        "admissions": {r["id"]: r["status"] for r in certificate["log"]},
        "idle_W": case["idle"],
        "timeline": timeline,
        "useful_units": sum(s[0] for s in history[-1]),
        "degraded_units": sum(s[1] for s in history[-1]),
        "energy_Wh": sum(s["power_W"] for s in timeline) * seconds / 3600,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("problem")
    parser.add_argument("certificate")
    parser.add_argument("--seconds", type=int, default=3600)
    args = parser.parse_args()
    try:
        with open(args.problem) as problem, open(args.certificate) as result:
            print(
                json.dumps(
                    playback(json.load(problem), json.load(result), args.seconds),
                    indent=2,
                )
            )
    except (OSError, KeyError, IndexError, ValueError, TypeError) as exc:
        parser.error(str(exc))
