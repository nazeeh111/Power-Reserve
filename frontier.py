"""Exact two-window offer, before either window begins. One witness per maximal pair."""

import json
import sys
from functools import lru_cache

from checker import validate
from reserve import caps, pack, search


def frontier(c):
    validate(c)
    if len(c["requests"]) != 2:
        raise ValueError("expected exactly two request windows")
    x, y = c["requests"]

    @lru_cache(None)
    def witness(a, b):
        es = [dict(e, watts=n) for e, n in [(x, a), (y, b)] if n]
        return search(c, caps(c, es))[1]

    def largest(yes, hi):
        lo = 0
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if yes(mid):
                lo = mid
            else:
                hi = mid - 1
        return lo

    result = []
    a = 0
    while a <= x["watts"] and witness(a, 0):
        b = largest(lambda n, a=a: witness(a, n), y["watts"])
        right = largest(lambda n, b=b: witness(n, b), x["watts"])
        result.append(dict(maximum=[right, b], **pack(witness(right, b))))
        a = right + 1
    return {"mode": "frontier", "evidence": "discrete model", "corners": result}


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        print(json.dumps(frontier(json.load(f)), indent=2))
