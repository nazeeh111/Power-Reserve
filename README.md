# Power Reserve

Can a compute cluster take a second power cut and still finish every promised job? Power Reserve returns a slot-by-slot schedule, a checkable conflict, or an explicit refusal when its search budget runs out.

**Offline research software.** All public results are simulated. Physical validation is pending. There is no live scheduler, hardware actuation or market connection.

![A and B can each move one unit into the last hour. Both cuts together leave one slot for two required units.](docs/reserve.svg)

[Operator pilot](PILOT.md) · [Mathematical analysis](ANALYSIS.md) · [Workload and results](data/README.md) · [Meter protocol](docs/meter.md)

## Replay the conflict

Use Python 3.11 or later and a POSIX shell. The controller and checker use the Python standard library.

```sh
git clone https://github.com/nazeeh111/Power-Reserve.git
cd Power-Reserve
./replay.sh
```

A job needs two hours by the end of hour three. A requests 100 W less in the first hour. B requests 100 W less in the second. Each cut forces a pause. Both would leave only one working hour. The replay generates fresh schedules under `work/replay/`, checks them in separate Python processes and compares the outputs with the published fixtures.

| Trial | Simulated draw by hour | Work completed | Energy |
|---|---|---:|---:|
| Reference | 140, 140, 40 W | 2 of 2 | 320 Wh |
| [A only](results/schedule_A.json) | 40, 140, 140 W | 2 of 2 | 320 Wh |
| [B only](results/schedule_B.json) | 140, 40, 140 W | 2 of 2 | 320 Wh |
| [A then B](results/rolling.json) | 40, 140, 140 W | 2 of 2, B refused | 320 Wh |

Each singleton shifts 100 Wh to the last hour. The [interval obstruction](results/obstruction.json) proves both cuts cannot be served. The [virtual meter and work scores](results/meter_scores.json) distinguish meeting accepted obligations from serving every request.

### Check the published certificates independently

```sh
python3 -I checker.py results/single_A.json results/schedule_A.json --expect batch --decisions accepted
python3 -I checker.py results/single_B.json results/schedule_B.json --expect batch --decisions accepted
python3 -I checker.py data/conflict.json results/obstruction.json --expect obstruction
python3 -I checker.py data/conflict.json results/rolling.json --expect rolling --decisions accepted proved
```

The [checker](checker.py) needs only the original problem and certificate. It recomputes power, worker counts, setup, deadlines and degraded work. For impossibility it explores reachable states independently and checks each deletion from the conflict. Certificates must identify their evidence as `discrete model`. Meter provenance is checked separately. A failed check exits nonzero. Pin the intended scope with `--expect`. Use `--decisions` when checking a specific outcome.

### Run a schedule on simulated workers

```sh
python3 playback.py results/single_A.json results/schedule_A.json
python3 playback.py data/cutoff.json results/cutoff_exact.json
```

[Playback](playback.py) verifies the certificate, assigns numbered workers and emits a timed sequence of operations. An empty operation list means the pool idles. Consecutive work on a job keeps its worker. Restart slots charge power with zero progress. Use `--seconds` to set slot duration for a model calibrated at that duration. Playback never sends commands to a device.

## Explore a two-window offer

In the [mixed workload](data/mixed.json), four [maximal feasible pairs](results/mixed_frontier.json) and their witnesses describe all 68,121 integer pairs from 0 to 260 W on each axis. A lasts two hours. B follows for one hour.

| A, W | Maximum compatible B, W |
|---:|---:|
| 0–53 | 145 |
| 54–173 | 122 |
| 174–195 | 80 |
| 196–215 | 0 |
| 216–260 | A alone fails |

```sh
mkdir -p work
python3 offer.py data/mixed.json 173 117 --frontier results/mixed_frontier.json > work/yes.json
python3 -I checker.py data/mixed.json work/yes.json --expect offer --pair 173 117 --decisions accepted
python3 playback.py data/mixed.json work/yes.json

python3 offer.py data/mixed.json 174 117 --frontier results/mixed_frontier.json > work/no.json
python3 -I checker.py data/mixed.json work/no.json --expect offer --pair 174 117 --decisions proved
```

The first pair returns a schedule. The second proves a joint conflict. Increasing A by one watt reduces available B by 42 W. Zero removes that window. Requesting zero on both axes preserves the reference. A null maximum means that the fixed request alone is infeasible. Each maximum is bounded by the input box.

An offer treats both requests as one advance decision. A rejected pair has no schedule. For a sequence where earlier promises remain binding, use rolling admission. Pass `--pair` to the standalone checker to require the original query sizes as well as a valid result. An accepted offer works directly with playback or the [meter scorer](docs/meter.md).

Omit `--frontier` to build a table from scratch. For repeated queries, verify the saved table once and reuse it in Python.

```python
import json
from pathlib import Path
from offer import CheckedOffer

case = json.loads(Path("data/mixed.json").read_text())
table = json.loads(Path("results/mixed_frontier.json").read_text())
offer = CheckedOffer(case, table)
print(offer.inspect(173, 117)["status"])  # accepted
print(offer.inspect(174, 117)["core"])    # ['A', 'B']
```

With no saved table, call `CheckedOffer(case)` or omit `certificate` from
`inspect_pair` to build one. An explicit `None` (including JSON `null`) is
an invalid table. Both entry points reject it without starting a new search.

### Find a feasible compromise

In the mixed workload, **260 W and 260 W** exceed both standalone limits.
Both conditional maxima are null. Shrinking just one request cannot work.

The example below is a **joint conflict**. Each request fits alone.
At B = 140 W, A can reach 53 W. At A = 210 W, B can reach only zero.
Ask for all maximal pairs inside this smaller request box.

```sh
mkdir -p work
python3 offer.py data/mixed.json 210 140 --alternatives --frontier results/mixed_frontier.json > work/options.json
python3 -I checker.py data/mixed.json work/options.json --expect offer --pair 210 140 --decisions proved --alternatives
```

![Discrete simulation. Within the requested 210 and 140 watts, all feasible integer pairs lie on or below four steps with corners at 53 and 140, 173 and 122, 195 and 80, and 210 and zero.](docs/alternatives.svg)

Here `alternatives_W` is `[[53,140],[173,122],[195,80],[210,0]]`, ordered by the first window. Each choice keeps the original windows and reference. Zero removes that request. No other feasible pair in this box can improve one window without reducing the other. If the original pair works, the list contains only that pair. In Python call `offer.inspect(210, 140, alternatives=True)` on the verified table above.

**The original refusal stands.** Choose a pair explicitly and verify its new schedule before playback. For example, keeping 173 W and 122 W gives both windows positive relief.

```sh
python3 offer.py data/mixed.json 173 122 --frontier results/mixed_frontier.json > work/selected.json
python3 -I checker.py data/mixed.json work/selected.json --expect offer --pair 173 122 --decisions accepted
python3 playback.py data/mixed.json work/selected.json
```

The checker independently verifies any supplied list. Its `--alternatives` flag also requires the list to be present. If your saved frontier fails validation, recover the matching table or omit `--frontier` to recompute. These are simultaneous advance choices. Rolling commitments keep their executed prefix and prior promises.

## Admit your own sequence

Start with [the three-slot JSON input](data/conflict.json). Slots are equal-length intervals, numbered from zero, with an exclusive end. Each worker runs at most one job and each job uses at most one worker per slot. Power is the slot mean in integer watts. `idle` is charged once and `limit` covers the whole modeled pool.

- A job specifies a unique name, release `r`, deadline `d`, integer `work`, restart watts, degraded-unit `budget` and one or more modes `[units, watts, degraded_flag]`. Charge full power for the final partial batch. Each unit in a degraded mode uses one budget unit.
- Each action row is in job order. Positive commands select a one-based mode. Zero pauses. An interrupted unfinished job with positive restart cost needs a `-1` warm-up slot before resuming. Pausing after warm-up loses that warmth. Initial starts are free.
- Freeze `reference_actions` and `baseline` before admission. The checker replays the reference. Events impose a ceiling of baseline minus requested watts. Overlapping requests use the tighter absolute ceiling, with no additive credit for the same cut.

```sh
python3 reserve.py data/conflict.json
python3 reserve.py data/conflict.json --rolling
python3 reserve.py data/cutoff.json --rolling --budget 13
python3 reserve.py data/cutoff.json --rolling
```

Batch mode considers requests in priority order before execution. Rolling mode reveals requests chronologically at their start. `accepted` supplies a complete witness. `proved` gives a deletion-minimal conflict at the locked prefix and a separate advance diagnosis. A conflict need not have the fewest possible members. `unknown` preserves the previous schedule without a claim of impossibility. In the last two commands the second request moves from [unknown](results/cutoff_bounded.json) to [accepted](results/cutoff_exact.json) on identical history.

The general `initial_menu` contains nondominated schedules encountered from time zero. It covers any componentwise looser ceiling. A miss requires further search. [frontier.py](frontier.py) gives complete coverage for two preannounced windows. Heterogeneous search and independent proofs can be exponential. The optional node budget applies to proposal search only. For interchangeable parallel work, [the interval theorem and recovery profile](ANALYSIS.md) give a polynomial alternative.

## Reproduce the pilot

```sh
./reproduce.sh
```

This runs the first-response check, replay, tests, paired simulation, exact sensitivity and [independent audit](audit.py). Larger action ledgers are regenerated under `work/replay/results/`. The script compares their digests, the [paired table](results/paired.csv) and summaries with the published records. Run `./holdout.sh` for a second sample of 64 workloads. The [enumeration tests](test_offers.py) cover all 68,121 pairs in the table and compare 10,240 additional pair decisions with independent job placements. The [operator report](PILOT.md) explains refusals, uncertainty, rebound, quality and requalification after an upgrade.

To report a discrepancy, [open an issue](https://github.com/nazeeh111/Power-Reserve/issues) with the smallest synthetic input, command and Python version that reproduce it. Keep private traces and identifiers out of public issues. No separate software license is granted here.
