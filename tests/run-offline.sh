#!/usr/bin/env bash
# Every offline check, with no cluster: render the hub and the spokes, check the renders and the
# server's reading of its rendered config, syntax-check the GPU playbook and test its MachineSet
# choice and templates, then run the lint checks of the GitHub workflows (tests/lint.sh).
# Needs docker or podman, and network access to charts.validatedpatterns.io, quay.io, PyPI,
# docker.io and ghcr.io. RENDER_DIR as in scripts/render-charts.sh.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UTILITY_IMAGE="${UTILITY_IMAGE:-quay.io/validatedpatterns/utility-container@sha256:556083f92b08642868ca64ade6cf9553295bd394f7a54d5e10ca12d143907214}"
RENDER_DIR="${RENDER_DIR:-.render}"
case "${RENDER_DIR}" in
  /*) ;;
  *) RENDER_DIR="${REPO_ROOT}/${RENDER_DIR}" ;;
esac
export RENDER_DIR

"${REPO_ROOT}/scripts/render-charts.sh"

if command -v podman >/dev/null 2>&1; then
  ENGINE=(podman run --rm --userns=keep-id --security-opt label=disable)
else
  ENGINE=(docker run --rm --user "$(id -u):$(id -g)")
fi
"${ENGINE[@]}" -e HOME=/tmp -e ANSIBLE_LOCAL_TEMP=/tmp/ansible -e RENDER_DIR="${RENDER_DIR}" \
  -v "${REPO_ROOT}:${REPO_ROOT}" -v "${RENDER_DIR}:${RENDER_DIR}" \
  -w "${REPO_ROOT}" --entrypoint bash "${UTILITY_IMAGE}" -c '
    set -euo pipefail
    ansible-playbook --syntax-check ansible/create-gpu-machineset.yaml
    (cd tests/ansible && ansible-playbook test-gpu-machineset.yaml)
    python3 -m pytest -q -p no:cacheprovider tests/test_spoke.py
  '
"${REPO_ROOT}/tests/lint.sh"
echo "run-offline.sh: OK"
