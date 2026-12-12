"""Inspect an exact two-window offer and return a checked schedule or alternatives."""

import argparse
import json
from pathlib import Path

from checker import execute, verify_frontier
from frontier import frontier


def inspect_pair(case, first, second):
    """Zero on either axis means no request. Never extrapolate beyond the box."""
    requests = case["requests"]
    if len(requests) != 2:
        raise ValueError("exactly two windows required")
    for event, watts in zip(requests, (first, second)):
        if type(watts) is not int or not 0 <= watts <= event["watts"]:
            raise ValueError(f"{event['id']} must be between 0 and {event['watts']} W")

    certificate = frontier(case)
    verify_frontier(case, certificate)
    points = certificate["corners"]
    result = {
        "requested_W": [first, second],
        "scope": "before either window, fixed reference, discrete model",
        "status": "proved",
        "max_second_at_first_W": None,
        "max_first_at_second_W": None,
    }
    for row in points:
        a, b = row["maximum"]
        if a >= first and result["max_second_at_first_W"] is None:
            result["max_second_at_first_W"] = b
        if b >= second:
            result["max_first_at_second_W"] = a
        if a >= first and b >= second and "schedule" not in result:
            events = [dict(e, watts=w) for e, w in zip(requests, (first, second)) if w]
            execute(case, events, row)
            result.update(
                status="accepted",
                schedule={"actions": row["actions"], "power": row["power"]},
            )
    if "schedule" not in result:
        axes = [result["max_second_at_first_W"], result["max_first_at_second_W"]]
        result["reason"] = (
            "joint conflict"
            if None not in axes
            else "at least one window exceeds standalone capacity"
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("problem", type=Path)
    parser.add_argument("first", type=int, help="first reduction in watts")
    parser.add_argument("second", type=int, help="second reduction in watts")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                inspect_pair(
                    json.loads(args.problem.read_text()), args.first, args.second
                ),
                indent=2,
            )
        )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
