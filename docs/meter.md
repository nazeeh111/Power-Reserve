# Paired meter protocol

**Physical validation pending.** The included [intervals](../results/meter_AB.csv) and [work ledger](../results/work_AB.csv) are deterministic fixtures for a virtual GPU boundary. They exercise signs, integration and failures. They cannot establish a physical watt reduction.

## Select a boundary before any trial

| Boundary | Required evidence | Claim it supports |
|---|---|---|
| GPU | Time-aligned readings for the listed accelerators, with scope, averaging period and driver version | Instrumented accelerators only |
| Server | Calibrated inlet or dedicated PDU channel capturing host, cooling fans and accelerators | The metered server |
| Facility | Synchronized facility feeds with controls for cooling and unrelated loads | The instrumented facility during those trials |

Calibrate the model and no-event reference for the same boundary as the input file. A GPU reading cannot establish server or facility delivery. Never infer those with a fixed multiplier. Do not combine boundaries in one pair.

## Run only on a designated isolated test system

1. Record authorization, machine, hardware and software revisions, scheduler, checkpoints, seeds, mode settings, quality tests, arrivals, idle stability and the exact job list. Record meter identity, calibration, timestamps, uncertainty, and actuation and clock-alignment error. Store private identifiers and traces outside version control.
2. Before replacing a reference, inspect the existing evidence and first no-event run. Validate useful throughput, restart latency, mode power, idle floor and temperature stabilization. Stop on drift outside the predeclared calibration envelope. Freeze a feasible no-event action schedule and model power. It supplies the contractual ceiling. Each pair's actual control supplies measured relief.
3. Freeze event durations, the allowed response time, quality thresholds, horizon and exclusions. Keep every randomized pair and failure in an enrollment ledger. Randomize control/response order per workload, reset checkpoint, input stream and thermal state between runs, and withhold future requests from the controller. Use fresh sequences and a separate adversarial stratum. Try every eligible second onset in simulation to select the worst margin after A. Hold the offered watts constant. Record controller plus verification latency separately from actuation latency.
4. Follow the checked commands in job order. Record **completed** work, including evaluated inference quality, at every boundary. A restart occupies a worker and produces zero work. Continue the trace through rejected events and the full tail. End at the fixed stop even if work remains. Keep telemetry failures and missed obligations in the study denominator and stop new commitments on a broken promise. No makeup work may enter the score.
5. Apply a predeclared uncertainty guard to proposed bids before admission. The offline scorer uses exact thresholds. Inspect measured differences from the model and investigate all flagged slots, including drift in the control. It does not authenticate device identity, calibrate the meter, validate inference semantics, or certify that the test host was authorized.

## Score a pair

From the repository root the complete virtual example is

```sh
python3 meter.py data/conflict.json results/meter_AB.csv 3600 \
  --ledger results/work_AB.csv --certificate results/rolling.json
```

Use a **separate pair ID** for each workload, arm and timing. Both CSVs carry the same `source` (`simulated`, `replay`, or `measured`), `boundary` (`GPU`, `server`, or `facility`), `meter`, `pair`, `run` (`control` or `response`), `start_s` and `duration_s`. Times are elapsed integer seconds relative to each start. The positional number is seconds per slot. For subsecond instruments first integrate the original waveform to aligned intervals and keep the raw samples privately.

- The meter CSV adds `mean_W`, a nonnegative decimal interval average. Each stream must exactly tile the horizon without gap, overlap or straddled slot. Split straddling samples from original integrals. The scorer sums watt-seconds using rational arithmetic. A slot average cannot certify instantaneous peaks.
- The work CSV adds `job,command,units,degraded`. Provide a row for every job and slot in each run, including pauses and pre-release slots. Durations must equal one slot. Counts are increments. Count all units run in degraded modes against the budget, and also record observed degradation in nominal modes. Provide a fully specified problem matching the realized jobs. For an absent optional job, remove its commands from both runs and revalidate the projected certificate and baseline for the realized input.
- Use `checker.py --expect` to pin the mode and `--decisions` to pin the promised verdicts before scoring. Reconciliation accepts batch and rolling certificates or an accepted two-window offer. For an offer, verify the requested sizes with `checker.py --expect offer --pair A_W B_W` first. The scorer uses the positive requested sizes, excluding zero coordinates. A refused pair has no schedule. Use the rolling certificate to score a refused second event against the retained first commitment. With both coordinates zero, the scorer checks both runs against the control. Credit and relief maps are empty. Rebound, recovery and `all_requests_served` are null because no event occurred. Work, energy and machine-limit checks still apply. Power-only scoring is available by omitting both flags to `meter.py` and listing accepted IDs after the duration. Its `work_checked` field is false. Never use it for a full-service conclusion.

The complete scorer compares measured control minus response in each requested slot and checks the frozen ceiling and machine limit. Simulated pairs must match the scheduled slot means, rates and degraded counts. For other sources it reports `model_difference_slots` for separate calibration review. Missing or misaligned records are invalid. A work deficit through the final boundary means no recovery and a null recovery time against a complete reference. Excess quality use, deadline misses, unfinished work, mismatched commands and short accepted cuts are failures.

A refusal receives zero credit and retains its signed relief in the output. `obligations_met` concerns work and **accepted** caps. `all_requests_served` additionally requires zero refusals. The command exits 0 for a valid pair satisfying its commitments, 1 for a detected shortfall or failed obligation and 2 for invalid input. Preserve the output and exit status even on failure.

## Changes to scheduler or hardware

Quarantine old offers and compare current input hashes and first response to the [snapshot](../results/first.json). The [full replay](../reproduce.sh) checks that snapshot before generating output under `work/replay/`. If it changes, keep the original results intact. Run the candidate in a separate checkout with the same seeds and compare the problem, baseline and action ledgers before claiming paired gains. A changed reference requires a separately calibrated comparison. Then use a fresh seed and repeat physical pairs. Retain an abstraction only when it improves decisions or diagnosis at the required latency without invalid promises. See the [operator report](../PILOT.md).
