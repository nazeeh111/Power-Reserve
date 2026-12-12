import csv
import itertools
import json
import random
import unittest
from pathlib import Path

import analyze
import audit
import checker
import meter
import pilot
import playback
import reserve


class Tests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads(Path("data/conflict.json").read_text())

    def test_review(self):
        self.c["baseline"][-1] = 140
        with self.assertRaisesRegex(ValueError, "power mismatch"):
            reserve.decide(self.c)
        self.c["jobs"][0]["name"] = 1
        with self.assertRaisesRegex(ValueError, "job name"):
            reserve.decide(self.c)

    def test_obstruction(self):
        for rolling in (True, False):
            cert = reserve.decide(self.c, rolling=rolling)
            checker.verify(self.c, cert)
            self.assertEqual(cert["log"][1]["core"], ["B"] if rolling else ["A", "B"])
        cert["log"][1]["core"] = ["B"]
        cert["log"][1]["ceiling"] = [140, 40, 140]
        with self.assertRaisesRegex(ValueError, "false impossibility"):
            checker.verify(self.c, cert)

    def test_cutoff(self):
        cert = reserve.decide(self.c, budget=1)
        self.assertEqual([r["status"] for r in cert["log"]], ["unknown"] * 2)
        self.assertEqual(cert["power"], self.c["baseline"])
        checker.verify(self.c, cert)

    def test_tamper(self):
        cert = reserve.decide(self.c)
        cert["actions"].pop()
        with self.assertRaises(ValueError):
            checker.verify(self.c, cert)
        for plan in [
            {"actions": [[1], [1], [0]], "power": [140, 140, 40]},
            {"actions": [[0], [1], [0]], "power": [40, 140, 40]},
        ]:
            with self.assertRaises(ValueError):
                checker.execute(self.c, self.c["requests"][:1], plan)

    def test_restart_quality(self):
        j = self.c["jobs"][0]
        j.update(restart=45, modes=[[1, 100, 0], [1, 50, 1]])
        for actions in ([[1], [0], [1]], [[1], [2], [0]], [[1], [0], [-1]]):
            with self.assertRaises(ValueError):
                checker.execute(
                    self.c, [], {"actions": actions, "power": [140, 40, 140]}
                )
        self.c["slots"] = 4
        j["d"] = 4
        checker.execute(
            self.c, [], {"actions": [[1], [0], [-1], [1]], "power": [140, 40, 85, 140]}
        )

    def test_exhaustive_edf(self):
        # Enumerate all placements of each distinct quantum instead of using EDF.
        jobs = [(i, k, n) for i in range(3) for k in range(i + 1, 4) for n in (1, 2)]
        for pair in itertools.combinations_with_replacement(jobs, 2):
            windows = [range(r, d) for r, d, n in pair for _ in range(n)]
            for cap in itertools.product(range(3), repeat=3):
                possible = any(
                    all(a.count(t) <= cap[t] for t in range(3))
                    for a in itertools.product(*windows)
                )
                plan = reserve.edf(pair, cap)
                self.assertEqual(possible, isinstance(plan, list))
                if possible:
                    self.assertEqual(
                        [sum(col) for col in zip(*plan)], [j[2] for j in pair]
                    )
                    self.assertTrue(
                        all(sum(row) <= limit for row, limit in zip(plan, cap))
                    )

    def test_cross_solver(self):
        rng = random.Random(469)
        for _ in range(150):
            c = {
                "slots": 4,
                "limit": 150,
                "idle": 10,
                "workers": rng.choice([1, 2]),
                "jobs": [
                    pilot.job(
                        str(i),
                        rng.randint(1, 4),
                        rng.randint(2, 4),
                        [[1, 30, 1], [2, 80, 0]],
                        rng.choice([0, 45]),
                        rng.randint(0, 2),
                        rng.randrange(2),
                    )
                    for i in range(2)
                ],
                "baseline": [150] * 4,
            }
            es = [pilot.event(str(t), t, 1, rng.randint(1, 145)) for t in range(4)]
            status, plan = reserve.search(c, reserve.caps(c, es))
            self.assertEqual(status == "accepted", checker.reachable(c, es))
            self.assertEqual(status == "accepted", audit.oracle(c)(es))
            self.assertEqual(
                (status, plan), reserve.search(c, reserve.caps(c, es), prune=False)
            )
            if plan:
                prefix = [x[0] for x in plan[:2]]
                self.assertTrue(audit.oracle(c)(es, prefix))
            if plan:
                checker.execute(c, es, reserve.pack(plan))

    def test_battery(self):
        r = analyze.battery()
        words = [x["continuations"] for x in r.values()]
        self.assertEqual([w for w in words[0] if words[0][w] != words[1][w]], ["011"])

    def test_meter(self):
        with open("results/meter_A.csv") as f:
            rows = list(csv.DictReader(f))
        result = meter.score(rows, self.c, ["A"], 3600)
        self.assertEqual(result["delta_W"], [100, 0, -100])
        for bad in (
            rows[1:],
            rows + [rows[0]],
            rows[:-1] + [dict(rows[-1], boundary="facility")],
            rows[:-1] + [dict(rows[-1], mean_W="NaN")],
        ):
            with self.assertRaises(ValueError):
                meter.score(bad, self.c, ["A"], 3600)

    def test_no_future(self):
        c = json.loads(Path("data/mixed.json").read_text())
        for e in c["requests"]:
            e["watts"] = 100
        for budget in (None, 13):
            x = reserve.decide(c, budget, True)
            y = reserve.decide(dict(c, requests=c["requests"][:1]), budget, True)
            self.assertEqual(x["log"][0], y["log"][0])
            self.assertEqual(
                x["actions"][: c["requests"][1]["start"]],
                y["actions"][: c["requests"][1]["start"]],
            )
            checker.verify(c, x)

    def test_frontier(self):
        from frontier import frontier

        f = frontier(self.c)
        self.assertEqual([r["maximum"] for r in f["corners"]], [[0, 100], [100, 0]])
        checker.verify_frontier(self.c, f)
        f["corners"].pop()
        with self.assertRaisesRegex(ValueError, "missing axis"):
            checker.verify_frontier(self.c, f)

    def test_offer(self):
        from offer import CheckedOffer, inspect_pair

        c = json.loads(Path("data/mixed.json").read_text())
        table = CheckedOffer(
            c, json.loads(Path("results/mixed_frontier.json").read_text())
        )
        yes = table.inspect(173, 117)
        self.assertEqual(yes["max_second_at_first_W"], 122)
        self.assertEqual(yes["status"], "accepted")
        checker.execute(
            c,
            [dict(e, watts=w) for e, w in zip(c["requests"], [173, 117])],
            yes["schedule"],
        )
        no = table.inspect(174, 117)
        self.assertEqual(no["reason"], "joint conflict")
        self.assertEqual(no["max_second_at_first_W"], 80)
        self.assertEqual(no["max_first_at_second_W"], 173)
        self.assertIsNone(table.inspect(216, 0)["max_second_at_first_W"])
        self.assertEqual(inspect_pair(self.c, 0, 100)["status"], "accepted")
        with self.assertRaises(ValueError):
            inspect_pair(self.c, 101, 0)

    def test_offer_round_trip(self):
        from offer import CheckedOffer

        cert = json.loads(Path("results/small_frontier.json").read_text())
        table = CheckedOffer(self.c, cert)
        cert["corners"].clear()
        for pair, ids in [((0, 0), []), ((100, 0), ["A"]), ((0, 100), ["B"])]:
            answer = table.inspect(*pair)
            checker.verify(self.c, answer, "offer", ["accepted"], pair)
            run = playback.playback(self.c, answer)
            self.assertEqual(list(run["admissions"]), ids)
            self.assertEqual(run["useful_units"], 2)
            self.assertEqual(run["energy_Wh"], 320)
            if not ids:
                self.assertEqual(
                    answer["schedule"]["actions"], self.c["reference_actions"]
                )
            else:
                label = ids[0]
                report = meter.reconcile(
                    meter.csv_rows(f"results/meter_{label}.csv"),
                    meter.csv_rows(f"results/work_{label}.csv"),
                    self.c,
                    answer,
                    3600,
                )
                self.assertTrue(report["all_requests_served"])
                self.assertEqual(report["accepted"], ids)
            answer["schedule"]["power"][0] = 999
            with self.assertRaises(ValueError):
                checker.verify_offer(self.c, answer)
            checker.verify_offer(self.c, table.inspect(*pair))
        with self.assertRaises(ValueError):
            CheckedOffer(self.c, cert)

    def test_meter_control_only(self):
        from offer import CheckedOffer

        def same_run(path):
            control = [r for r in meter.csv_rows(path) if r["run"] == "control"]
            return control + [dict(r, run="response") for r in control]

        answer = CheckedOffer(self.c).inspect(0, 0)
        power = same_run("results/meter_A.csv")
        ledger = same_run("results/work_A.csv")
        result = meter.reconcile(power, ledger, self.c, answer, 3600)
        self.assertTrue(result["obligations_met"])
        self.assertEqual(result["delta_W"], [0, 0, 0])
        self.assertEqual(result["control_Wh"], result["response_Wh"])
        for k in ("accepted", "rejected", "credit_W", "minimum_slot_relief_W"):
            self.assertFalse(result[k])
        for k in ("all_requests_served", "rebound_W", "rebound_Wh", "recovery_s"):
            self.assertIsNone(result[k])
        with self.assertRaises(ValueError):
            meter.reconcile(power[:-1], ledger, self.c, answer, 3600)
        power[-1]["mean_W"] = 141
        bad = meter.reconcile(power, ledger, self.c, answer, 3600)
        self.assertFalse(bad["obligations_met"])
        # One 15-minute excursion changes the slot mean to 65.25 W.
        self.assertEqual(bad["over_limit_slots"]["response"], [])
        self.assertEqual(bad["model_difference_slots"]["response"], [2])
        for row in power[-4:]:
            row["mean_W"] = 141
        bad = meter.reconcile(power, ledger, self.c, answer, 3600)
        self.assertEqual(bad["over_limit_slots"]["response"], [2])
        power = same_run("results/meter_A.csv")
        ledger[-2]["units"] = 0
        bad = meter.reconcile(power, ledger, self.c, answer, 3600)
        self.assertFalse(bad["obligations_met"])
        self.assertEqual(bad["response_work"]["unfinished"], 1)

    def test_offer_coverage_and_core(self):
        from offer import CheckedOffer

        for event in self.c["requests"]:
            event["watts"] = 101
        table = CheckedOffer(self.c)
        for x, y in itertools.product((0, 1, 99, 100, 101), repeat=2):
            answer = table.inspect(x, y)
            checker.verify(self.c, answer, "offer", expected_pair=(x, y))
            self.assertEqual(
                answer["status"] == "accepted", max(x, y) <= 100 and min(x, y) == 0
            )
        rejected = table.inspect(101, 1)
        self.assertEqual(rejected["core"], ["A"])
        with self.assertRaisesRegex(ValueError, "bad offer core"):
            checker.verify_offer(self.c, dict(rejected, core=["B"]))
        with self.assertRaisesRegex(ValueError, "no schedule"):
            playback.playback(self.c, rejected)

    def test_discrete_evidence(self):
        from offer import CheckedOffer

        for name, verify in (
            ("rolling", checker.verify),
            ("conflict", checker.verify),
            ("small_frontier", checker.verify_frontier),
            ("obstruction", checker.verify_obstruction),
        ):
            cert = json.loads(Path(f"results/{name}.json").read_text())
            verify(self.c, cert)
            for evidence in ("measured", None):
                with self.assertRaisesRegex(ValueError, "evidence"):
                    verify(self.c, dict(cert, evidence=evidence))
        case = CheckedOffer(self.c).inspect(1, 0)
        with self.assertRaisesRegex(ValueError, "evidence"):
            checker.verify_offer(self.c, dict(case, evidence="measured"))
        for bad in ((True, False), (1.0, 0), (1, 0.0), ("1", 0)):
            with self.assertRaisesRegex(ValueError, "unexpected pair"):
                checker.verify_offer(self.c, case, bad)

    def test_offer_tampering(self):
        from offer import CheckedOffer

        table = CheckedOffer(self.c)
        no = table.inspect(100, 100)
        for replacement in (
            {"core": ["B"]},
            {"status": "accepted"},
            {"max_second_at_first_W": 1},
            {"max_first_at_second_W": None},
            {"max_first_at_second_W": True},
            {"reason": "standalone"},
        ):
            with self.assertRaises(ValueError):
                checker.verify_offer(self.c, dict(no, **replacement))
        yes = table.inspect(100, 0)
        with self.assertRaisesRegex(ValueError, "understated limit"):
            checker.verify_offer(self.c, dict(yes, max_first_at_second_W=99))
        with self.assertRaisesRegex(ValueError, "unexpected pair"):
            checker.verify_offer(self.c, yes, (0, 100))

    def test_quantum_iterators_and_deficits(self):
        jobs = [(0, 1, 2), (1, 3, 1)]
        self.assertEqual(
            reserve.edf(iter(jobs), iter([1, 0, 1])),
            {"interval": [0, 1], "need": 2, "available": 1},
        )
        self.assertEqual(
            reserve.intervals(iter(jobs), 3),
            [(0, 1, 2), (0, 2, 2), (0, 3, 3), (1, 3, 1)],
        )
        k = 10080
        self.assertEqual(
            reserve.recovery_profile(
                ((i, i + 1, 1) for i in range(k)), itertools.repeat(1, k)
            ),
            tuple(range(1, k + 1)),
        )
        with self.assertRaises(ValueError):
            reserve.intervals([(0, 4, 1)], 3)
        with self.assertRaises(ValueError):
            reserve.edf([(0, 2, 1)], [True, 1])

    def test_quantum_certificate_counts(self):
        rng = random.Random(201)
        for _ in range(500):
            h = rng.randrange(1, 10)
            windows = [(i, k) for i in range(h) for k in range(i + 1, h + 1)]
            jobs = [
                (*rng.choice(windows), rng.randrange(5))
                for _ in range(rng.randrange(12))
            ]
            capacity = [rng.randrange(5) for _ in range(h)]
            needed = {
                (i, k): sum(n for r, d, n in jobs if i <= r and d <= k)
                for i, k in windows
            }
            self.assertEqual(
                reserve.intervals(jobs, h),
                [(i, k, v) for (i, k), v in needed.items() if v],
            )
            plan = reserve.edf(iter(jobs), iter(capacity))
            bad = {key for key, n in needed.items() if n > sum(capacity[slice(*key)])}
            self.assertEqual(isinstance(plan, dict), bool(bad))
            if bad:
                key = tuple(plan["interval"])
                self.assertIn(key, bad)
                self.assertEqual(
                    (plan["need"], plan["available"]),
                    (needed[key], sum(capacity[slice(*key)])),
                )
            else:
                self.assertEqual(len(plan), h)
                for i, (r, d, n) in enumerate(jobs):
                    self.assertEqual(sum(row[i] for row in plan[r:d]), n)
                    self.assertEqual(sum(row[i] for row in plan), n)
                self.assertTrue(
                    all(sum(row) <= cap for row, cap in zip(plan, capacity))
                )

    def test_mode(self):
        with self.assertRaisesRegex(ValueError, "unexpected mode"):
            checker.verify(self.c, reserve.decide(self.c), expected_mode="rolling")

    def test_duplicate_events_in_meter(self):
        with open("results/meter_A.csv") as f:
            rows = list(csv.DictReader(f))
        self.c["requests"][1]["id"] = "A"
        with self.assertRaisesRegex(ValueError, "event id"):
            meter.score(rows, self.c, ["A"], 3600)

    def test_overlap(self):
        self.c["requests"][1].update(start=0, end=1, watts=60)
        result = reserve.decide(self.c, rolling=True)
        checker.verify(self.c, result)
        self.assertEqual([r["status"] for r in result["log"]], ["accepted"] * 2)

    def test_menu(self):
        cert = json.loads(Path("results/example.json").read_text())
        for mask in itertools.product([40, 140], repeat=3):
            possible = any(
                all(w <= m for w, m in zip(p["power"], mask)) for p in cert["minimal"]
            )
            self.assertEqual(possible, mask.count(140) >= 2)

    def test_explanation(self):
        r = reserve.decide(self.c, rolling=True)
        self.assertEqual(r["log"][1]["advance_core"], ["A", "B"])
        r["log"][1]["advance_core"] = []
        with self.assertRaisesRegex(ValueError, "prefix attribution"):
            checker.verify(self.c, r)
        # With a delayed reference it is execution alone that prevents B.
        self.c.update(
            reference_actions=[[0], [1], [1]],
            baseline=[40, 140, 140],
            requests=self.c["requests"][1:],
        )
        r = reserve.decide(self.c, rolling=True)
        checker.verify(self.c, r)
        self.assertEqual(r["log"][0]["cause"], "executed prefix")
        self.assertEqual(reserve.decide(self.c)["log"][0]["status"], "accepted")
        self.c["requests"][0]["watts"] = 101
        r = reserve.decide(self.c, rolling=True)
        checker.verify(self.c, r)
        self.assertEqual(r["log"][0]["cause"], "standalone")

    def test_redundant_promise(self):
        a, b = self.c["requests"]
        self.c["requests"] = [dict(a, id="weak", watts=50), a, b]
        r = reserve.decide(self.c)
        self.assertEqual(r["log"][-1]["core"], ["A", "B"])
        checker.verify(self.c, r)
        r["log"][-1]["core"].insert(0, "weak")
        with self.assertRaisesRegex(ValueError, "redundant core"):
            checker.verify(self.c, r)

    def test_rewritten_history(self):
        self.c["requests"] = self.c["requests"][1:]
        r = reserve.decide(self.c, rolling=True)
        r["log"][0]["actions"][0] = [0]
        with self.assertRaisesRegex(ValueError, "rewritten prefix"):
            checker.verify(self.c, r)

    def test_interval_and_menu_corruption(self):
        proof = json.loads(Path("results/obstruction.json").read_text())
        checker.verify_obstruction(self.c, proof)
        with self.assertRaises(ValueError):
            checker.verify_obstruction(self.c, dict(proof, available=0))
        c = reserve.decide(self.c)
        c["initial_menu"].pop()
        with self.assertRaisesRegex(ValueError, "incorrect menu"):
            checker.verify(self.c, c)

    def test_all_small_pairs(self):
        from frontier import frontier

        self.c.update(limit=43, baseline=[43, 43, 40])
        self.c["jobs"][0]["modes"] = [[1, 3, 0], [1, 2, 1]]
        self.c["jobs"][0]["budget"] = 1
        for e in self.c["requests"]:
            e["watts"] = 4
        for offset in (0, 1):
            self.c["requests"][1].update(start=offset, end=offset + 1)
            f = frontier(self.c)
            checker.verify_frontier(self.c, f)
            for x, y in itertools.product(range(5), repeat=2):
                admitted = any(
                    r["maximum"][0] >= x and r["maximum"][1] >= y for r in f["corners"]
                )
                es = [dict(e, watts=w) for e, w in zip(self.c["requests"], [x, y]) if w]
                self.assertEqual(admitted, checker.reachable(self.c, es))

    def test_worker_limited_queue(self):
        n = 32
        jobs = [pilot.job(f"j{i}", 1, n + 1, [[1, 100, 0]]) for i in range(n)]
        actions = [[int(t == i) for i in range(n)] for t in range(n + 1)]
        c = dict(
            self.c,
            slots=n + 1,
            jobs=jobs,
            reference_actions=actions,
            baseline=[140] * n + [40],
            requests=[pilot.event("A", 0, 1, 100)],
        )
        choices = reserve.moves(c, 0, reserve.initial(c), c["limit"])
        self.assertEqual(len(choices), n + 1)
        self.assertEqual(len(list(checker._rows([[0, 1]] * n, 1))), n + 1)
        answer = reserve.decide(c, budget=n + 2)
        checker.verify(c, answer, "batch", ["accepted"])
        self.assertEqual(answer["power"], [40] + [140] * n)
        self.assertEqual(reserve.decide(c, budget=0)["power"], c["baseline"])
        with self.assertRaises(ValueError):
            reserve.interpret(c, [[1] * n])

    def test_worker_choices_match_cartesian_filter(self):
        for workers in range(1, 5):
            for lengths in itertools.product((1, 2, 3), repeat=4):
                options = [list(range(n)) for n in lengths]
                reference = {
                    row
                    for row in itertools.product(*options)
                    if sum(x != 0 for x in row) <= workers
                }
                self.assertEqual(set(checker._rows(options, workers)), reference)
                self.assertEqual(
                    {tuple(row) for row in reserve._worker_rows(options, workers)},
                    reference,
                )

    def test_minimum_state(self):
        for maximum in ((1, 1, 1), (0, 2, 1), (2, 2, 1)):
            for future in ([], [(1, 3, 1)], [(1, 2, 1), (2, 3, 1)]):
                for counts in itertools.product(range(3), repeat=3):
                    jobs = [(0, k + 1, n) for k, n in enumerate(counts)] + future
                    feasible = [
                        x
                        for x in itertools.product(*(range(c + 1) for c in maximum))
                        if isinstance(reserve.edf(jobs, x), list)
                    ]
                    expected = (
                        None
                        if not feasible
                        else tuple(
                            min(sum(x[:k]) for x in feasible) for k in range(1, 4)
                        )
                    )
                    self.assertEqual(reserve.recovery_profile(jobs, maximum), expected)

    def test_playback(self):
        for label in "AB":
            c = json.loads(Path(f"results/single_{label}.json").read_text())
            cert = json.loads(Path(f"results/schedule_{label}.json").read_text())
            run = playback.playback(c, cert, 900)
            self.assertEqual(run["energy_Wh"], 80)
            self.assertEqual(run["useful_units"], 2)
            self.assertEqual(
                run["timeline"][0 if label == "A" else 1]["operations"], []
            )
            self.assertEqual(run["timeline"][-1]["end_s"], 2700)
        mixed = json.loads(Path("data/mixed.json").read_text())
        run = playback.playback(mixed, reserve.decide(mixed, budget=0))
        last = {}
        restarts = 0
        for slot in run["timeline"]:
            ops = slot["operations"]
            self.assertEqual(len({op["worker"] for op in ops}), len(ops))
            for op in ops:
                if op["job"] in last:
                    self.assertEqual(op["worker"], last[op["job"]])
                if op["kind"] == "restart":
                    self.assertEqual(op["units"], 0)
                    restarts += 1
            last = {op["job"]: op["worker"] for op in ops}
        self.assertGreater(restarts, 0)
        with self.assertRaises(ValueError):
            playback.playback(self.c, reserve.decide(self.c), 0)

    def test_failure_class(self):
        bad = [(0, 1, 2)]
        self.assertIsNone(reserve.recovery_profile(bad, (1, 1, 1, 1)))
        self.assertFalse(
            any(
                isinstance(reserve.edf(bad, word), list)
                for word in itertools.product(range(2), repeat=4)
            )
        )
        for result in analyze.quotients():
            self.assertEqual(
                result["bits"] + 1, result["distinct_predictions"].bit_length()
            )

    def test_repeated_request_recovery(self):
        jobs = [(1, 3, 1), (0, 4, 1), (2, 5, 1), (3, 6, 1)]
        baseline = reserve.edf(jobs, [1] * 6)
        self.assertEqual([sum(s) for s in baseline], [1, 1, 1, 1, 0, 0])
        for cut, expected in [(0, 2), (1, 3)]:
            eligible = []
            for t in (2, 3):
                self.assertEqual(sum(baseline[t]), 1)
                service = [int(i not in (cut, t)) for i in range(6)]
                if isinstance(reserve.edf(jobs, service), list):
                    eligible.append(t)
            self.assertEqual(min(eligible), expected)

    def test_reachable_warmth_and_quality(self):
        c = dict(
            self.c,
            slots=4,
            limit=160,
            jobs=[pilot.job("train", 2, 4, [[1, 80, 0]], restart=120)],
            reference_actions=[[1], [0], [-1], [1]],
            baseline=[120, 40, 160, 120],
            requests=[pilot.event("second", 2, 1, 40)],
        )
        checker.validate(c)
        self.assertFalse(checker.reachable(c, c["requests"], [[1], [0]]))
        self.assertTrue(checker.reachable(c, c["requests"], [[0], [1]]))
        q = dict(
            self.c,
            slots=2,
            workers=2,
            limit=190,
            baseline=[190, 140],
            jobs=[
                pilot.job("serve", 2, 2, [[1, 50, 1], [1, 100, 0]], budget=1),
                pilot.job("helper", 1, 1, [[1, 50, 0], [1, 100, 0]]),
            ],
            reference_actions=[[2, 1], [2, 0]],
            requests=[pilot.event("second", 1, 1, 50)],
        )
        checker.validate(q)
        self.assertTrue(checker.reachable(q, q["requests"], [[2, 1]]))
        self.assertFalse(checker.reachable(q, q["requests"], [[1, 2]]))

    def test_hot_and_quality_information(self):
        self.c["jobs"][0].update(restart=10, modes=[[1, 100, 0], [1, 50, 1]], budget=1)

        def status(budget, hot):
            return reserve.search(self.c, [140, 140, 90], 2, ((1, budget, hot),))[0]

        self.assertEqual(status(1, True), "accepted")
        self.assertEqual(status(1, False), "proved")
        self.assertEqual(status(0, True), "proved")

    def test_meter_ledger(self):
        rows = meter.csv_rows("results/meter_AB.csv")
        ledger = meter.csv_rows("results/work_AB.csv")
        r = reserve.decide(self.c, rolling=True)

        def score(data=rows, entries=ledger):
            return meter.reconcile(data, entries, self.c, r, 3600)

        v = score()
        self.assertTrue(v["obligations_met"])
        self.assertEqual(v["rejected"], ["B"])
        self.assertEqual(v["credit_W"], {"A": 100, "B": 0})
        self.assertEqual(v["recovery_s"], 3600)
        for entries in (
            ledger[:-1],
            ledger + [ledger[-1]],
            ledger + [dict(ledger[-1], start_s=10800)],
            ledger[:-1] + [dict(ledger[-1], pair="A")],
        ):
            with self.assertRaises(ValueError):
                score(entries=entries)
        for field, value in (("units", 0), ("degraded", 1)):
            bad = score(entries=ledger[:-1] + [dict(ledger[-1], **{field: value})])
            self.assertFalse(bad["obligations_met"])
            self.assertEqual(bad["response_work"]["missed_jobs"], 1)
            if field == "units":
                self.assertEqual(bad["response_work"]["unfinished"], 1)
                self.assertIsNone(bad["recovery_s"])
        miss = score(data=rows[:12] + [dict(rows[12], mean_W="40.001")] + rows[13:])
        self.assertEqual(miss["short"], ["A"])
        self.assertFalse(miss["obligations_met"])

    def test_meter_integrals(self):
        rows = meter.csv_rows("results/meter_A.csv")
        split = [
            dict(rows[0], duration_s=300, mean_W=120),
            dict(rows[0], start_s=300, duration_s=600, mean_W=150),
        ]
        report = meter.score(split + rows[1:], self.c, ["A"], 3600)
        self.assertEqual(report["control_Wh"], 320)
        self.assertFalse(report["work_checked"])
        for changed in (
            {"duration_s": 3601},
            {"start_s": "0.1"},
            {"mean_W": "inf"},
            {"source": "measured"},
            {"pair": ""},
        ):
            with self.assertRaises(ValueError):
                meter.score([dict(rows[0], **changed)] + rows[1:], self.c, ["A"], 3600)

    def test_simulated_witness(self):
        cert = reserve.decide(self.c, rolling=True)
        rows = meter.csv_rows("results/meter_AB.csv")
        ledger = meter.csv_rows("results/work_AB.csv")
        res = meter.reconcile(rows, ledger, self.c, cert, 3600)
        self.assertTrue(res["obligations_met"])
        self.assertFalse(res["all_requests_served"])
        for draw in ("40", "141"):
            bad = [
                dict(row, mean_W=draw)
                if row["run"] == "response" and int(row["start_s"]) >= 7200
                else row
                for row in rows
            ]
            score = meter.reconcile(bad, ledger, self.c, cert, 3600)
            self.assertEqual(score["model_difference_slots"]["response"], [2])
            self.assertFalse(score["obligations_met"])
        cert["log"][1] = {"status": "unknown", "id": "B"}
        checker.verify(self.c, cert)
        with self.assertRaisesRegex(ValueError, "unexpected decisions"):
            checker.verify(self.c, cert, "rolling", ["accepted", "proved"])

    def test_unreported_low_mode(self):
        c = json.loads(Path("results/single_A.json").read_text())
        cert = json.loads(Path("results/schedule_A.json").read_text())
        c["jobs"][0].update(work=3, budget=1, modes=[[2, 100, 0], [2, 100, 1]])
        c.update(reference_actions=[[1], [2], [0]])
        for r in (cert, cert["log"][0], cert["initial_menu"][1]):
            r.update(actions=[[0], [1], [2]])
        cert["initial_menu"][0]["actions"] = c["reference_actions"]
        rows = meter.csv_rows("results/meter_A.csv")
        ledger = meter.csv_rows("results/work_A.csv")
        for row, a, n, d in zip(
            ledger, [1, 2, 0, 0, 1, 2], [2, 1, 0, 0, 1, 2], [0, 1, 0, 0, 0, 1]
        ):
            row.update(command=a, units=n, degraded=d)
        report = meter.reconcile(rows, ledger, c, cert, 3600)
        self.assertFalse(report["obligations_met"])
        self.assertEqual(report["response_work"]["quality_misses"], ["train"])
        self.assertEqual(report["response_work"]["degraded_units"], 2)

    def test_unknown_retains_commitment(self):
        a, b = self.c["requests"]
        r = reserve.decide(self.c, budget=0)
        self.assertTrue(all(e["status"] == "unknown" for e in r["log"]))
        checker.verify(self.c, r)
        with self.assertRaises(ValueError):
            reserve.decide(self.c, budget=-1)
        with self.assertRaisesRegex(ValueError, "chronological"):
            reserve.decide(dict(self.c, requests=[b, a]), rolling=True)


if __name__ == "__main__":
    unittest.main()
