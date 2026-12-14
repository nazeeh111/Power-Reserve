#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p work/replay/data
cp data/conflict.json data/cutoff.json data/mixed.json work/replay/data/
cd work/replay
python3 ../../demo.py
for id in A B
do
  python3 -I ../../checker.py "results/single_$id.json" "results/schedule_$id.json" --expect batch --decisions accepted
  python3 -B ../../playback.py "results/single_$id.json" "results/schedule_$id.json" > "results/playback_$id.json"
  python3 ../../meter.py "results/single_$id.json" "results/meter_$id.csv" 3600 \
    --ledger "results/work_$id.csv" --certificate "results/schedule_$id.json" > /dev/null
done
python3 -I ../../checker.py data/conflict.json results/conflict.json --expect batch --decisions accepted proved
python3 -I ../../checker.py data/conflict.json results/rolling.json --expect rolling --decisions accepted proved
python3 -I ../../checker.py data/conflict.json results/obstruction.json --expect obstruction
python3 -I ../../checker.py data/conflict.json results/small_frontier.json --expect frontier
python3 -I ../../checker.py data/mixed.json results/mixed_frontier.json --expect frontier
python3 ../../meter.py data/conflict.json results/meter_AB.csv 3600 \
  --ledger results/work_AB.csv --certificate results/rolling.json > /dev/null
python3 -I ../../checker.py data/cutoff.json results/cutoff_bounded.json --expect rolling --decisions accepted unknown
python3 -I ../../checker.py data/cutoff.json results/cutoff_exact.json --expect rolling --decisions accepted accepted
python3 ../../offer.py data/conflict.json 100 0 --frontier results/small_frontier.json > results/offer_A.json
python3 -I ../../checker.py data/conflict.json results/offer_A.json --expect offer --pair 100 0 --decisions accepted
python3 ../../playback.py data/conflict.json results/offer_A.json > results/offer_playback.json
cmp results/playback_A.json results/offer_playback.json
python3 ../../meter.py data/conflict.json results/meter_A.csv 3600 \
  --ledger results/work_A.csv --certificate results/offer_A.json > /dev/null
python3 ../../offer.py data/conflict.json 100 100 --frontier results/small_frontier.json > results/offer_AB.json
python3 -I ../../checker.py data/conflict.json results/offer_AB.json --expect offer --pair 100 100 --decisions proved
python3 ../../offer.py data/mixed.json 210 140 --alternatives --frontier results/mixed_frontier.json > results/options.json
python3 -I ../../checker.py data/mixed.json results/options.json --expect offer --pair 210 140 --decisions proved --alternatives
python3 ../../offer.py data/mixed.json 173 122 --frontier results/mixed_frontier.json > results/selected.json
python3 -I ../../checker.py data/mixed.json results/selected.json --expect offer --pair 173 122 --decisions accepted
python3 ../../playback.py data/mixed.json results/selected.json > results/selected_playback.json
for file in results/schedule_*.json results/single_*.json results/obstruction.json \
            results/conflict.json results/example.json results/rolling.json results/cutoff_*.json \
            results/meter_*.csv results/work_*.csv results/meter_scores.json results/*_frontier.json
do
  cmp "$file" "../../$file"
done
echo 'Checked virtual paired readings and work for A, B and the rolling refusal.'
