#!/usr/bin/env bash
# Render the hub and the group-one spokes the way the clusters render them, with no cluster.
#
# helm runs inside the Validated Patterns utility container, so the host needs only docker
# or podman, plus network access to charts.validatedpatterns.io for the clustergroup and acm
# charts. Every render gets the values the operator (hub) or the ACM policy (spokes) injects:
# repo URL, branch, platform, OpenShift version, cluster domains.
#
# Output, in ${RENDER_DIR:-.render} (relative to the repo root):
#   clustergroup/<case>.yaml        the clustergroup chart (the app of apps) for:
#                                     hub          the hub, on AWS
#                                     spoke-aws    a group-one spoke on AWS
#                                     spoke-gcp    a group-one spoke on Google Cloud
#                                     spoke-azure  a group-one spoke on Azure (no GPU machine job)
#                                     spoke-none   a spoke on AWS with global.gpuMachineSet=none
#                                     spoke-reuse  a spoke on AWS with global.gpuOperators=reuse
#   clustergroup/<case>.valuefiles  the values files used for that case
#   acm/hub.yaml                    the acm chart as the hub renders it (spoke policies)
#   charts/<chart>-<platform>.yaml  each spoke chart (ray-serve-llm, nfd-config,
#                                   nvidia-gpu-config) as Argo CD renders it on a spoke
#
# Any helm error fails the script. tests/test_spoke.py checks the output.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# The utility container's v1.0.5 release, pinned by digest (a latest digest is deleted
# once latest is rebuilt).
UTILITY_IMAGE="${UTILITY_IMAGE:-quay.io/validatedpatterns/utility-container@sha256:556083f92b08642868ca64ade6cf9553295bd394f7a54d5e10ca12d143907214}"
CLUSTERGROUP_CHART_VERSION="${CLUSTERGROUP_CHART_VERSION:-0.9.58}"
ACM_CHART_VERSION="${ACM_CHART_VERSION:-0.2.13}"
RENDER_DIR="${RENDER_DIR:-.render}"
case "${RENDER_DIR}" in
  /*) ;;
  *) RENDER_DIR="${REPO_ROOT}/${RENDER_DIR}" ;;
esac

if [[ "${RHVP_RENDER_INSIDE:-}" != "1" ]]; then
  if command -v podman >/dev/null 2>&1; then
    ENGINE=(podman run --rm --userns=keep-id --security-opt label=disable)
  elif command -v docker >/dev/null 2>&1; then
    ENGINE=(docker run --rm --user "$(id -u):$(id -g)")
  else
    echo "render-charts.sh: needs podman or docker" >&2
    exit 2
  fi
  mkdir -p "${RENDER_DIR}"
  exec "${ENGINE[@]}" \
    -e HOME=/tmp \
    -e RHVP_RENDER_INSIDE=1 \
    -e RENDER_DIR="${RENDER_DIR}" \
    -e CLUSTERGROUP_CHART_VERSION="${CLUSTERGROUP_CHART_VERSION}" \
    -e ACM_CHART_VERSION="${ACM_CHART_VERSION}" \
    -v "${REPO_ROOT}:${REPO_ROOT}" \
    -v "${RENDER_DIR}:${RENDER_DIR}" \
    -w "${REPO_ROOT}" \
    --entrypoint bash \
    "${UTILITY_IMAGE}" "${REPO_ROOT}/scripts/render-charts.sh"
fi

cd "${REPO_ROOT}"
PATTERN="$(yq -r '.global.pattern' values-global.yaml)"
REPO_URL="https://github.com/example/${PATTERN}.git"
rm -rf "${RENDER_DIR:?}/clustergroup" "${RENDER_DIR:?}/charts" "${RENDER_DIR:?}/acm"
mkdir -p "${RENDER_DIR}/clustergroup" "${RENDER_DIR}/charts" "${RENDER_DIR}/acm"
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

# Values the operator (hub) or the ACM policy (spokes, acm chart _helpers.tpl,
# acm.app.policies.helmparameters) passes to the clustergroup chart and, through it, to
# every app. On a spoke, clusterPlatform, clusterVersion and the domains are the spoke's
# own. Sets the array SETS.
operator_sets() {
  local platform="$1" domain="$2"
  SETS=(
    --set "global.repoURL=${REPO_URL}"
    --set "global.originURL=${REPO_URL}"
    --set "global.targetRevision=main"
    --set "global.pattern=${PATTERN}"
    --set-string "global.clusterVersion=4.20"
    --set "global.clusterPlatform=${platform}"
    --set "global.clusterDomain=${domain}"
    --set "global.localClusterDomain=apps.${domain}"
    --set "global.hubClusterDomain=apps.hub.example.com"
    --set "global.localClusterName=${domain%%.*}"
    --set "global.vpArgoNamespace=vp-gitops"
    --set-string "global.vpNewFolderDir=true"
    --set-string "global.multiSourceSupport=true"
    --set "global.multiSourceRepoUrl=https://charts.validatedpatterns.io"
    --set "global.multiSourceTargetRevision=${CLUSTERGROUP_CHART_VERSION}"
    --set-string "global.privateRepo=false"
  )
}

# The values files for one cluster group: global, the group's file, then each
# clusterGroup.sharedValueFiles entry, templated with helm's own tpl and kept only if the
# file exists (Argo CD skips missing value files). Sets FILES and FARGS.
value_files() {
  local group="$1" platform="$2" domain="$3"; shift 3
  local chart="${WORK}/svf" f
  mkdir -p "${chart}/templates"
  printf 'apiVersion: v2\nname: svf\nversion: 0.0.1\n' > "${chart}/Chart.yaml"
  cat > "${chart}/templates/files.yaml" <<'TPL'
files:
{{- range .Values.clusterGroup.sharedValueFiles }}
  - {{ tpl . $ | quote }}
{{- end }}
TPL
  operator_sets "${platform}" "${domain}"
  helm template svf "${chart}" -f values-global.yaml -f "variants/hub/values-${group}.yaml" \
    "${SETS[@]}" "$@" --show-only templates/files.yaml > "${WORK}/svf.yaml"
  FILES=(values-global.yaml "variants/hub/values-${group}.yaml")
  while IFS= read -r f; do
    f="${f#/}"
    if [[ -n "${f}" && -f "${f}" ]]; then FILES+=("${f}"); fi
  done < <(yq -r '.files[]' "${WORK}/svf.yaml")
  FARGS=()
  for f in "${FILES[@]}"; do FARGS+=(-f "${f}"); done
}

render_clustergroup() {
  local name="$1" group="$2" platform="$3" domain="$4"; shift 4
  value_files "${group}" "${platform}" "${domain}" "$@"
  operator_sets "${platform}" "${domain}"
  printf '%s\n' "${FILES[@]}" > "${RENDER_DIR}/clustergroup/${name}.valuefiles"
  helm template "${PATTERN}-${group}" clustergroup \
    --repo https://charts.validatedpatterns.io --version "${CLUSTERGROUP_CHART_VERSION}" \
    "${FARGS[@]}" "${SETS[@]}" "$@" > "${RENDER_DIR}/clustergroup/${name}.yaml"
  echo "rendered clustergroup/${name}.yaml with: ${FILES[*]}"
}

render_clustergroup hub hub AWS hub.example.com
render_clustergroup spoke-aws group-one AWS spoke1.example.com
render_clustergroup spoke-gcp group-one GCP spoke2.example.com
render_clustergroup spoke-azure group-one Azure spoke3.example.com
render_clustergroup spoke-none group-one AWS spoke1.example.com --set global.gpuMachineSet=none
render_clustergroup spoke-reuse group-one AWS spoke1.example.com --set global.gpuOperators=reuse

# The acm chart as the hub's Argo CD renders it: the policies that put the clustergroup
# chart on every cluster labeled clusterGroup=group-one.
operator_sets AWS hub.example.com
helm template acm acm --repo https://charts.validatedpatterns.io --version "${ACM_CHART_VERSION}" \
  --namespace open-cluster-management -f values-global.yaml -f variants/hub/values-hub.yaml \
  "${SETS[@]}" > "${RENDER_DIR}/acm/hub.yaml"
echo "rendered acm/hub.yaml"

# The spoke charts, as Argo CD renders each app on a group-one spoke. The clustergroup chart
# gives each app values-global.yaml, files under variants/<its own group name>/ (here
# variants/group-one/, which does not exist, so Argo CD skips them: the group's file lives in
# variants/hub/, where the hub's acm chart reads it), the sharedValueFiles that exist, and
# the app's overrides from variants/hub/values-group-one.yaml as parameters, which Argo CD
# passes with --set (typed, so "false" is a boolean) unless forceString is set.
for platform in AWS GCP; do
  value_files group-one "${platform}" spoke.example.com
  operator_sets "${platform}" spoke.example.com
  FARGS=()
  for f in "${FILES[@]}"; do
    [[ "${f}" == variants/* ]] || FARGS+=(-f "${f}")
  done
  for entry in ray-serve-llm:vllm-inference nfd-config:openshift-nfd nvidia-gpu-config:nvidia-gpu-operator; do
    chart="${entry%%:*}" ns="${entry#*:}"
    OVR=()
    while IFS=$'\t' read -r k v; do
      [[ -n "${k}" ]] && OVR+=(--set "${k}=${v}")
    done < <(yq -r ".clusterGroup.applications.\"${chart}\".overrides // [] | .[] | [.name, .value] | @tsv" \
      variants/hub/values-group-one.yaml)
    helm lint --strict "charts/all/${chart}" --namespace "${ns}" "${FARGS[@]}" "${SETS[@]}" "${OVR[@]}" >/dev/null
    helm template "${chart}" "charts/all/${chart}" --namespace "${ns}" "${FARGS[@]}" "${SETS[@]}" "${OVR[@]}" \
      > "${RENDER_DIR}/charts/${chart}-${platform}.yaml"
  done
  echo "rendered charts/*-${platform}.yaml with: ${FARGS[*]}"
done

echo "render-charts.sh: OK, output in ${RENDER_DIR}"
