"""Offline cap admission. A state cell is (remaining work, low-quality allowance, hot)."""

import argparse
import json
from functools import lru_cache
from heapq import heappop, heappush
from itertools import combinations, product


def initial(c):
    return tuple((j["work"], j["budget"], False) for j in c["jobs"])


def caps(c, events):
    ceiling = [c["limit"]] * c["slots"]
    for e in events:
        for t in range(e["start"], e["end"]):
            ceiling[t] = min(ceiling[t], c["baseline"][t] - e["watts"])
    return ceiling


def _choices(c, t, state):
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
    return choices


def _worker_rows(choices, workers):
    """Choose at most one active job per worker before expanding modes."""
    ready = [i for i, options in enumerate(choices) if len(options) > 1]
    if len(ready) <= workers:
        yield from product(*choices)
        return
    paused = [options[0] for options in choices]
    for count in range(workers + 1):
        for active in combinations(ready, count):
            for selected in product(*(choices[i][1:] for i in active)):
                row = paused.copy()
                for i, option in zip(active, selected):
                    row[i] = option
                yield row


def moves(c, t, state, limit, kind="queue"):
    choices = _choices(c, t, state)
    result = []
    order = sorted(range(len(state)), key=lambda i: (c["jobs"][i]["d"], i))
    for row in _worker_rows(choices, c["workers"]):
        action, draw, dest, done = zip(*row)
        w = c["idle"] + sum(draw)
        if w > limit:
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
    """Recover planner state from known commands without exploring alternatives."""
    history, state = [], initial(c)
    for t, command in enumerate(actions):
        a = tuple(command)
        if (
            t >= c["slots"]
            or len(a) != len(state)
            or sum(x != 0 for x in a) > c["workers"]
        ):
            raise ValueError("invalid reference row")
        draw = c["idle"]
        dest = []
        for value, options in zip(a, _choices(c, t, state), strict=True):
            if type(value) is not int:
                raise ValueError("invalid command")
            selected = next((p for p in options if p[0] == value), None)
            if selected is None:
                raise ValueError("illegal reference action")
            draw += selected[1]
            dest.append(selected[2])
        if draw > c["limit"]:
            raise ValueError("reference exceeds limit")
        state = tuple(dest)
        history.append((a, draw, state))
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


def _quantum_jobs(jobs, horizon):
    """Freeze single-pass inputs before validation and execution."""
    if type(horizon) is not int or horizon < 0:
        raise ValueError("invalid horizon")
    by_release = [[] for _ in range(horizon)]
    for i, (r, d, n) in enumerate(jobs):
        if (
            any(type(x) is not int for x in (r, d, n))
            or not 0 <= r < d <= horizon
            or n < 0
        ):
            raise ValueError("invalid quantum job")
        by_release[r].append((d, i, n))
    return by_release


def intervals(jobs, horizon):
    """Nonzero interval demands in start/end order, in O(H² + J) time."""
    releases = _quantum_jobs(jobs, horizon)
    by_deadline = [0] * (horizon + 1)
    groups = []
    for start in reversed(range(horizon)):
        for d, _, n in releases[start]:
            by_deadline[d] += n
        demand = 0
        group = []
        for end in range(start + 1, horizon + 1):
            demand += by_deadline[end]
            if demand:
                group.append((start, end, demand))
        groups.append(group)
    return [entry for group in reversed(groups) for entry in group]


def _deficit(releases, capacities, end):
    """At the first missed deadline, find the trapped work by scanning back."""
    demand = capacity = 0
    for start in reversed(range(end)):
        demand += sum(n for d, _, n in releases[start] if d <= end)
        capacity += capacities[start]
        if demand > capacity:
            return {"interval": [start, end], "need": demand, "available": capacity}
    raise AssertionError("EDF missed a deadline without an interval deficit")


def _allocate(jobs, capacities, *, profile):
    capacities = tuple(capacities)
    if any(type(x) is not int or x < 0 for x in capacities):
        raise ValueError("invalid quantum capacity")
    horizon = len(capacities)
    releases = _quantum_jobs(jobs, horizon)
    width = sum(map(len, releases))
    due = [0] * (horizon + 1)
    queue = []
    rows = []
    for t, available in enumerate(capacities):
        for d, i, n in releases[t]:
            if n:
                heappush(queue, (d, i, n))
                due[d] += n
        if not profile:
            row = [0] * width
        while available and queue:
            d, i, n = heappop(queue)
            done = min(n, available)
            if not profile:
                row[i] = done
            available -= done
            if done < n:
                heappush(queue, (d, i, n - done))
        if queue and queue[0][0] <= t + 1:
            return None if profile else _deficit(releases, capacities, t + 1)
        if not profile:
            rows.append(row)
    if not profile:
        return rows
    for k in range(1, horizon + 1):
        due[k] += due[k - 1]
    for k in reversed(range(horizon)):
        due[k] = max(due[k], due[k + 1] - capacities[k])
    return tuple(due[1:])


def edf(jobs, capacities):
    """Integral parallel work per job and slot, or a certified interval deficit."""
    return _allocate(jobs, capacities, profile=False)


def recovery_profile(jobs, maximum):
    """Minimum cumulative service at each boundary for fixed future arrivals.

    Reindex time to zero and place released residual work at release zero.
    Return None when even maximum service cannot finish the work.
    """
    return _allocate(jobs, maximum, profile=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("problem")
    parser.add_argument("--budget", type=int)
    parser.add_argument("--rolling", action="store_true")
    args = parser.parse_args()
    with open(args.problem) as f:
        print(json.dumps(decide(json.load(f), args.budget, args.rolling), indent=2))
