"""Offline paired interval integration and fixed-horizon work reconciliation."""

import argparse
import csv
import json
from collections import defaultdict
from fractions import Fraction

from checker import checked_run, require, validate


def whole(value):
    if type(value) is int:
        return value
    require(
        isinstance(value, str)
        and value.isascii()
        and value.removeprefix("-").isdigit(),
        "integer field required",
    )
    return int(value)


def score(rows, case, accepted, seconds, *, expected_response=None):
    """Interval means must partition every slot. Accumulate exact watt-seconds."""
    validate(case)
    require(type(seconds) is int and seconds > 0, "bad slot duration")
    groups = defaultdict(dict)
    end = seconds * case["slots"]
    identities = set()
    for row in rows:
        identities.add((row["source"], row["boundary"], row["meter"], row["pair"]))
        run = row["run"]
        t, dt = map(whole, (row["start_s"], row["duration_s"]))
        raw = str(row["mean_W"])
        require(
            len(raw) <= 40
            and raw.replace(".", "", 1).isascii()
            and raw.replace(".", "", 1).isdigit(),
            "bad watts",
        )
        watts = Fraction(raw)
        require(
            dt > 0
            and 0 <= t < t + dt <= end
            and t not in groups[run]
            and t // seconds == (t + dt - 1) // seconds,
            "duplicate, out of range or straddled slot",
        )
        groups[run][t] = (dt, watts)
    require(
        len(identities) == 1 and set(groups) == {"control", "response"}, "unpaired data"
    )
    source, boundary, meter, pair = identities.pop()
    require(
        source in ("simulated", "replay", "measured")
        and boundary in ("GPU", "server", "facility")
        and (meter or "").strip()
        and (pair or "").strip(),
        "missing provenance",
    )

    def integrate(stream):
        sums = [Fraction(0)] * case["slots"]
        cursor = 0
        for t, (dt, w) in sorted(stream.items()):
            require(t == cursor, "gap or overlap")
            sums[t // seconds] += w * dt / seconds
            cursor = t + dt
        require(cursor == end, "incomplete horizon")
        return sums

    ref, act = map(integrate, [groups["control"], groups["response"]])
    delta = [x - y for x, y in zip(ref, act)]
    events = case["requests"]
    require(
        len(set(accepted)) == len(accepted)
        and not set(accepted) - {e["id"] for e in events},
        "bad events",
    )
    stop = max((e["end"] for e in events), default=case["slots"])
    minima = {e["id"]: min(delta[e["start"] : e["end"]]) for e in events}
    rebound = [max(0, -w) for w in delta[stop:]]
    violations = {
        "control": [t for t, x in enumerate(ref) if x > case["limit"]],
        "response": [t for t, x in enumerate(act) if x > case["limit"]],
    }
    cap_misses = [
        e["id"]
        for e in events
        if e["id"] in accepted
        and any(
            act[t] > case["baseline"][t] - e["watts"]
            for t in range(e["start"], e["end"])
        )
    ]
    drift = {"control": [i for i, x in enumerate(ref) if x != case["baseline"][i]]}
    if expected_response is not None:
        drift["response"] = [i for i, x in enumerate(act) if x != expected_response[i]]
    return {
        "model_difference_slots": drift,
        "over_limit_slots": violations,
        "cap_misses": cap_misses,
        "source": source,
        "boundary": boundary,
        "meter": meter,
        "pair": pair,
        "accepted": accepted,
        "rejected": [e["id"] for e in events if e["id"] not in accepted],
        "minimum_slot_relief_W": {k: float(v) for k, v in minima.items()},
        "credit_W": {
            e["id"]: float(min(e["watts"], minima[e["id"]]))
            if e["id"] in accepted
            else 0
            for e in events
        },
        "delta_W": list(map(float, delta)),
        "control_Wh": float(sum(ref) * seconds / 3600),
        "response_Wh": float(sum(act) * seconds / 3600),
        "rebound_W": float(max(rebound, default=0)) if events else None,
        "rebound_Wh": float(sum(rebound) * seconds / 3600) if events else None,
        "short": [
            e["id"]
            for e in events
            if e["id"] in accepted and minima[e["id"]] < e["watts"]
        ],
        "work_checked": False,
    }


def reconcile(rows, ledger, case, certificate, seconds):
    """Bind the metering pair to verified plans and observed work increments."""
    case, certificate = checked_run(case, certificate)
    accepted = [r["id"] for r in certificate["log"] if r["status"] == "accepted"]
    result = score(
        rows, case, accepted, seconds, expected_response=certificate["power"]
    )
    commands = {
        "control": case["reference_actions"],
        "response": certificate["actions"],
    }
    observations = {}
    for row in ledger:
        for field in ("source", "pair", "meter", "boundary"):
            require(row[field] == result[field], "ledger identity")
        t = whole(row["start_s"])
        require(
            t % seconds == 0 and whole(row["duration_s"]) == seconds, "ledger alignment"
        )
        key = (row["run"], t // seconds, row["job"])
        require(key not in observations, "duplicate work row")
        observations[key] = tuple(
            whole(row[k]) for k in ("command", "units", "degraded")
        )

    progress = {}
    for run, plan in commands.items():
        done = [0] * len(case["jobs"])
        low = [0] * len(done)
        bad, deadlines, quality, inconsistent = set(), set(), set(), set()
        history = []
        restarts = 0
        for t, slot in enumerate(plan):
            for i, (job, expected) in enumerate(zip(case["jobs"], slot, strict=True)):
                name = job["name"]
                key = (run, t, name)
                require(key in observations, "missing work row")
                command, units, degraded = observations.pop(key)
                require(-1 <= command <= len(job["modes"]), "unrecognized command")
                rate = job["modes"][command - 1][0] if command > 0 else 0
                require(
                    0 <= degraded <= units <= rate and done[i] + units <= job["work"],
                    "invalid work increments",
                )
                if command != expected or (units and not job["r"] <= t < job["d"]):
                    bad.add(name)
                low_mode = command > 0 and job["modes"][command - 1][2]
                # Count all units bought at degraded quality, even if a ledger
                # understates the charge. Also count observed quality failures.
                minimum = units if low_mode else 0
                if degraded < minimum or (
                    result["source"] == "simulated"
                    and (
                        degraded != minimum or units != min(rate, job["work"] - done[i])
                    )
                ):
                    inconsistent.add(name)
                restarts += int(command == -1)
                done[i] += units
                low[i] += max(degraded, minimum)
                if low[i] > job["budget"]:
                    quality.add(name)
                if t + 1 == job["d"] and done[i] < job["work"]:
                    deadlines.add(name)
            history.append(done.copy())
        progress[run] = history
        result[run + "_work"] = {
            "useful_units": sum(done),
            "degraded_units": sum(low),
            "restarts": restarts,
            "unfinished": sum(j["work"] for j in case["jobs"]) - sum(done),
            "deadline_misses": sorted(deadlines),
            "quality_misses": sorted(quality),
            "command_mismatches": sorted(bad),
            "inconsistent_work": sorted(inconsistent),
            "missed_jobs": len(deadlines | quality | bad | inconsistent),
        }
    require(not observations, "unknown or out-of-horizon work rows")
    # No event means no recovery clock. A job still behind at the fixed
    # stop has no observed recovery either, and fails the work check above.
    recovery = None
    if case["requests"]:
        stop = max(e["end"] for e in case["requests"])
        last_debt = next(
            (
                t
                for t in reversed(range(stop - 1, case["slots"]))
                if any(
                    x < y
                    for x, y in zip(progress["response"][t], progress["control"][t])
                )
            ),
            stop - 2,
        )
        if last_debt < case["slots"] - 1:
            recovery = (last_debt + 2 - stop) * seconds
    result.update(
        work_checked=True,
        recovery_s=recovery,
        obligations_met=not (
            result["short"]
            or result["cap_misses"]
            or any(result["over_limit_slots"].values())
            or (
                result["source"] == "simulated"
                and any(result["model_difference_slots"].values())
            )
        )
        and all(result[run + "_work"]["missed_jobs"] == 0 for run in commands),
    )
    result["all_requests_served"] = (
        result["obligations_met"] and not result["rejected"]
        if case["requests"]
        else None
    )
    return result


def csv_rows(path):
    with open(path, newline="") as f:
        stream = csv.DictReader(f)
        require(
            stream.fieldnames and len(stream.fieldnames) == len(set(stream.fieldnames)),
            "bad header",
        )
        return list(stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case")
    parser.add_argument("readings")
    parser.add_argument("seconds", type=int)
    parser.add_argument("accepted", nargs="*", help="power-only scoring, accepted IDs")
    parser.add_argument("--ledger")
    parser.add_argument("--certificate")
    args = parser.parse_args()
    try:
        with open(args.case) as f:
            case = json.load(f)
        readings = csv_rows(args.readings)
        if args.certificate or args.ledger:
            require(
                args.ledger and args.certificate and not args.accepted,
                "supply both a ledger and a certificate, without IDs",
            )
            with open(args.certificate) as f:
                report = reconcile(
                    readings, csv_rows(args.ledger), case, json.load(f), args.seconds
                )
        else:
            report = score(readings, case, args.accepted, args.seconds)
        print(json.dumps(report, indent=2, allow_nan=False))
        if (
            report["short"]
            or report["cap_misses"]
            or any(report["over_limit_slots"].values())
            or report.get("obligations_met") is False
        ):
            raise SystemExit(1)
    except (OSError, KeyError, TypeError, IndexError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
