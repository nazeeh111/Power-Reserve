"""Compact audit table and first-response check for the paired simulation."""

import argparse
import csv
import json
from pathlib import Path

from checker import require, validate
from pilot import ARMS, generate, run

ROOT = Path(__file__).resolve().parent


def first_response(block, trial):
    return {"evidence": "simulated", "input": block, "first": trial["log"][0]}


def preflight():
    published = ROOT / "results"
    summary = json.loads((published / "summary.json").read_text())
    frozen = json.loads((published / "first.json").read_text())
    require(
        summary["eligible"] + len(summary["excluded"]) == summary["draws"], "sample"
    )
    validate(frozen["input"]["case"])
    first = next(generate([], seed=summary["seed"], count=summary["draws"]))
    proposal = next(row for row in run(first) if row["arm"] == "reserve")
    current = json.loads(json.dumps(first_response(first, proposal)))
    if current != frozen:
        raise ValueError(
            "First case or response changed. Invalidate old offers and evaluate in a new output directory."
        )
    print(
        "First problem, reference, requests and first Reserve response match the recorded version."
    )


def export(folder):
    def read(name):
        return [json.loads(line) for line in (folder / name).read_text().splitlines()]

    blocks = read("blocks.jsonl")
    trials = {(r["block"], r["scenario"], r["arm"]): r for r in read("trials.jsonl")}
    sensitivity = json.loads((folder / "sensitivity.json").read_text())
    first = blocks[0]
    snapshot = first_response(
        first, trials[first["block"], first["scenario"], "reserve"]
    )
    (folder / "first.json").write_text(json.dumps(snapshot, indent=2) + "\n")
    with (folder / "paired.csv").open("w", newline="") as f:
        for i, (block, analysis) in enumerate(zip(blocks, sensitivity, strict=True)):
            key = block["block"], block["scenario"]
            a, b = block["case"]["requests"]
            r = trials[*key, "reserve"]
            row = {
                "evidence": r["evidence"],
                "block": key[0],
                "timing": key[1],
                "burst": int(block["burst"]),
                "A_W": a["watts"],
                "A_h": a["end"],
                "B_W": b["watts"],
                "B_start": b["start"],
                "A": r["log"][0]["status"],
                "B": r["log"][1]["status"],
                "audit_A": r["log"][0].get("diagnosis", ""),
                "audit_B": r["log"][1].get("diagnosis", ""),
                "signed_A_W": r["signed_min_W"][0],
                "signed_B_W": r["signed_min_W"][1],
                "Wh": r["Wh"],
                "peak_W": r["rebound_W"],
                "rebound_Wh": r["rebound_Wh"],
                "recovery_h": r["recovery_h"],
                "work": r["work"],
                "degraded": r["low"],
                "missed": r["missed"],
                "short": r["short"],
                "unfinished": r["unfinished"],
            }
            row.update(
                {
                    arm + "_both": trials[*key, arm]["both"]
                    for arm in ARMS
                    if arm != "reference"
                }
            )
            row.update(
                {
                    k: int(v)
                    for k, v in analysis.items()
                    if k not in ("block", "scenario")
                }
            )
            if i == 0:
                writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.export:
        export(args.export)
    else:
        preflight()
