#!/bin/sh
set -eu
cd "$(dirname "$0")"
models="${ECHO_FETAL_MODEL_DIR:-$HOME/echo-ai-models}"
case "${1:-}" in
  --noncommercial-research)
    [ "$#" -eq 1 ] || { echo "Usage: $0 [--noncommercial-research]" >&2; exit 2; }
    ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH=1
    ;;
  --help|-h)
    echo "Usage: ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH=1 $0"
    echo "   or: $0 --noncommercial-research"
    echo "Both forms explicitly enable permitted noncommercial research use of FetalCLIP."
    exit 0
    ;;
  "") ;;
  *) echo "Usage: $0 [--noncommercial-research]" >&2; exit 2 ;;
esac
if [ "${ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH:-}" != 1 ]; then
  echo "FetalCLIP is disabled until you explicitly opt in to permitted noncommercial research." >&2
  echo "Run: $0 --noncommercial-research" >&2
  exit 2
fi
export ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH
export FETALCLIP_MODEL_PATH="${FETALCLIP_MODEL_PATH:-$models/FetalCLIP_weights.pt}"
export ECHO_FETAL_CLIP_MANIFEST="${ECHO_FETAL_CLIP_MANIFEST:-$models/fetalclip-research.json}"
export ECHO_FETAL_FOCUS_MANIFEST="${ECHO_FETAL_FOCUS_MANIFEST:-$models/focus-v3-384/manifest.json}"
if [ -d "$HOME/Downloads/Echo_AI_FOCUS" ] || [ -n "${ECHO_FETAL_FOCUS_COMPARISON_DIR:-}" ]; then
  export ECHO_FETAL_FOCUS_COMPARISON_DIR="${ECHO_FETAL_FOCUS_COMPARISON_DIR:-$HOME/Downloads/Echo_AI_FOCUS}"
fi
export ECHO_FETAL_CHAMBER_CHECKPOINT="${ECHO_FETAL_CHAMBER_CHECKPOINT:-$models/dpc-msgatnet/author-checkpoint.pth}"
export ECHO_FOCUS_DATASET_ARCHIVE="${ECHO_FOCUS_DATASET_ARCHIVE:-$models/FOCUS-dataset.zip}"
export PYTHONPATH="$models/py311/lib/python3.11/site-packages${PYTHONPATH:+:$PYTHONPATH}"
for checkpoint in "$FETALCLIP_MODEL_PATH" "$ECHO_FETAL_CLIP_MANIFEST" "$ECHO_FETAL_FOCUS_MANIFEST"; do
  if [ ! -r "$checkpoint" ]; then
    echo "Configured research model file is missing or unreadable: $checkpoint" >&2
    exit 1
  fi
done
"$models/api311/bin/python" -c 'import torch, open_clip' || {
  echo "The research Python environment cannot import PyTorch and OpenCLIP." >&2
  exit 1
}
echo "Research models configured. Previously cached unavailable results require Run analysis again."
exec "$models/api311/bin/python" -m uvicorn main:app --host 127.0.0.1 --port "${ECHO_API_PORT:-8002}"
