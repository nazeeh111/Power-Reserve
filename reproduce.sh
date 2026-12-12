#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 snapshot.py
./replay.sh
python3 -m unittest -v
cd work/replay
python3 ../../pilot.py --out results
python3 ../../analyze.py
python3 ../../audit.py
python3 ../../snapshot.py --export results
for file in first.json summary.json analysis.json paired.csv excluded.jsonl
do
  cmp "results/$file" "../../results/$file"
done
echo 'Published simulation, ledger digests and paired table reproduced.'
