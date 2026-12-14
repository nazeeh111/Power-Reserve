"""Independent interpreter and forward reachability checker. Uses only the problem and certificate."""

import argparse
import itertools
import json


def require(ok, message):
    if not ok:
        raise ValueError(message)


def integer(x, low=0):
    require(type(x) is int and x >= low, "invalid integer")


def validate(c):
    require(isinstance(c["requests"], (list, tuple)), "request list required")
    for key in ("slots", "workers", "limit"):
        integer(c[key], 1)
    integer(c["idle"])
    require(
        c["idle"] <= c["limit"] and len(c["baseline"]) == c["slots"], "bad baseline"
    )
    for w in c["baseline"]:
        integer(w, c["idle"])
        require(w <= c["limit"], "baseline over limit")
    require(
        c["jobs"] and len({j["name"] for j in c["jobs"]}) == len(c["jobs"]), "job ids"
    )
    for j in c["jobs"]:
        require(isinstance(j["name"], str) and j["name"].strip(), "job name")
        for k in ("r", "d", "restart", "budget"):
            integer(j[k])
        integer(j["work"], 1)
        require(j["r"] < j["d"] <= c["slots"] and j["modes"], "bad job")
        for n, w, low in j["modes"]:
            integer(n, 1)
            integer(w, 1)
            integer(low)
            require(low <= 1, "bad quality")
    execute(c, [], {"actions": c["reference_actions"], "power": c["baseline"]})
    seen = set()
    for e in c["requests"]:
        integer(e["start"])
        integer(e["end"])
        integer(e["watts"], 1)
        require(
            isinstance(e["id"], str) and e["id"].strip() and e["id"] not in seen,
            "event id",
        )
        require(e["start"] < e["end"] <= c["slots"], "event window")
        seen.add(e["id"])


def bound(c, es, t):
    return min(
        [c["limit"]]
        + [c["baseline"][t] - e["watts"] for e in es if e["start"] <= t < e["end"]]
    )


def step(c, t, state, commands, ceiling):
    """Counters accumulate completed work, degraded units, and previous command."""
    require(len(commands) == len(state), "width")
    require(sum(a != 0 for a in commands) <= c["workers"], "workers")
    watts, new = c["idle"], []
    for j, (n, b, prev), a in zip(c["jobs"], state, commands):
        integer(a, -1)
        if a:
            require(j["r"] <= t < j["d"] and n < j["work"], "job window or completion")
            setup = bool(n and not prev and j["restart"])
            require((a == -1) == setup, "invalid restart")
            if setup:
                watts += j["restart"]
            else:
                require(a <= len(j["modes"]), "mode")
                rate, w, low = j["modes"][a - 1]
                units = min(rate, j["work"] - n)
                n += units
                b += low * units
                require(b <= j["budget"], "quality")
                watts += w
        require(t + 1 < j["d"] or n == j["work"], "deadline " + j["name"])
        new.append((n, b, bool(a)))
    require(watts <= ceiling, "cap")
    return tuple(new), watts


def execute(c, es, plan):
    s = ((0, 0, False),) * len(c["jobs"])
    require(len(plan["actions"]) == len(plan["power"]) == c["slots"], "horizon")
    history = []
    for t, a in enumerate(plan["actions"]):
        s, w = step(c, t, s, a, bound(c, es, t))
        integer(plan["power"][t])
        require(plan["power"][t] == w, "power mismatch")
        history.append(s)
    return history


def _rows(options, workers):
    """Extend legal prefixes. When all workers are busy, pad with pauses."""
    if sum(len(opt) > 1 for opt in options) <= workers:
        yield from itertools.product(*options)
        return
    stack = [((), workers)]
    while stack:
        row, free = stack.pop()
        if not free or len(row) == len(options):
            yield row + (0,) * (len(options) - len(row))
        else:
            for command in options[len(row)]:
                stack.append((row + (command,), free - int(command != 0)))


def reachable(c, es, prefix=()):
    require(len(prefix) <= c["slots"], "prefix past horizon")
    states = {((0, 0, False),) * len(c["jobs"])}
    speeds = [max(m[0] for m in j["modes"]) for j in c["jobs"]]
    for t in range(c["slots"]):
        dest = set()
        ceiling = bound(c, es, t)
        for s in states:
            options = []
            # Independent necessary bound. Even full speed in every remaining
            # slot may fall short. Ignore setup time for this optimistic test.
            if any(
                j["work"] - cell[0] > speed * max(0, j["d"] - t)
                for cell, speed, j in zip(s, speeds, c["jobs"])
            ):
                continue
            for j, (n, _, prev) in zip(c["jobs"], s):
                if n == j["work"] or t < j["r"]:
                    options.append([0])
                elif n and not prev and j["restart"]:
                    options.append([0, -1])
                else:
                    options.append(range(len(j["modes"]) + 1))
            actions = [prefix[t]] if t < len(prefix) else _rows(options, c["workers"])
            for a in actions:
                try:
                    dest.add(step(c, t, s, a, ceiling)[0])
                except ValueError:
                    pass
        states = dest
        if not states:
            return False
    return True


def check_evidence(cert):
    require(isinstance(cert, dict) and cert.get("evidence") == "discrete model",
            "invalid certificate evidence")


def check_staircase(bounds, pairs, feasible, replay=None):
    """Check each claimed maximum and independently exclude every outside step."""
    x, y = bounds
    prev, top = -1, y + 1
    require(isinstance(pairs, list) and pairs, "empty frontier")
    for i, pair in enumerate(pairs):
        require(isinstance(pair, list) and len(pair) == 2, "expected a watt pair")
        a, b = pair
        integer(a)
        integer(b)
        require(prev < a <= x and b < top, "invalid order or out of bounds")
        if replay is None:
            require(feasible(pair), "infeasible frontier point")
        else:
            replay(i, pair)
        if b < y:
            require(not feasible([prev + 1, b + 1]), "missing feasible point")
        prev, top = a, b
    if prev < x:
        require(not feasible([prev + 1, 0]), "missing axis")


def verify_frontier(c, cert):
    """Prove completeness by checking every minimal excluded pair."""
    validate(c)
    check_evidence(cert)
    require(cert["mode"] == "frontier" and len(c["requests"]) == 2, "unexpected mode")

    def events(pair):
        return [dict(e, watts=n) for e, n in zip(c["requests"], pair) if n]

    # The supplied schedules establish the positive corners. Only excluded
    # points need independent forward search.
    rows = cert["corners"]
    require(isinstance(rows, list), "expected a list of corners")
    check_staircase(
        [e["watts"] for e in c["requests"]],
        [row["maximum"] for row in rows],
        lambda p: reachable(c, events(p)),
        lambda i, p: execute(c, events(p), rows[i]),
    )


def verify_offer(c, cert, expected_pair=None):
    """Independently verify the query, both exact limits and its witness or core."""
    validate(c)
    require(cert["mode"] == "offer" and len(c["requests"]) == 2, "offer scope")
    check_evidence(cert)
    require(
        cert["scope"] == "before either window, fixed reference, discrete model",
        "invalid offer scope",
    )
    pair = cert["requested_W"]
    require(isinstance(pair, list) and len(pair) == 2, "offer pair")
    if expected_pair is not None:
        expected = list(expected_pair)
        require(
            len(expected) == 2
            and all(type(w) is int for w in expected)
            and pair == expected,
            "unexpected pair",
        )
    for w, e in zip(pair, c["requests"]):
        integer(w)
        require(w <= e["watts"], "offer outside box")

    def events(values):
        return [dict(e, watts=w) for e, w in zip(c["requests"], values) if w]

    checks = {}

    def feasible(values):
        k = tuple(values)
        if k not in checks:
            checks[k] = reachable(c, events(k))
        return checks[k]

    # A reported maximum requires attainability and exclusion of the next
    # integer. Null means even zero on the variable axis cannot work.
    limits = (cert["max_first_at_second_W"], cert["max_second_at_first_W"])
    for i, limit in enumerate(limits):
        trial = pair.copy()
        if limit is None:
            trial[i] = 0
            require(not feasible(trial), "false standalone impossibility")
            continue
        integer(limit)
        maximum = c["requests"][i]["watts"]
        require(limit <= maximum, "limit outside box")
        trial[i] = limit
        require(feasible(trial), "unattainable limit")
        if limit < maximum:
            trial[i] += 1
            require(not feasible(trial), "understated limit")

    if "alternatives_W" in cert:
        check_staircase(pair, cert["alternatives_W"], feasible)

    active = events(pair)
    success = all(limit is not None and w <= limit for w, limit in zip(pair, limits))
    if success:
        require(
            cert["status"] == "accepted"
            and "core" not in cert
            and "reason" not in cert,
            "false offer refusal",
        )
        execute(c, active, cert["schedule"])
        if not active:
            require(
                list(map(tuple, cert["schedule"]["actions"]))
                == list(map(tuple, c["reference_actions"])),
                "zero request must keep the reference",
            )
    else:
        require(
            cert["status"] == "proved" and "schedule" not in cert,
            "false offer acceptance",
        )
        # The two sizes were queried together. Unlike a stream, the
        # conflict may be the *first* window alone. The axis tests above
        # already established which singleton or joint sets are impossible.
        singles = [
            [e["id"]]
            for e, limit in zip(c["requests"], reversed(limits))
            if limit is None
        ]
        valid = singles or [[e["id"] for e in active]]
        require(cert["core"] in valid, "bad offer core")
        reason = (
            "joint conflict"
            if len(cert["core"]) == 2
            else "at least one window exceeds standalone capacity"
        )
        require(cert["reason"] == reason, "wrong offer reason")
    return active


def checked_run(c, cert):
    """Resolve positive window sizes before playback or paired scoring."""
    if cert["mode"] == "offer":
        events = verify_offer(c, cert)
        require(cert["status"] == "accepted", "a refused offer has no schedule")
        decisions = [{"id": e["id"], "status": "accepted"} for e in events]
        return dict(c, requests=events), dict(cert["schedule"], log=decisions)
    verify(c, cert)
    return c, cert


def check_core(c, trial, ids, prefix):
    """Disprove all schedules, then require a witness after each deletion."""
    core = [a for a in trial if a["id"] in ids]
    require(trial[-1] in core and [a["id"] for a in core] == ids, "bad core")
    require(not reachable(c, core, prefix), "false impossibility")
    for a in core:
        require(reachable(c, [b for b in core if b != a], prefix), "redundant core")
    return core


def verify_obstruction(c, obstruction):
    """Check an interval deficit in the homogeneous unit-mode specialization."""
    validate(c)
    check_evidence(obstruction)
    require(obstruction["mode"] == "obstruction", "unexpected mode")
    start, end = obstruction["interval"]
    integer(start)
    integer(end)
    require(start < end <= c["slots"], "interval")
    p = c["jobs"][0]["modes"][0][1]
    require(
        all(
            len(j["modes"]) == 1
            and tuple(j["modes"][0]) == (1, p, 0)
            and not j["restart"]
            for j in c["jobs"]
        ),
        "requires unit modes",
    )
    trapped = sum(j["work"] for j in c["jobs"] if j["r"] >= start and j["d"] <= end)
    capacity = sum(
        min(c["workers"], max(0, (bound(c, c["requests"], t) - c["idle"]) // p))
        for t in range(start, end)
    )
    integer(obstruction["need"])
    integer(obstruction["available"])
    require(
        obstruction["need"] == trapped > capacity == obstruction["available"],
        "no such interval deficit",
    )


def verify(c, cert, expected_mode=None, expected_statuses=None, expected_pair=None):
    if expected_mode is not None:
        require(cert["mode"] == expected_mode, "unexpected mode")
    if cert["mode"] == "offer":
        verify_offer(c, cert, expected_pair)
        if expected_statuses is not None:
            require([cert["status"]] == list(expected_statuses), "unexpected decisions")
        return
    require(expected_pair is None, "a pair requires an offer")
    check_evidence(cert)
    validate(c)
    accepted = []
    require(cert["mode"] in ("batch", "rolling"), "mode")
    current = [tuple(a) for a in c["reference_actions"]]
    start = 0
    witnesses = {tuple(c["baseline"])}
    for witness in cert["initial_menu"]:
        execute(c, [], witness)
    require(len(cert["log"]) == len(c["requests"]), "missing decision")
    if expected_statuses is not None:
        require(
            [d["status"] for d in cert["log"]] == list(expected_statuses),
            "unexpected decisions",
        )
    for e, row in zip(c["requests"], cert["log"]):
        require(row["id"] == e["id"], "request order")
        if cert["mode"] == "rolling":
            require(e["start"] >= start, "chronology")
            start = e["start"]
        prefix = current[:start]
        if row["status"] == "accepted":
            require(
                list(map(tuple, row["actions"][:start])) == prefix, "rewritten prefix"
            )
            current = list(map(tuple, row["actions"]))
            accepted.append(e)
            execute(c, accepted, row)
            witnesses.add(tuple(row["power"]))
        elif row["status"] == "proved":
            integer(row["locked_slots"])
            require(row["locked_slots"] == start, "wrong proof scope")
            trial = accepted + [e]
            core = check_core(c, trial, row["core"], prefix)
            for w in row["ceiling"]:
                require(type(w) is int, "ceiling value")
            require(
                row["ceiling"] == [bound(c, core, t) for t in range(c["slots"])],
                "ceiling",
            )
            if row["advance_core"] == []:
                require(reachable(c, trial), "false prefix attribution")
                cause = "executed prefix"
            else:
                if start or row["core"] != row["advance_core"]:
                    check_core(c, trial, row["advance_core"], ())
                cause = "earlier cap" if len(row["advance_core"]) > 1 else "standalone"
            require(row["cause"] == cause, "wrong cause")
        else:
            require(row["status"] == "unknown", "invalid status")
            require(
                set(row) <= {"status", "id", "reason"}, "unexpected claim on cutoff"
            )
    require(list(map(tuple, cert["actions"])) == current, "changed final actions")
    execute(c, accepted, cert)
    menu = [tuple(w["power"]) for w in cert["initial_menu"]]
    expected = {
        w
        for w in witnesses
        if not any(v != w and all(x <= y for x, y in zip(v, w)) for v in witnesses)
    }
    require(set(menu) == expected and len(menu) == len(expected), "incorrect menu")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("problem")
    parser.add_argument("certificate")
    parser.add_argument(
        "--expect",
        choices=["rolling", "batch", "frontier", "obstruction", "offer"],
        help="reject certificates with a different commitment scope",
    )
    parser.add_argument(
        "--decisions",
        nargs="+",
        choices=["accepted", "proved", "unknown"],
        help="require a particular ordered list of admission outcomes",
    )
    parser.add_argument(
        "--pair",
        type=int,
        nargs=2,
        metavar=("A_W", "B_W"),
        help="require these exact request sizes in an offer decision",
    )
    parser.add_argument(
        "--alternatives", action="store_true",
        help="require the complete set of maximal feasible pairs in the requested box",
    )
    args = parser.parse_args()
    try:
        with open(args.problem) as x, open(args.certificate) as y:
            c, cert = json.load(x), json.load(y)
        if args.alternatives:
            require(cert["mode"] == "offer" and "alternatives_W" in cert,
                    "expected offer alternatives")
        require(
            args.pair is None or cert["mode"] == "offer", "a pair requires an offer"
        )
        require(
            not args.decisions or cert["mode"] in ("batch", "rolling", "offer"),
            "decision list only applies to admissions",
        )
        if cert["mode"] == "obstruction":
            require(args.expect in (None, "obstruction"), "unexpected mode")
            verify_obstruction(c, cert)
        elif cert["mode"] == "frontier":
            require(args.expect in (None, "frontier"), "unexpected mode")
            verify_frontier(c, cert)
        else:
            verify(c, cert, args.expect, args.decisions, args.pair)
    except (OSError, TypeError, IndexError, KeyError, ValueError) as exc:
        parser.error(f"invalid input or certificate ({exc})")
    print("verified", cert["mode"])
