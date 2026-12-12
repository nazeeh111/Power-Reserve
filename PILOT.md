# Power Reserve operator pilot

**Synthetic simulation. Physical validation pending at every boundary.** No authorized metered test machine was identified. These results support offline admission research only. Production scheduling and market dispatch are out of scope.

## Operating decision

Check the whole outstanding schedule before committing another cut. If the bounded controller declines with `unknown`, keep the earlier plan. On small cases, try the exact solver before the response deadline, holding past actions fixed. Only a verified witness permits acceptance. Check the recovery tail for power headroom even when the job deadlines are safe.

The bounded controller served both requests in **70 of 159** random sequences and **37 of 159** adverse ones. The queue policy served 49 and 26. This additional flexibility has a cost. Mean peak rebound after the last request rose from 73.9 to 93.5 W under random timing and from 46.7 to 63.2 W under stress. Reserve reached 237 W of rebound in both strata. No energy-saving objective was used.

[Per-sequence table](results/paired.csv) · [Aggregate metrics and uncertainty](results/summary.json) · [Design](docs/design.md) · [First response](results/first.json) · [Exact sensitivity](results/analysis.json)

## What a refusal looks like

The [small replay](ANALYSIS.md) proves a genuine two-event conflict. It also shows that a shift of 100 W for one hour can save zero energy. The rolling test accepts A, refuses B, finishes both work units and reports `obligations_met=true` and `all_requests_served=false`. Both dispositions matter.

In [stress case 97](data/cutoff.json), A asks for 149 W over slots 0 and 1. B asks for 121 W in slot 3. The [13-state search](results/cutoff_bounded.json) stops at B. Its retained schedule draws 320 W against a reference of 195 W in that slot. B gets zero credit and signed relief of **−125 W**. The [exact retry](results/cutoff_exact.json) preserves the first three executed rows and draws 60 W in slot 3, providing 135 W of relief. Both plans protect against the possible burst. In this sampled run the burst was absent, so its later commands were removed.

## Paired comparisons

Each row covers 159 eight-hour sequences and 318 requests. “Both” counts sequences with both commitments served and all promised work complete. B counts accepted second requests. Signed W is the mean of each event's minimum slot relief, including refusals. Credit W limits that relief to requested watts and assigns zero to refusals. The Wh column gives whole-run energy. Peak W and tail Wh count positive excess above the paired control **after the last requested window**, including when that request was refused. Recovery is the number of hours after that window until every job has caught up with its control progress and stays caught up through the stop. Rebound during a refused event appears in signed relief and whole-run energy.

### Random second onset

| Policy | Yes | No | Both | B | Signed W | Credit W | Wh | Peak W | Tail Wh | Recovery h |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Static cap | 137 | 181 | 25 | 32 | 56.2 | 44.6 | 1795.5 | 76.2 | 133.6 | 2.64 |
| Queue | 180 | 138 | 49 | 55 | 60.9 | 59.4 | 1780.2 | 73.9 | 127.8 | 2.08 |
| Throughput | 62 | 256 | 4 | 39 | 20.9 | 19.2 | 1820.4 | 37.6 | 62.3 | 1.39 |
| Proportional | 157 | 161 | 36 | 46 | 55.1 | 54.0 | 1805.1 | 79.7 | 139.9 | 2.88 |
| PFI | 137 | 181 | 23 | 39 | 42.7 | 45.3 | 1835.0 | 77.3 | 139.7 | 3.08 |
| **Reserve** | **218** | **100** | **70** | **73** | **76.0** | **72.9** | **1773.4** | **93.5** | **172.1** | **2.65** |
| Exact online | 235 | 83 | 79 | 79 | 83.1 | 78.9 | 1769.0 | 102.0 | 194.5 | 2.93 |
| Exact advance | 240 | 78 | 84 | 84 | 85.3 | 80.4 | 1770.8 | 104.2 | 201.0 | 3.01 |

### Adversarial second onset

| Policy | Yes | No | Both | B | Signed W | Credit W | Wh | Peak W | Tail Wh | Recovery h |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Static cap | 112 | 206 | 5 | 7 | 30.3 | 37.5 | 1794.0 | 49.4 | 70.9 | 1.91 |
| Queue | 155 | 163 | 26 | 30 | 39.0 | 48.8 | 1775.1 | 46.7 | 73.7 | 1.41 |
| Throughput | 41 | 277 | 1 | 18 | 6.9 | 10.9 | 1821.6 | 22.0 | 30.6 | 0.86 |
| Proportional | 122 | 196 | 10 | 11 | 29.2 | 42.0 | 1802.1 | 50.2 | 72.3 | 1.99 |
| PFI | 106 | 212 | 5 | 8 | 19.0 | 34.3 | 1833.6 | 53.7 | 78.8 | 2.22 |
| **Reserve** | **183** | **135** | **37** | **38** | **47.4** | **59.0** | **1767.1** | **63.2** | **102.6** | **1.80** |
| Exact online | 194 | 124 | 38 | 38 | 48.1 | 63.1 | 1762.8 | 68.3 | 111.4 | 1.94 |
| Exact advance | 198 | 120 | 42 | 42 | 50.0 | 64.0 | 1763.4 | 70.0 | 115.4 | 2.01 |

The control used 1818.8 Wh on average. All ten arms completed the same mean 19.57 useful units. Across 3,180 schedules there were zero missed jobs, budget violations, unfinished units or short accepted events. Every simulated admission required a complete legal schedule. These counts measure that screening in a deterministic model. They provide no estimate of physical reliability or inference accuracy. Reserve used 0.748 and 0.736 degraded units per sequence on average against 0.698 for control.

Requests averaged 110.5 W. Among accepted events, Reserve's average minimum relief was 136.1 and 131.6 W. Among refusals those means were −55.2 and −66.7 W. Longest recovery was six and five hours. Smaller average recovery can result from refusing more work shifts.

**Paired differences.** Reserve gained 13.21 percentage points over Queue under random timing and 6.92 points under stress. It won 21 and 11 blocks respectively and lost none. Descriptive 95% percentile bootstrap intervals are [8.18, 18.24] and [3.14, 11.32] percentage points. Exact online gained 5.66 [2.52, 9.43] and 0.63 [0, 1.89] points over Reserve. The stress comparison with exact online has just one discordant block. We resampled whole paired workloads 2,000 times in each timing stratum, retaining ties. These are descriptive intervals for this generator. The timing variants share workloads and are never pooled.

## Conservatism

Each refusal was checked offline on the exact history faced by the policy. Earlier decisions can change the denominator of feasible requests.

| Reserve disposition | Random | Stress |
|---|---:|---:|
| Accepted | 218 | 183 |
| Proved impossible on its own | 54 | 102 |
| Proved incompatible with an earlier cap | 10 | 11 |
| Proved impossible only after execution | 4 | 5 |
| Unknown, independently found feasible | 22 | 12 |
| Unknown, independently found infeasible | 10 | 5 |
| **All requests** | **318** | **318** |

Reserve lost **22/240 (9.2%)** and **12/195 (6.2%)** of feasible proposals on its own histories. A later finding never changes an `unknown` admission into a proved refusal in the log.

### Which constraints change the answer?

Holding the caps and reference fixed, count feasible pairs with advance knowledge of both requests. Each change is applied separately.

| Model | Random | Stress |
|---|---:|---:|
| All constraints, burst possible | 84 | 42 |
| Know the realized arrival in advance | 90 | 45 |
| Remove restart power and latency | 105 | 59 |
| Allow unlimited degraded units | 91 | 45 |
| Relax all deadlines to horizon end | 116 | 70 |
| Single energy balance plus idle floor | 126 | 91 |

Protecting the possible arrival cost 6/90 and 3/45 realized feasible pairs. Removing other constraints gives optimistic estimates. Their effects overlap. The energy-only screen checks the total available dynamic energy against the minimum isolated energy for each job, ignoring timing, restart and quality. It admitted 42 and 49 impossible pairs in the comparison. It is excluded from admission. The [recovery proof](ANALYSIS.md) gives an exact replacement for uniform, parallel work.

## Experimental controls and limits

- The [generator](pilot.py) drew 160 fresh cases using seed 431902. [Case 105](results/excluded.jsonl) was independently infeasible before admission. No offered request was removed. There were 82 arrivals among the 159 eligible cases. A separate seed, 6301, supplied the mixed demonstration. Slot means and rates are deliberately synthetic. The nominal power boundary represents a modeled worker pool.
- The shuffle used seed 431903. Each block resets the state, freezes the no-event reference and runs all ten arms in randomized order. A is revealed at 0 and B at its own onset. The adversary holds both magnitudes fixed and minimizes B's feasible margin after the exact online decision on A. It targets that policy. All arms face the same timing. In 73 workloads it coincides with the random onset. The [audit](audit.py) checks each minimum and the next tighter ceiling, the identical first response across timings, all online refusals, robust plans, realized work and the aggregate scores.
- Static divides the dynamic cap equally across workers. Queue favors earlier deadlines. Throughput maximizes useful work in the current slot. Proportional and PFI adapt [Colangelo et al., equations 1–2](https://arxiv.org/html/2609.11542v1) to the active jobs in the unrestricted queue choice. The former weights reductions by peak power. The latter multiplies that weight by the mean fractional power-loss to throughput-loss ratio divided by peak rate. We project target watts onto legal actions by minimum squared error. These are discrete comparisons with synthetic mode curves. No telemetry predictor or published result is reproduced. Greedy plans failing the same completion check are refused.
- Exact online accepts if a completion exists when the request arrives. Its first feasible tie-break can affect later decisions. Exact advance searches all subsets for maximum event count, favoring A on ties. Neither optimizes energy. All runs assume zero decision and actuation delay. The small cases support exhaustive search. They establish no cluster-scale latency bound.
- The experiment distinguishes eligible load from deliverable reduction over a duration, as in [Li's dependable relief study](https://arxiv.org/abs/2609.05406). No restricted fleet data or derived scores are inputs to these public results. [LLM-PowerTrace](https://arxiv.org/abs/2610.38315) motivates time-resolved GPU capture. [ML.ENERGY](https://ml.energy/data/) describes gated inference measurements. Neither supplies measurements of this controller.

## Fresh holdout after the search change

A [separate simulation](results/replication.json) used seed 625083 with 64 new workloads, 34 arrivals and no exclusions. The same design produced 1,280 schedules. An independent replay checked them and 1,066 online refusals. There were no accepted shortfalls, missed jobs or unfinished work. The counts stay separate from the primary pilot.

| Both served out of 64 | Static | Queue | Original | Reserve | Exact online | Exact advance |
|---|---:|---:|---:|---:|---:|---:|
| Random | 9 | 18 | 27 | 27 | 34 | 38 |
| Stress | 2 | 7 | 12 | 12 | 12 | 15 |

In this holdout the revised search gained one accepted event per stratum over the original search, with no gain in completed pairs. Cutoffs fell from 18 to 12 and 14 to 7. The battery screen marked 54 and 38 pairs feasible against exact counts of 38 and 15. These are further observations on the same synthetic generator. Use [the holdout command](data/README.md) to reproduce them.

## Requalification

In the primary pilot the earlier search and revised search both used a 13-state proposal budget. They delivered the same number of pairs and accepted events. The revised bound reduced unknowns from 39 to 32 and 26 to 17 and reduced visited proposal states from 2,532 to 2,380 and 2,126 to 1,976. Keep it for better refusal diagnosis in this model. Those counts exclude preprocessing, proof minimization and checking. No wall-time improvement is claimed.

Invalidate existing offers after scheduler, driver, firmware, workload or hardware changes. Compare the first reference and admission before replacing any record. Run the frozen workload and a fresh hidden set. Repeat the [meter protocol](docs/meter.md), then compare safe service, resolved refusals, missed obligations, rebound, quality and end-to-end decision latency at matched budgets. Remove an abstraction from admission if it adds no useful decisions or exceeds the response budget. Keep it only as a benchmark if useful. No hardware upgrade or field trial was performed.
