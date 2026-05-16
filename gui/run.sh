#!/usr/bin/env bash
# Launch the Flow Groups GUI inside the specified conda environment.
# Usage:  bash run.sh [conda_env_name]
#         bash run.sh   ← uses system python3 if no env given

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_NAME="${1:-}"

if [ -n "$ENV_NAME" ]; then
    for BASE in "$HOME/anaconda3" "$HOME/miniconda3" "/opt/anaconda3" "/opt/miniconda3"; do
        CANDIDATE="$BASE/envs/$ENV_NAME/bin/python"
        if [ -f "$CANDIDATE" ]; then
            PYTHON="$CANDIDATE"
            break
        fi
    done
    if [ -z "${PYTHON:-}" ]; then
        echo "WARNING: conda env '$ENV_NAME' not found — falling back to system python3"
    fi
fi

PYTHON="${PYTHON:-python3}"
echo "Launching Flow Groups GUI with $PYTHON"
"$PYTHON" "$SCRIPT_DIR/app.py"
