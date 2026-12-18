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
#                                     hub-gcp      the hub, on Google Cloud
#                                     spoke-aws    a group-one spoke on AWS
#                                     spoke-gcp    a group-one spoke on Google Cloud
#                                     spoke-azure  a group-one spoke on Azure
#                                     spoke-none   a spoke on AWS with global.gpuMachineSet=none
#                                     spoke-reuse  a spoke on AWS with global.gpuOperators=reuse
#   clustergroup/<case>.valuefiles  the values files used for that case
#   acm/hub.yaml                    the acm chart as the hub renders it (spoke policies)
#   charts/<chart>-<platform>.yaml  each spoke chart (ray-serve-llm, nfd-config,
#                                   nvidia-gpu-config) as Argo CD renders it on a spoke
#   charts/ray-serve-llm-GCP-cache-node.yaml
#                                   the server chart on Google Cloud with compileCache.mode
#                                   node, which adds the compile-cache volume
# and the same pattern installed from a private repository (TOKEN_SECRET, an SSH key;
# README, "Installing from a private fork"):
#   install/public.yaml, install/private.yaml
#                                   the pattern-install chart as `make install` renders
#                                   it, without and with TOKEN_SECRET (the Pattern object)
#   clustergroup/hub-private.yaml, clustergroup/spoke-gcp-private.yaml
#   acm/hub-private.yaml            the spoke policies that copy the repository Secret
#   charts/ray-serve-llm-GCP-private.yaml
#                                   the server chart with the build's SSH key from Vault
#
# Any helm error fails the script. tests/test_spoke.py checks the output.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# The utility container's v1.0.5 release, pinned by digest (a latest digest is deleted
# once latest is rebuilt).
UTILITY_IMAGE="${UTILITY_IMAGE:-quay.io/validatedpatterns/utility-container@sha256:556083f92b08642868ca64ade6cf9553295bd394f7a54d5e10ca12d143907214}"
CLUSTERGROUP_CHART_VERSION="${CLUSTERGROUP_CHART_VERSION:-0.9.58}"
ACM_CHART_VERSION="${ACM_CHART_VERSION:-0.2.13}"
# The chart `make install` renders (oci://quay.io/validatedpatterns/pattern-install, newest
# at install time); pinned here so the renders do not change by themselves.
PATTERN_INSTALL_CHART_VERSION="${PATTERN_INSTALL_CHART_VERSION:-0.0.20}"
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
    -e PATTERN_INSTALL_CHART_VERSION="${PATTERN_INSTALL_CHART_VERSION}" \
    -v "${REPO_ROOT}:${REPO_ROOT}" \
    -v "${RENDER_DIR}:${RENDER_DIR}" \
    -w "${REPO_ROOT}" \
    --entrypoint bash \
    "${UTILITY_IMAGE}" "${REPO_ROOT}/scripts/render-charts.sh"
fi

cd "${REPO_ROOT}"
PATTERN="$(yq -r '.global.pattern' values-global.yaml)"
rm -rf "${RENDER_DIR:?}/clustergroup" "${RENDER_DIR:?}/charts" "${RENDER_DIR:?}/acm" "${RENDER_DIR:?}/install"
mkdir -p "${RENDER_DIR}/clustergroup" "${RENDER_DIR}/charts" "${RENDER_DIR}/acm" "${RENDER_DIR}/install"
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

# public: the repository URL as `make install` sends it without TOKEN_SECRET (HTTPS).
# private: installed with TOKEN_SECRET, which keeps the SSH form of the git remote; the
# operator then sets global.privateRepo to true on the hub, and the ACM policies pass it
# to the spokes. TOKEN_SECRET and TOKEN_NAMESPACE as in values-secret.yaml.template.
# Sets REPO_URL and PRIVATE_REPO.
TOKEN_SECRET=private-repo
TOKEN_NAMESPACE=openshift-operators
repo_mode() {
  case "$1" in
    public) REPO_URL="https://github.com/example/${PATTERN}.git" PRIVATE_REPO=false ;;
    private) REPO_URL="git@github.com:example/${PATTERN}.git" PRIVATE_REPO=true ;;
    *) echo "repo_mode: public or private, not $1" >&2; return 2 ;;
  esac
}
repo_mode public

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
    # Typed, as Argo CD passes parameters: the string "false" would count as true in the
    # acm chart's {{ if $.Values.global.privateRepo }}.
    --set "global.privateRepo=${PRIVATE_REPO}"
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
render_clustergroup hub-gcp hub GCP hub.example.com
render_clustergroup spoke-aws group-one AWS spoke1.example.com
render_clustergroup spoke-gcp group-one GCP spoke2.example.com
render_clustergroup spoke-azure group-one Azure spoke3.example.com
render_clustergroup spoke-none group-one AWS spoke1.example.com --set global.gpuMachineSet=none
render_clustergroup spoke-reuse group-one AWS spoke1.example.com --set global.gpuOperators=reuse

# The acm chart as the hub's Argo CD renders it: the policies that put the clustergroup
# chart on every cluster labeled clusterGroup=group-one.
render_acm() {
  local name="$1"
  operator_sets AWS hub.example.com
  helm template acm acm --repo https://charts.validatedpatterns.io --version "${ACM_CHART_VERSION}" \
    --namespace open-cluster-management -f values-global.yaml -f variants/hub/values-hub.yaml \
    "${SETS[@]}" > "${RENDER_DIR}/acm/${name}.yaml"
  echo "rendered acm/${name}.yaml"
}
render_acm hub

# The spoke charts, as Argo CD renders each app on a group-one spoke. The clustergroup chart
# gives each app values-global.yaml, files under variants/<its own group name>/ (here
# variants/group-one/, which does not exist, so Argo CD skips them: the group's file lives in
# variants/hub/, where the hub's acm chart reads it), the sharedValueFiles that exist, and
# the app's overrides from variants/hub/values-group-one.yaml as parameters, which Argo CD
# passes with --set (typed, so "false" is a boolean) unless forceString is set.
# Arguments: platform, a suffix for the output names, then chart:namespace entries. Extra
# helm arguments for every chart go in the array CHART_SETS (empty by default).
CHART_SETS=()
render_spoke_charts() {
  local platform="$1" suffix="$2" entry chart ns f k v
  shift 2
  value_files group-one "${platform}" spoke.example.com
  operator_sets "${platform}" spoke.example.com
  FARGS=()
  for f in "${FILES[@]}"; do
    [[ "${f}" == variants/* ]] || FARGS+=(-f "${f}")
  done
  for entry in "$@"; do
    chart="${entry%%:*}" ns="${entry#*:}"
    OVR=()
    while IFS=$'\t' read -r k v; do
      [[ -n "${k}" ]] && OVR+=(--set "${k}=${v}")
    done < <(yq -r ".clusterGroup.applications.\"${chart}\".overrides // [] | .[] | [.name, .value] | @tsv" \
      variants/hub/values-group-one.yaml)
    helm lint --strict "charts/all/${chart}" --namespace "${ns}" "${FARGS[@]}" "${SETS[@]}" "${OVR[@]}" \
      "${CHART_SETS[@]}" >/dev/null
    helm template "${chart}" "charts/all/${chart}" --namespace "${ns}" "${FARGS[@]}" "${SETS[@]}" "${OVR[@]}" \
      "${CHART_SETS[@]}" > "${RENDER_DIR}/charts/${chart}-${platform}${suffix}.yaml"
  done
  echo "rendered charts/*-${platform}${suffix}.yaml with: ${FARGS[*]}"
}
for platform in AWS GCP Azure; do
  render_spoke_charts "${platform}" "" \
    ray-serve-llm:vllm-inference nfd-config:openshift-nfd nvidia-gpu-config:nvidia-gpu-operator
done
# The compile caches on a volume too, to check that volume's disk class on Google Cloud
# (overrides/values-GCP.yaml).
CHART_SETS=(--set compileCache.mode=node)
render_spoke_charts GCP -cache-node ray-serve-llm:vllm-inference
CHART_SETS=()

# ---- the same pattern from a private repository ---------------------------------------------
# The pattern-install chart as `make install` renders it (rhvp.cluster_utils install_settings:
# -f values-global.yaml, the remote URL and branch, and with TOKEN_SECRET the Secret's name
# and namespace), which makes the Pattern object the operator reads.
helm pull oci://quay.io/validatedpatterns/pattern-install --version "${PATTERN_INSTALL_CHART_VERSION}" \
  --untar --untardir "${WORK}" >/dev/null
render_install() {
  local name="$1"
  shift
  helm template "${PATTERN}" "${WORK}/pattern-install" -f values-global.yaml \
    --set "main.git.repoURL=${REPO_URL}" --set main.git.revision=main "$@" > "${RENDER_DIR}/install/${name}.yaml"
  echo "rendered install/${name}.yaml"
}
render_install public
repo_mode private
render_install private --set "main.tokenSecret=${TOKEN_SECRET}" --set "main.tokenSecretNamespace=${TOKEN_NAMESPACE}"
render_clustergroup hub-private hub AWS hub.example.com
render_clustergroup spoke-gcp-private group-one GCP spoke2.example.com
render_acm hub-private
render_spoke_charts GCP -private ray-serve-llm:vllm-inference
repo_mode public

echo "render-charts.sh: OK, output in ${RENDER_DIR}"
