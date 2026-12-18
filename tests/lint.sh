#!/usr/bin/env bash
# The repository's lint checks with no cluster, at the versions the GitHub workflows use:
#   ansible-lint 26.11.1 with .ansible-lint (.github/workflows/ansible-lint.yml);
#   from super-linter v9.0.0 (.github/workflows/superlinter.yml): black 26.5.1, flake8 7.3.0,
#   ruff 0.16.8 and mypy 2.3.1 on the Python files, hadolint 2.15.1 on the Containerfile and
#   markdownlint-cli 0.49.1 on the Markdown files, each with its settings in .github/linters/,
#   or super-linter's own where the repository has none (flake8: line length 120, E203 off);
#   the clustergroup schema check of .github/workflows/jsonschema.yaml on the merged values
#   files; and a byte-compile of every Python file.
# Super linter's other checks (textlint, gitleaks, trivy, zizmor, actionlint and more) do not
# run here.
#
# It lints a copy of the files git tracks or would track, so a local cache (such as .ansible/)
# cannot hide a missing collection. Run by tests/run-offline.sh. Needs docker or podman, and
# network access to PyPI, docker.io, ghcr.io and raw.githubusercontent.com.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UTILITY_IMAGE="${UTILITY_IMAGE:-quay.io/validatedpatterns/utility-container@sha256:556083f92b08642868ca64ade6cf9553295bd394f7a54d5e10ca12d143907214}"
# hadolint v2.15.1-alpine and markdownlint-cli v0.49.1, pinned by digest (multi-arch indexes).
HADOLINT_IMAGE="docker.io/hadolint/hadolint@sha256:a1d49ae1a4e83c1dbad26b8c1ad7588c8bd1e04f4866b34ad3cac50335198552"
MARKDOWNLINT_IMAGE="ghcr.io/igorshubovych/markdownlint-cli@sha256:905baf9f6bd11da2ede8c394882c616509385f24b8b8d54fff6e111be88f39de"

if command -v podman >/dev/null 2>&1; then
  ENGINE=(podman run --rm --userns=keep-id --security-opt label=disable)
elif command -v docker >/dev/null 2>&1; then
  ENGINE=(docker run --rm --user "$(id -u):$(id -g)")
else
  echo "lint.sh: needs podman or docker" >&2
  exit 2
fi

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
SRC="${WORK}/src"
mkdir -p "${SRC}"
(cd "${REPO_ROOT}" && git ls-files -z --cached --others --exclude-standard \
  | grep -zv '^\.ansible/' | tar --null -T - -cf -) | tar -xf - -C "${SRC}"

"${ENGINE[@]}" -e HOME=/tmp -v "${SRC}:/src" -w /src --entrypoint bash "${UTILITY_IMAGE}" -c '
  set -euo pipefail
  git init -q .
  python3 -m venv /tmp/lint
  export PATH="/tmp/lint/bin:${PATH}"
  /tmp/lint/bin/pip install --quiet --disable-pip-version-check \
    ansible-lint==26.11.1 black==26.5.1 flake8==7.3.0 ruff==0.16.8 mypy==2.3.1 check-jsonschema==0.40.0
  mapfile -t py < <(find . -name "*.py" -not -path "./.git/*" | sort)
  echo "lint.sh: byte-compile"
  python3 -m py_compile "${py[@]}"
  echo "lint.sh: ansible-lint"
  # With no collections, as on the workflow runner: the utility container ships kubernetes.core,
  # which would hide a module that .ansible-lint does not mock.
  mkdir -p /tmp/no-collections
  ANSIBLE_COLLECTIONS_PATH=/tmp/no-collections /tmp/lint/bin/ansible-lint -q
  echo "lint.sh: black"
  /tmp/lint/bin/black --config .github/linters/.python-black --check --quiet "${py[@]}"
  echo "lint.sh: flake8"
  /tmp/lint/bin/flake8 --max-line-length 120 --extend-ignore E203 "${py[@]}"
  echo "lint.sh: ruff"
  /tmp/lint/bin/ruff check --config .github/linters/.ruff.toml --no-cache --quiet "${py[@]}"
  echo "lint.sh: mypy"
  for f in "${py[@]}"; do
    /tmp/lint/bin/mypy --config-file .github/linters/.mypy.ini --cache-dir /dev/null --no-error-summary "$f"
  done
  echo "lint.sh: clustergroup schema"
  schema=https://raw.githubusercontent.com/validatedpatterns/clustergroup-chart/refs/heads/main/values.schema.json
  check() {
    yq eval-all ". as \$item ireduce ({}; . * \$item )" "$@" > /tmp/merged.yaml
    /tmp/lint/bin/check-jsonschema --fill-defaults --schemafile "${schema}" /tmp/merged.yaml
  }
  check values-global.yaml variants/hub/values-hub.yaml
  for cloud in AWS GCP Azure; do
    f="variants/hub/values-${cloud}-group-one.yaml"
    if [[ -f "${f}" ]]; then check values-global.yaml variants/hub/values-group-one.yaml "${f}"; fi
  done
'
echo "lint.sh: hadolint"
"${ENGINE[@]}" -i -v "${SRC}/.github/linters/.hadolint.yaml:/hadolint.yaml:ro" "${HADOLINT_IMAGE}" \
  hadolint --config /hadolint.yaml - < "${SRC}/inference-server/Containerfile"
echo "lint.sh: markdownlint"
mapfile -t md < <(cd "${SRC}" && find . -name "*.md" -not -path "./.git/*" | sort)
"${ENGINE[@]}" -v "${SRC}:/src:ro" -w /src "${MARKDOWNLINT_IMAGE}" -c .github/linters/.markdown-lint.yml "${md[@]}"
echo "lint.sh: OK"
