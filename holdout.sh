#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 snapshot.py
mkdir -p work/holdout/data
cp data/conflict.json work/holdout/data/
python3 pilot.py --out work/holdout/results --seed 625083 --count 64
cd work/holdout
python3 ../../analyze.py
python3 ../../audit.py
python3 ../../snapshot.py --export results
cmp results/summary.json ../../results/replication.json
echo 'Holdout simulation and ledger digests reproduced.'
