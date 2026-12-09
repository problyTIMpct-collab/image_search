#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${BEAUTYLENS_VENV:-${HOME}/.venvs/beautylens-server}"
TOKEN_FILE="${BEAUTYLENS_TOKEN_FILE:-${HOME}/.config/beautylens/access_tokens.json}"
PYTHON_BIN="${PYTHON_BIN:-python3.12}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "Python 3.12 was not found. Install Python 3.12 in this Linux environment." >&2
    exit 1
fi

if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

source "${VENV_DIR}/bin/activate"
export BEAUTYLENS_TOKEN_FILE="$TOKEN_FILE"
cd "$PROJECT_ROOT"
python -m pip install -r "${PROJECT_ROOT}/server/requirements.txt"

if [[ ! -s "$TOKEN_FILE" ]]; then
    echo "Creating the first owner token. Copy it into the iPhone app; it is shown once."
    python -m server.manage_tokens add --label owner
fi

exec python -m uvicorn server.app:app \
    --host 127.0.0.1 \
    --port "${BEAUTYLENS_PORT:-8000}" \
    --log-level info
