"""Query an exact two-window frontier and emit a checkable offer decision."""

import argparse
import json
from copy import deepcopy
from pathlib import Path

from checker import execute, verify_frontier
from frontier import frontier


def validate_pair(requests, first, second):
    if len(requests) != 2:
        raise ValueError("exactly two windows required")
    for event, watts in zip(requests, (first, second)):
        if type(watts) is not int or not 0 <= watts <= event["watts"]:
            raise ValueError(f"{event['id']} must be between 0 and {event['watts']} W")


class CheckedOffer:
    """Verify the complete frontier once. Never trust caller-owned mutable rows."""

    def __init__(self, case, certificate=None):
        self._case = deepcopy(case)
        saved = frontier(self._case) if certificate is None else deepcopy(certificate)
        verify_frontier(self._case, saved)
        self._points = saved["corners"]

    def inspect(self, first, second):
        case = self._case
        requests = case["requests"]
        validate_pair(requests, first, second)
        # The corners increase on A and decrease on B. Each axis maximum
        # remains undefined if the fixed request alone is infeasible.
        b_limit = next(
            (r["maximum"][1] for r in self._points if r["maximum"][0] >= first), None
        )
        a_limit = next(
            (
                r["maximum"][0]
                for r in reversed(self._points)
                if r["maximum"][1] >= second
            ),
            None,
        )
        result = {
            "mode": "offer",
            "evidence": "discrete model",
            "requested_W": [first, second],
            "scope": "before either window, fixed reference, discrete model",
            "max_second_at_first_W": b_limit,
            "max_first_at_second_W": a_limit,
        }
        if b_limit is None or second > b_limit:
            standalone = [
                e["id"]
                for e, limit in zip(requests, (b_limit, a_limit))
                if limit is None
            ]
            return dict(
                result,
                status="proved",
                core=standalone[:1] or [e["id"] for e in requests],
                reason="at least one window exceeds standalone capacity"
                if standalone
                else "joint conflict",
            )

        events = [dict(e, watts=w) for e, w in zip(requests, (first, second)) if w]
        if events:
            row = next(
                r
                for r in self._points
                if r["maximum"][0] >= first and r["maximum"][1] >= second
            )
            schedule = {"actions": row["actions"], "power": row["power"]}
        else:
            schedule = {"actions": case["reference_actions"], "power": case["baseline"]}
        execute(case, events, schedule)
        return dict(result, status="accepted", schedule=deepcopy(schedule))


def inspect_pair(case, first, second, *, certificate=None):
    """Zero on either axis removes the request. Never extrapolate beyond the box."""
    validate_pair(case["requests"], first, second)
    return CheckedOffer(case, certificate).inspect(first, second)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("problem", type=Path)
    parser.add_argument("first", type=int, help="first reduction in watts")
    parser.add_argument("second", type=int, help="second reduction in watts")
    parser.add_argument("--frontier", type=Path, help="verify and use a saved frontier")
    args = parser.parse_args()
    try:
        saved = json.loads(args.frontier.read_text()) if args.frontier else None
        result = inspect_pair(
            json.loads(args.problem.read_text()),
            args.first,
            args.second,
            certificate=saved,
        )
        print(json.dumps(result, indent=2))
    except (OSError, KeyError, TypeError, ValueError, IndexError) as exc:
        parser.error(str(exc))
