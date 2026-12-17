#!/usr/bin/env bash
# Every offline check, with no cluster: render the hub and the spokes, check the renders,
# syntax-check the GPU playbook and test its Google Cloud and Azure MachineSet templates.
# Needs docker or podman, and network access to charts.validatedpatterns.io.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UTILITY_IMAGE="${UTILITY_IMAGE:-quay.io/validatedpatterns/utility-container@sha256:556083f92b08642868ca64ade6cf9553295bd394f7a54d5e10ca12d143907214}"

"${REPO_ROOT}/scripts/render-charts.sh"

if command -v podman >/dev/null 2>&1; then
  ENGINE=(podman run --rm --userns=keep-id --security-opt label=disable)
else
  ENGINE=(docker run --rm --user "$(id -u):$(id -g)")
fi
"${ENGINE[@]}" -e HOME=/tmp -e ANSIBLE_LOCAL_TEMP=/tmp/ansible -v "${REPO_ROOT}:${REPO_ROOT}" \
  -w "${REPO_ROOT}" --entrypoint bash "${UTILITY_IMAGE}" -c '
    set -euo pipefail
    ansible-playbook --syntax-check ansible/create-gpu-machineset.yaml
    (cd tests/ansible && ansible-playbook test-gpu-machineset.yaml)
    python3 -m pytest -q -p no:cacheprovider tests/test_spoke.py
  '
echo "run-offline.sh: OK"
