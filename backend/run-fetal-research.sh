#!/bin/sh
set -eu
cd "$(dirname "$0")"
models="${ECHO_FETAL_MODEL_DIR:-$HOME/echo-ai-models}"
: "${ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH:?Set to 1 only for permitted noncommercial research}"
[ "$ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH" = 1 ]
export ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH
export FETALCLIP_MODEL_PATH="${FETALCLIP_MODEL_PATH:-$models/FetalCLIP_weights.pt}"
export ECHO_FETAL_CLIP_MANIFEST="${ECHO_FETAL_CLIP_MANIFEST:-$models/fetalclip-research.json}"
export PYTHONPATH="$models/py311/lib/python3.11/site-packages${PYTHONPATH:+:$PYTHONPATH}"
exec "$models/api311/bin/python" -m uvicorn main:app --host 127.0.0.1 --port "${ECHO_API_PORT:-8002}"
