# Reproducible inputs

All public case inputs, command schedules, meter fixtures and pilot scores are synthetic. The generator uses integer job quanta and mode watts chosen for small exact comparisons. No machine, private trace, third-party dataset or external account is required.

- [conflict.json](conflict.json) is the constructed one-worker obstruction. A and B refer to the same three-hour control.
- [mixed.json](mixed.json) uses the first development workload from seed 6301, with both offer axes extended to 260 W. The output of [frontier.py](../frontier.py) covers all integer magnitudes in that box.
- [cutoff.json](cutoff.json) is the stress variant of public simulation block 97. The two [bounded](../results/cutoff_bounded.json) and [exact](../results/cutoff_exact.json) rolling plans are conditioned on the same visible history and possible arrival.

The [pilot generator](../pilot.py) uses independent random streams for workload blocks, order and resampling. Each block starts from the string seed `power-reserve/{seed}/{block}`. [The design](../docs/design.md) gives the timing, size and exclusion rules. The [first snapshot](../results/first.json) records one input and the first bounded decision before the next event is revealed.

[paired.csv](../results/paired.csv) has one row per workload and timing. Columns through `unfinished` describe the workload and the bounded Reserve response. Empty `audit_A` or `audit_B` denotes an acceptance. Other values are retrospective diagnoses on that exact prefix. Each `*_both` field records a comparator's success on the same two requests. The remaining flags give advance feasibility after changing one constraint at a time. `realized` uses knowledge of the actual burst, `robust` protects against both possibilities, and `battery` records an optimistic energy screen.

The full run regenerates the following larger ledgers in `work/replay/results/`. Their SHA-256 digests are in [summary.json](../results/summary.json) and [analysis.json](../results/analysis.json).

| Ledger | Contents |
|---|---|
| `blocks.jsonl` | All problems, frozen controls, arrivals, timing margins and randomized orders |
| `trials.jsonl` | Per-arm decisions, robust witnesses, realized actions and power, quality, energy, rebound and recovery |
| `excluded.jsonl` | Workloads that failed before an event could be offered |
| `sensitivity.json` | Every exact relaxation and battery screen |

To generate additional hidden cases without touching the recorded pilot, run `python3 pilot.py --out work/fresh --seed 625083 --count 64`. This creates a new simulation and summary. A new seed changes the workload sample. No result from that command is part of the primary comparison.
