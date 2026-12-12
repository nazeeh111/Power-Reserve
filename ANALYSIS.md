# What can be promised?

All results here refer to the discrete model. Power is a slot mean. Completion includes quality and restart accounting within a fixed horizon. A schedule is a witness, and its validity is conditional on the supplied model and actual execution matching it.

## A minimal joint obstruction

One worker draws 40 W idle and an additional 100 W when active. One job needs two unit slots by the end of hour 3. There are no restarts. Both requests ask for 100 W, A during hour 0 and B during hour 1. Use the no-event run as a fixed reference.

| Run | Hour 0 | Hour 1 | Hour 2 | Work by deadline | Whole-run energy |
|---|---:|---:|---:|---:|---:|
| Reference | 140 | 140 | 40 | 2 | 320 Wh |
| A only | 40 | 140 | 140 | 2 | 320 Wh |
| B only | 140 | 40 | 140 | 2 | 320 Wh |
| Both, maximum allowed | 40 | 40 | 140 | at most 1 | at most 220 Wh |

The executable schedules are [pause–run–run for A](results/schedule_A.json) and [run–pause–run for B](results/schedule_B.json). The last row is a bound. Over [0,3), total required work is 2 and capacity is 1. Dropping either cap restores feasibility, so the conflict is inclusion-minimal. The [checked interval deficit](results/obstruction.json) certifies this counting argument. The [batch proof](results/conflict.json) lists A and B. After executing A the [rolling proof](results/rolling.json) lists B with one locked slot. Its separate advance core still lists both A and B. Removing A from the prospective list cannot undo the executed pause.

The [virtual A](results/meter_A.csv) and [virtual B](results/meter_B.csv) tests use four simulated 900-second interval averages per hour. Their signed relief vectors are (100,0,−100) W and (0,100,−100) W. At boundary 3 both have caught up, two hours after A ends or one hour after B ends. The [joint replay](results/meter_scores.json) refuses B, retains A and credits B with zero. These fixtures test integration, signs, rebound and horizon accounting. Physical validation is pending.

## An exact tractable class

Let the horizon contain H integer slots. Each job j consists of nⱼ independent, interchangeable quanta with a contiguous window [rⱼ,dⱼ). All quanta use p additional watts for one slot. Quanta of the same job may run in parallel. Assume no setup, no loss, no affinity and known releases. For absolute ceilings Cₜ, idle draw Iₜ and worker counts mₜ, reject any Cₜ below idle. Otherwise set

    uₜ = min(mₜ, floor((Cₜ − Iₜ)/p)).

**Theorem.** The feasible ceiling set is exactly the intersection of at most H(H+1)/2 inequalities. For every integer interval [a,b),

    sum of nⱼ over a ≤ rⱼ < dⱼ ≤ b   ≤   sum of uₜ over a ≤ t < b.

Necessity follows by counting work trapped inside each interval. For sufficiency, expand each quantum as a left vertex and each available worker-slot as a right vertex. A quantum is adjacent to every copy of every slot in its window. For any subset of left vertices, partition the union of its windows into disjoint contiguous components, keeping slots of zero capacity in the union. Every selected window lies in one component. Its component inequality covers at least the selected demand there. Summing gives Hall's condition, hence an integral matching. To construct it directly, take the earliest-deadline released quanta in each slot. In any feasible completion, an omitted earlier-deadline quantum can swap from its later position with a selected later-deadline quantum, which is already released and can still run later. Idle positions need only a move. Induct on positions.

The explicit representation takes O(H²) space. To form all nonzero demands in O(H² + J) time for J jobs, sweep the start backwards. Add the jobs released there to a histogram indexed by deadline and read cumulative counts up to each end. A prefix sum of capacity then gives O(H²) membership tests.

**Constructive check.** Building all inequalities is optional. The scheduler puts newly released work into an earliest-deadline heap. Each heap pop finishes a job or exhausts the current slot. If a deadline b is missed, scan backwards from b, adding work released at each start with deadlines at most b and summing available capacity. Return the first interval with a deficit. Such an interval must exist. Otherwise all inequalities ending at or before b would hold, so the matching argument would allow completion of all work due by b. EDF gives these jobs strict priority over later work and could not miss the deadline.

The sweep needs O(H + J) auxiliary storage and O((H + J) log(2 + J)) time, including the optional backwards scan. Materializing the dense schedule adds O(HJ) time and space. The recovery profile skips that matrix. The small unit example has one worker, so its serial and parallel interpretations coincide. Tests compare EDF with exhaustive placements for 78 job pairs times 27 capacity vectors. For serial jobs or machine-dependent modes the same inequalities need not suffice. A single serial job needing two steps in one slot fails even with two workers.

## Heterogeneous jobs

At a slot boundary the search retains each job's work left, remaining degraded-unit allowance and whether it ran or warmed up last slot. The time, promises, fixed job descriptions and revealed arrivals are external inputs. Initial work left distinguishes a fresh start from a cold resume. Enumerate each legal command tuple, enforce worker count and watts, and update counters. Current work never increases. A pruning test rejects a job that cannot finish even at peak throughput after its mandatory setup. For the revised search a second safe test rejects a child if a single job alone could not finish using the fastest mode affordable in each remaining slot. For this bound alone we give the job every worker it needs, ignore quality and restarts, and sum the slot maxima. Every real schedule fits within that bound. Passing either necessary test leaves feasibility open. At the horizon all work must be complete.

By induction over remaining slots a state admits a completion exactly when one feasible transition reaches a completable state. Memoized depth-first search implements this recurrence. With Lⱼ low-quality allowance, a loose state count is (H+1) times the product of 2(nⱼ+1)(Lⱼ+1). For R ready jobs, at most M active commands and at most L active choices per job, the controller considers at most ∑ₖ binomial(R,k) Lᵏ rows for 0 ≤ k ≤ min(M,R). Each subset identifies the active jobs. Jobs outside it pause, and the Cartesian product within it lists every mode or restart choice exactly once. The checker independently extends partial command rows and fills remaining positions with pauses once no workers are free. The bound can still be exponential when workers scale with the queue. The planner interprets a supplied schedule directly without enumerating competing commands. A budget interruption propagates uncertainty all the way to admission. An exhausted negative is proved only for this model. The independent checker instead accumulates completed units and quality used and explores reachable sets forward. It has no import from the planner. For a conflict it verifies the negative and feasibility after deleting each named request. Monotonicity makes single deletions sufficient for inclusion-minimality. Different minimal conflicts can exist. The guarantee is deletion-minimality. For example, with five slots and three required quanta, forcing idleness on slots {0,1} and {2} blocks completion. A conflict using three separate singleton caps on {0}, {1}, {2} can also be deletion-minimal.

In rolling mode the checker fixes all earlier commands for the first proof. It separately checks the advance core with no prefix. A singleton advance core proves standalone impossibility. A larger one identifies the conflicting promises. An empty advance core requires a complete joint schedule to exist from the start, so execution locked in the loss. Proof minimization and advance diagnosis may require several unbounded searches after a negative. A budget applies only to proposal search. If the old plan already respects the new cap, it can witness acceptance even when search stops. Otherwise a cutoff leaves the plan intact. The independent checker validates the contract and retained plan for `unknown`. It makes no claim about how many nodes a solver actually visited. Use `--decisions` to require a specific result when reproducing a fixture.

Each completed trajectory P certifies all caps C with Cₜ ≥ Pₜ. Delete dominated witnesses for an inner approximation. The zero-request baseline always remains feasible. In two integer request dimensions feasibility is downward closed. At the first uncovered A, binary search for the maximum B, then the rightmost A supporting that B. Repeat just beyond the plateau. This enumerates the maximal corners in O(K log(1+M)) feasibility calls for K corners and maximum axis bound M. The checker validates each corner and disproves every minimal excluded point at a step up in B or beyond the last A. These two covers exhaust the box. This argument uses absolute, monotone caps and fixed reference power. A zero coordinate removes that window, allowing rebound as high as the machine limit. If a positive request is decreased to zero the cap can only loosen. The general witness menu is an inner set because it includes only trajectories discovered during admission. Its completeness is never assumed.

**Single decision verification.** An individual query returns a maximum on each axis with the other coordinate fixed. For a finite maximum the checker independently finds a completion there and rules out the next integer if it lies in the box. For a null it rules out even zero on that axis. Downward closure proves the reported limits, so they identify whether the fixed request alone fails or both requests conflict. In the simultaneous query either singleton can obstruct. In rolling admission the core must contain the new request, since all earlier commitments still have a witness. The checker also replays every accepted query schedule against the exact requested caps.

In [the mixed simulation](data/mixed.json), the [complete frontier](results/mixed_frontier.json) has four corners. They cover the whole integer box through downward closure and the exclusion proofs. The second reduction can be 122 W after a 173 W first cut, but at most 80 W after 174 W. An envelope that quotes independent maxima of 215 W and 145 W would promise an infeasible combination.

For the optional burst in the paired experiment, the promise is robust to one of two cases, presence with specified work at slot 4 or complete absence. Planning for presence is necessary since it is possible. It is sufficient because removing the absent job's commands after revelation only reduces power and frees workers. The reference used for event caps is identical before revelation, and all tested events finish by then. This proof does not cover arbitrary arrival envelopes, contention-dependent throughput or future baseline changes.

## Recovery and the limits of a battery

Consider a single unit worker, constant watts per unit and five slots. There are three one-unit jobs U [1,3), L [0,4), C [2,5). The reference runs L,U,C,–,–. Two first-event histories each spend exactly one unit of relief energy and leave two jobs at time 2.

| History | Executed at 0,1 | Unfinished | Can idle at 2? | Completion if idle at 2 |
|---|---|---|---|---|
| Cut at 0 | –,U | L,C | Yes | –,L,C |
| Cut at 1 | L,– | U,C | No | U must run at 2 |

At time 2 the same charge, total backlog, power limits, time and future releases predict opposite answers. For the first history relief can be repeated immediately and useful work catches up two hours after the second cut. For the second history even one idle slot now breaks a deadline. The [enumeration](results/analysis.json) tests all eight binary suffixes. Only 011 separates them, with 1 denoting available service. Any energy-only rule gives the same answer on both histories and errs on at least one. A bit saying whether U remains is necessary and sufficient for this pair. For a recovery test with positive baseline power at both candidate onsets, extend the horizon to six and add D [3,6) needing one unit. The reference now runs L,U,C,D,–,–. After the cut at 0, the earliest new cut from boundary 2 is at 2, with suffix –,L,C,D. After the cut at 1, the earliest is at 3, with suffix U,–,C,D. Both repeated cuts displace one unit from the same reference. The histories have the same energy balance at the same time yet require different waiting times. A regression test enumerates both onsets.

This refutes a lossless scalar energy balance. An arbitrary scalar encoding of a full schedule is outside that claim.

## Minimum predictive state with a bounded worker pool

Fix the time, future releases and the maximum number of usable worker-slots Mₜ at each remaining time. Reindex the present as 0. In the tractable class replace every pending job's release by 0 and retain its residual demand and deadline. A future query can specify any integer capacity vector with 0 ≤ uₜ ≤ Mₜ. Recovery here means the ability to schedule another specified power cut and still finish. For instance the first history above can tolerate a zero-service slot now. The second must wait one slot for that ability. To turn it into a watt offer, also check that the reference at the new time has sufficient load.

**Claim.** A minimum sufficient state for answering *every* suffix feasibility query is the following normalized vector, up to one-to-one recoding. Put all histories that cannot finish even with full capacity into one additional failure state. For the others let Dₖ be the total residual work due by boundary k, including the fixed future jobs. Compute backwards

    R_H = D_H
    R_k = max(D_k, R_{k+1} − M_k)        for k = H−1, …, 0.

Store (R₁, …, R_H). Feasibility at full capacity implies R₀ = 0. Check every interval starting after zero using only the common future jobs. Check every prefix [0,k) by testing cumulative capacity ≥ Rₖ.

**Sufficiency.** Every feasible capacity suffix has cumulative capacity at least Dₖ by k. If it must supply Rₖ₊₁ by k+1 and can supply at most Mₖ in slot k, it needs at least Rₖ₊₁ − Mₖ by k. The backward recursion therefore gives necessary lower bounds. Conversely these bounds imply all prefix inequalities in the theorem. Any interval starting strictly after 0 excludes all released residual jobs. Its constraint is identical for all histories under comparison.

**Minimality.** Schedule backwards at full capacity, choosing the latest release among jobs whose deadline allows the slot. This is EDF on the time-reversed instance and finishes by the theorem. If Rₖ₊₁ quanta remain when slot k is considered, exactly Dₖ of those cannot run in k because of their deadlines. Every other remaining quantum must have release at most k, since an unfinished one with later release would make the reverse schedule infeasible. Fill as many as possible, leaving exactly max(Dₖ, Rₖ₊₁ − Mₖ). By induction the *used* capacities of this schedule realize all of its prefix minima simultaneously. These used capacities are a valid query. If two vectors differ at k, the query for the smaller one at k is feasible for its own history and violates the other's k-th bound. Any predictor that merges the histories answers at least one query incorrectly.

With four unit-capacity slots, [enumeration](results/analysis.json) finds 42 feasible residual count vectors and 16 distinct answer patterns for all 16 binary suffixes. Four bits suffice and are necessary **among feasible histories**. Allowing infeasible inputs adds the all-false answer pattern, giving 17 classes and requiring five bits. With one fixed unit arriving at 1 and due by 3, 23 feasible vectors collapse to eight patterns, requiring three bits. Including the failure state makes nine classes and requires four bits. The code enumerates 0–4 units at each deadline, enough to cover all feasible backlogs. Tests also check the prefix minima against explicit capacity enumeration for nonuniform pools. Restricting the query set, for example to a fixed baseline with two windows, can merge classes further.

This result concerns future feasibility. Time to sustained per-job catch-up uses the full reference and actual work ledgers. Equal capacity profiles alone cannot recover job identities. In a heterogeneous model, a hot job may finish in the final slot while an interrupted job needs that slot just to restart. Under a tight ceiling, even a hot job can require an unused degraded-unit allowance. Two additional reachable-state tests isolate the missing information.

- **Warmth.** One job needs two units by 4, runs at 80 W per unit, and restarts at 120 W. Its control runs, pauses, restarts and runs. Prefixes run–pause and pause–run spend equal energy. A 40 W cut in slot 2 leaves 80 dynamic watts. The warm history can finish then. The cold one has only slot 3 left for both restart and work.
- **Quality.** Two workers run an inference job with one allowed degraded unit and a one-unit helper. Both jobs have 50 W and 100 W one-unit modes. Only the 50 W inference mode is degraded. In the first slot, either job can use the 100 W mode while the other uses 50 W. Both prefixes finish the helper and leave one inference unit at equal energy. Only the history that saved its allowance can finish at 50 W in the last slot.

Keep work, quality and restart state per job. For any fixed workload and query family the true minimum is the partition of histories with identical answer vectors, including recovery times if those are requested. No low-dimensional universal formula for that partition is claimed here.
