#!/bin/bash
# Radar evaluations, one at a time (the notes themselves are refreshed by the operator service).
set -u
cd /opt/earlyblip
export HOME=/root EARLYBLIP_DATA_DIR=/var/lib/earlyblip PYTHONUNBUFFERED=1
PY=.venv/bin/python
$PY -m evaluations.canon_eval          > /var/log/earlyblip-canon-eval.log 2>&1
$PY -m evaluations.briefs_eval         > /var/log/earlyblip-briefs-eval.log 2>&1
$PY -m evaluations.detector            > /var/log/earlyblip-detector.log 2>&1
$PY -m experiments.sentiment.finetune            > /var/log/earlyblip-finetune.log 2>&1
echo "done $(date)" >> /var/log/earlyblip-detector.log
