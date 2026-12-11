#!/usr/bin/env bash
# shellcheck disable=SC1090,SC1091
set -o errexit
set -o nounset
set -o pipefail

WORK_DIR="$(dirname "$(readlink -f "$0")")"

if ! command -v python >/dev/null 2>&1; then
    echo "ERROR: python not found; source /home/tsc/tsc_profile first" >&2
    exit 1
fi

export PYTHONPATH="${WORK_DIR}/src${PYTHONPATH:+:${PYTHONPATH}}"
exec python -m tsc_iaas_info "$@"
