"""Offline cap admission. A state cell is (remaining work, low-quality allowance, hot)."""

import argparse
import json
from functools import lru_cache
from itertools import product


def initial(c):
    return tuple((j["work"], j["budget"], False) for j in c["jobs"])


def caps(c, events):
    ceiling = [c["limit"]] * c["slots"]
    for e in events:
        for t in range(e["start"], e["end"]):
            ceiling[t] = min(ceiling[t], c["baseline"][t] - e["watts"])
    return ceiling


def moves(c, t, state, limit, kind="queue"):
    """Commands 0=pause, -1=warm up, i>0=mode index (one-based)."""
    choices = []
    for j, (left, allowance, hot) in zip(c["jobs"], state):
        opts = [(0, 0, (left, allowance, False), 0)]
        if left and j["r"] <= t < j["d"]:
            if j["restart"] and left < j["work"] and not hot:
                opts.append((-1, j["restart"], (left, allowance, True), 0))
            else:
                for i, (rate, w, low) in enumerate(j["modes"], 1):
                    done = min(rate, left)
                    if allowance >= low * done:
                        opts.append(
                            (
                                i,
                                w,
                                (left - done, allowance - low * done, left > done),
                                done,
                            )
                        )
        choices.append(opts)
    result = []
    order = sorted(range(len(state)), key=lambda i: (c["jobs"][i]["d"], i))
    for row in product(*choices):
        action, draw, dest, done = zip(*row)
        w = c["idle"] + sum(draw)
        if w > limit or sum(x != 0 for x in action) > c["workers"]:
            continue
        if kind == "static" and max(draw) * c["workers"] > limit - c["idle"]:
            continue
        # Maximize slot throughput under a shared budget for the elasticity arm.
        priority = tuple((done[i], abs(action[i]) > 0) for i in order)
        if kind == "elastic":
            key = (sum(done), sum(x != 0 for x in action), -w, priority)
        else:
            key = (priority, -w)
        result.append((key, action, w, dest))
    result.sort(reverse=True)
    return result


def search(c, limits, start=0, state=None, budget=None, *, prune=True, stats=None):
    """Find a complete suffix. Only exhausted search proves infeasibility."""
    if budget is not None and (type(budget) is not int or budget < 0):
        raise ValueError("budget must be a nonnegative integer")
    nodes = 0
    if stats is None:
        stats = {}
    stats.update(nodes=0, pruned=0)

    # A relaxation for each job in isolation. It may use all power and a worker,
    # ignore cold starts and run low-quality modes without limit. Impossibility
    # even then is sufficient to skip the child without entering a search node.
    maximum = []
    if prune:
        for job in c["jobs"]:
            rates = [0] * (c["slots"] + 1)
            for t in reversed(range(job["r"], job["d"])):
                rates[t] = rates[t + 1] + max(
                    (
                        rate
                        for rate, draw, _ in job["modes"]
                        if draw + c["idle"] <= limits[t]
                    ),
                    default=0,
                )
            rates[: job["r"]] = [rates[job["r"]]] * job["r"]
            maximum.append(rates)

    @lru_cache(None)
    def visit(t, s):
        nonlocal nodes
        if budget is not None and nodes >= budget:
            raise InterruptedError
        nodes += 1
        stats["nodes"] = nodes
        for j, (n, _, hot) in zip(c["jobs"], s):
            setup = int(bool(n and j["restart"] and n < j["work"] and not hot))
            if n and n > (j["d"] - max(t, j["r"]) - setup) * max(
                m[0] for m in j["modes"]
            ):
                return None
        if t == c["slots"]:
            return ()
        for _, a, w, dest in moves(c, t, s, limits[t]):
            if prune and any(
                cell[0] > rates[t + 1] for cell, rates in zip(dest, maximum)
            ):
                stats["pruned"] += 1
                continue
            tail = visit(t + 1, dest)
            if tail is not None:
                return ((a, w, dest),) + tail
        return None

    try:
        plan = visit(start, initial(c) if state is None else state)
    except InterruptedError:
        return "unknown", None
    return ("proved" if plan is None else "accepted"), plan


def pack(plan):
    return {"actions": [a for a, _, _ in plan], "power": [w for _, w, _ in plan]}


def interpret(c, actions):
    history, s = [], initial(c)
    for t, command in enumerate(actions):
        a, w, s = next(
            (a, w, dest)
            for _, a, w, dest in moves(c, t, s, c["limit"])
            if tuple(command) == a
        )
        history.append((a, w, s))
    return tuple(history)


def minimal_conflict(c, events, prefix):
    """Deletion-minimal among the proposed event and earlier admitted events."""
    state = prefix[-1][2] if prefix else initial(c)
    core = events.copy()
    for old in events[:-1]:
        subset = [e for e in core if e != old]
        if search(c, caps(c, subset), len(prefix), state)[0] == "proved":
            core = subset
    return core


def explain(c, events, prefix):
    """Explain an exhaustive negative both at decision time and before execution."""
    core = minimal_conflict(c, events, prefix)
    if not prefix:
        advance = core
    elif search(c, caps(c, events))[0] == "proved":
        advance = minimal_conflict(c, events, ())
    else:
        advance = []
    if not advance:
        cause = "executed prefix"
    elif len(advance) == 1:
        cause = "standalone"
    else:
        cause = "earlier cap"
    return {
        "locked_slots": len(prefix),
        "core": [e["id"] for e in core],
        "ceiling": caps(c, core),
        "cause": cause,
        "advance_core": [e["id"] for e in advance],
    }


def propose(c, trial, plan, start, budget=None, *, prune=True, stats=None):
    """One proposal. Never change the executed prefix, even after a cutoff."""
    prefix = plan[:start]
    state = prefix[-1][2] if prefix else initial(c)
    limits = caps(c, trial)
    status, tail = search(c, limits, start, state, budget, prune=prune, stats=stats)
    if (
        prune
        and status == "unknown"
        and all(w <= m for (_, w, _), m in zip(plan, limits))
    ):
        return "accepted", plan
    return status, None if tail is None else prefix + tail


def decide(c, budget=None, rolling=False):
    """Lock past actions in rolling mode. Earlier caps always remain binding."""
    from checker import validate

    validate(c)
    c = dict(c)
    events = c.pop("requests")
    accepted, log = [], []
    plan = interpret(c, c["reference_actions"])
    witnesses = [plan]
    last = 0
    for event in events:
        trial = accepted + [event]
        start = event["start"] if rolling else 0
        if start < last:
            raise ValueError("rolling requests must be chronological")
        last = start
        prefix = plan[:start]
        status, candidate = propose(c, trial, plan, start, budget)
        row = {"id": event["id"], "status": status}
        if status == "accepted":
            plan = candidate
            witnesses.append(plan)
            accepted.append(event)
            row.update(pack(plan))
        elif status == "proved":
            row.update(explain(c, trial, prefix))
        else:
            row.update(reason="node budget exhausted, prior plan retained")
        log.append(row)
    return dict(
        evidence="discrete model",
        log=log,
        mode="rolling" if rolling else "batch",
        initial_menu=menu(witnesses),
        **pack(plan),
    )


def menu(plans):
    """Keep componentwise minimal power witnesses. Each covers looser ceilings."""
    kept = {}

    def below(x, y):
        return all(a <= b for a, b in zip(x, y))

    for plan in plans:
        key = tuple(entry[1] for entry in plan)
        if any(below(p, key) for p in kept):
            continue
        kept = {p: a for p, a in kept.items() if not below(key, p)}
        kept[key] = pack(plan)
    return list(kept.values())


def intervals(jobs, horizon):
    """jobs are (release, deadline, parallelizable quanta)."""
    return [
        (i, k, demand)
        for i in range(horizon)
        for k in range(i + 1, horizon + 1)
        if (demand := sum(n for r, d, n in jobs if i <= r and d <= k))
    ]


def recovery_profile(jobs, maximum):
    """Minimum cumulative suffix capacities, given a fixed future arrival stream.

    Time is reindexed to zero. r=0 jobs are the released residual backlog.
    Return None for the empty feasible set.
    """
    if not isinstance(edf(jobs, maximum), list):
        return None
    horizon = len(maximum)
    profile = [sum(n for _, d, n in jobs if d <= k) for k in range(horizon + 1)]
    for k in reversed(range(horizon)):
        profile[k] = max(profile[k], profile[k + 1] - maximum[k])
    return tuple(profile[1:])


def edf(jobs, capacities):
    if any(type(x) is not int or x < 0 for x in capacities) or any(
        not (0 <= r < d <= len(capacities) and n >= 0)
        or any(type(x) is not int for x in (r, d, n))
        for r, d, n in jobs
    ):
        raise ValueError("invalid quantum window or capacity")
    for i, k, demand in intervals(jobs, len(capacities)):
        if sum(capacities[i:k]) < demand:
            return {
                "interval": [i, k],
                "need": demand,
                "available": sum(capacities[i:k]),
            }
    left = [n for _, _, n in jobs]
    rows = []
    for t, cap in enumerate(capacities):
        row = [0] * len(jobs)
        for j in sorted(range(len(jobs)), key=lambda j: jobs[j][1]):
            if jobs[j][0] <= t < jobs[j][1]:
                row[j] = min(cap, left[j])
                left[j] -= row[j]
                cap -= row[j]
        rows.append(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("problem")
    parser.add_argument("--budget", type=int)
    parser.add_argument("--rolling", action="store_true")
    args = parser.parse_args()
    with open(args.problem) as f:
        print(json.dumps(decide(json.load(f), args.budget, args.rolling), indent=2))
