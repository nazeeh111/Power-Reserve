"""Independent exhaustive placements for small synthetic workloads."""

import itertools
import json
import random
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import checker
import reserve
from frontier import frontier
from offer import CheckedOffer, inspect_pair


def job_schedules(job, horizon):
    """Try every command string for this job before applying shared limits."""
    for commands in itertools.product((-1, 0, 1, 2), repeat=job["d"] - job["r"]):
        work = quality = 0
        draw = []
        for t, a in enumerate(commands):
            if a == 0:
                draw.append(0)
                continue
            cold = work > 0 and commands[t - 1] == 0 and job["restart"] > 0
            if work == job["work"] or cold != (a == -1):
                break
            if cold:
                draw.append(job["restart"])
                continue
            rate, w, low = job["modes"][a - 1]
            units = min(rate, job["work"] - work)
            work += units
            quality += units * low
            draw.append(w)
        else:
            if work == job["work"] and quality <= job["budget"]:
                before = (0,) * job["r"]
                after = (0,) * (horizon - job["d"])
                yield before + commands + after, before + tuple(draw) + after


def placements(c):
    pools = [job_schedules(j, c["slots"]) for j in c["jobs"]]
    for combination in itertools.product(*pools):
        rows = tuple(zip(*(a for a, _ in combination)))
        if any(sum(a != 0 for a in row) > c["workers"] for row in rows):
            continue
        power = tuple(c["idle"] + sum(w) for w in zip(*(p for _, p in combination)))
        if max(power) <= c["limit"]:
            yield rows, power


def workloads():
    rng = random.Random(208931)
    for _ in range(500):
        h = rng.randint(3, 4)
        c = {
            "slots": h,
            "idle": 1,
            "workers": rng.choice([1, 2]),
            "limit": rng.randint(5, 8),
            "jobs": [],
            "requests": [],
        }
        for name in ("a", "b"):
            r = rng.randint(0, 1)
            c["jobs"].append(
                {
                    "name": name,
                    "r": r,
                    "d": rng.randint(r + 1, h),
                    "work": rng.randint(1, 3),
                    "restart": rng.choice((0, 2, 3)),
                    "budget": rng.randint(0, 2),
                    "modes": [[1, rng.randint(1, 2), 1], [2, rng.randint(3, 4), 0]],
                }
            )
        schedules = list(placements(c))
        if not schedules:
            continue
        c["reference_actions"], c["baseline"] = rng.choice(schedules)
        for name in "AB":
            start = rng.randrange(h)
            c["requests"].append(
                {
                    "id": name,
                    "start": start,
                    "end": rng.randint(start + 1, h),
                    "watts": 7,
                }
            )
        events = sorted(c["requests"], key=lambda e: e["start"])
        stream = [dict(e, watts=rng.randint(1, 4)) for e in events]
        yield c, schedules, dict(c, requests=stream)


def relief(c, power, event):
    window = range(event["start"], event["end"])
    return min(c["baseline"][t] - power[t] for t in window)


class Offers(unittest.TestCase):
    def test_enumerated_schedules(self):
        count = overlap = 0
        for c, schedules, stream in itertools.islice(workloads(), 160):
            count += 1
            a, b = c["requests"]
            overlap += int(max(a["start"], b["start"]) < min(a["end"], b["end"]))
            with self.subTest(workload=count):
                # Zero removes a window, even if its reference has negative relief.
                envelope = [
                    (max(0, relief(c, p, a)), max(0, relief(c, p, b)))
                    for _, p in schedules
                ]
                table = CheckedOffer(c, frontier(c))
                grid = {
                    (x, y) for x, y in itertools.product(range(8), repeat=2)
                    if any(p >= x and q >= y for p, q in envelope)
                }
                for x, y in itertools.product(range(8), repeat=2):
                    decision = table.inspect(x, y, alternatives=True)
                    feasible = (x, y) in grid
                    # A point is maximal iff neither one-watt increase works.
                    options = sorted(
                        [a, b] for a, b in grid
                        if a <= x and b <= y
                        and (a == x or (a+1, b) not in grid)
                        and (b == y or (a, b+1) not in grid)
                    )
                    self.assertEqual(decision["alternatives_W"], options)
                    self.assertEqual(
                        decision["status"], "accepted" if feasible else "proved"
                    )
                    self.assertEqual(
                        decision["max_second_at_first_W"],
                        max((q for p, q in envelope if p >= x), default=None),
                    )
                    self.assertEqual(
                        decision["max_first_at_second_W"],
                        max((p for p, q in envelope if q >= y), default=None),
                    )
                    if feasible:
                        plan = decision["schedule"]
                        self.assertIn(
                            (tuple(map(tuple, plan["actions"])), tuple(plan["power"])),
                            schedules,
                        )
                    if x in (0, 2, 7) and y in (0, 2, 7):
                        checker.verify_offer(c, decision, (x, y))
                for budget in (None, 1, 6):
                    self.check_stream(stream, schedules, budget)
        self.assertEqual(count, 160)
        self.assertGreater(overlap, 0)

    def check_stream(self, c, schedules, budget):
        cert = reserve.decide(c, budget=budget, rolling=True)
        checker.verify(c, cert, "rolling")
        prior = c["reference_actions"]
        admitted = []
        for event, verdict in zip(c["requests"], cert["log"], strict=True):
            t = event["start"]
            possible = [
                (a, p)
                for a, p in schedules
                if prior[:t] == a[:t]
                and all(relief(c, p, e) >= e["watts"] for e in admitted + [event])
            ]
            if verdict["status"] == "unknown":
                self.assertIsNotNone(budget)
            elif verdict["status"] == "proved":
                self.assertFalse(possible)
            else:
                prior = tuple(map(tuple, verdict["actions"]))
                self.assertIn((prior, tuple(verdict["power"])), possible)
                admitted.append(event)
        self.assertEqual(tuple(map(tuple, cert["actions"])), prior)

    def test_incomplete_or_false_alternatives(self):
        case = json.loads(Path("data/conflict.json").read_text())
        table = CheckedOffer(case)
        answer = table.inspect(100, 100, alternatives=True)
        self.assertNotIn("schedule", answer)
        self.assertNotIn("alternatives_W", table.inspect(100, 100))
        self.assertEqual(answer["alternatives_W"], [[0, 100], [100, 0]])
        checker.verify_offer(case, answer)
        for bad in (
            None, [], [[0, 100]], [[100, 0]], [[100, 0], [0, 100]],
            [[99, 99]], [[0, 100], [0, 100]], [[0, True], [100, 0]],
            [[0, 100], [99, 0]], [[0, 100], [101, 0]],
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                checker.verify_offer(case, dict(answer, alternatives_W=bad))
        answer["alternatives_W"][0][1] = 0
        self.assertEqual(table.inspect(0, 100, alternatives=True)["alternatives_W"], [[0, 100]])

    def test_explicit_null_never_replans(self):
        case = json.loads(Path("data/conflict.json").read_text())
        supplied = json.loads("null")
        with patch("offer.frontier", side_effect=AssertionError("unexpected planning")):
            with self.assertRaisesRegex(ValueError, "frontier"):
                CheckedOffer(case, supplied)
            with self.assertRaisesRegex(ValueError, "frontier"):
                inspect_pair(case, 100, 100, certificate=supplied, alternatives=True)
        with patch("offer.frontier", wraps=frontier) as planner:
            fresh = CheckedOffer(case).inspect(100, 100)
            self.assertEqual(inspect_pair(case, 100, 100), fresh)
            self.assertEqual(planner.call_count, 2)
        result = subprocess.run(
            [sys.executable, "offer.py", "data/conflict.json", "100", "100"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout), fresh)

    def test_explicit_frontier_and_required_alternatives(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "decision.json"
            path.write_text("null")
            problem = "data/conflict.json"
            cmd = [sys.executable, "offer.py", problem, "100", "100", "--frontier", str(path)]
            invalid = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(invalid.returncode, 2)
            self.assertFalse(invalid.stdout)
            self.assertIn("Omit --frontier", invalid.stderr)
            case = json.loads(Path(problem).read_text())
            path.write_text(json.dumps(CheckedOffer(case).inspect(100, 100)))
            command = [sys.executable, "-I", "checker.py", problem, str(path), "--alternatives"]
            missing = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(missing.returncode, 2)
            self.assertIn("expected offer alternatives", missing.stderr)

    def test_published_table(self):
        case = json.loads(Path("data/mixed.json").read_text())
        saved = json.loads(Path("results/mixed_frontier.json").read_text())
        offer = CheckedOffer(case, saved)
        example = offer.inspect(210, 140, alternatives=True)
        checker.verify_offer(case, example, (210, 140))
        graphic = ET.parse("docs/alternatives.svg")
        for point, mark in zip(example["alternatives_W"], graphic.findall(".//{*}circle"), strict=True):
            x, y = point
            self.assertAlmostEqual(float(mark.get("cx")), 74 + 2.4*x)
            self.assertAlmostEqual(float(mark.get("cy")), 404 - 2*y)
            self.assertIn(f"({x}, {y})", [t.text for t in graphic.findall(".//{*}text")])
        # The operator's four plateaus, independent of the saved corner file.
        top = [145] * 54 + [122] * 120 + [80] * 22 + [0] * 20 + [None] * 45
        right = [215] + [195] * 80 + [173] * 42 + [53] * 23 + [None] * 115
        self.assertEqual(
            [x["watts"] for x in case["requests"]], [len(top) - 1, len(right) - 1]
        )
        for x, b in enumerate(top):
            for y, a in enumerate(right):
                answer = offer.inspect(x, y, alternatives=True)
                # Derive the right edge of each equal-height run on this row.
                right_edges = {}
                for first, cap in enumerate(top[:x+1]):
                    if cap is not None:
                        right_edges[min(cap, y)] = first
                self.assertEqual(
                    answer["alternatives_W"], [[a0, b0] for b0, a0 in right_edges.items()]
                )
                self.assertEqual(answer["max_second_at_first_W"], b)
                self.assertEqual(answer["max_first_at_second_W"], a)
                self.assertEqual(
                    answer["status"] == "accepted", b is not None and b >= y
                )


if __name__ == "__main__":
    unittest.main()
