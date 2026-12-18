#!/usr/bin/env bash
# Render the hub and the group-one spokes the way the clusters render them, with no cluster.
#
# helm runs inside the Validated Patterns utility container, so the host needs only docker
# or podman, plus network access to charts.validatedpatterns.io for the clustergroup and acm
# charts.
#
# Where each render's inputs come from:
#   hub    the patterns operator's list of value files (patterns-operator,
#          internal/controller/argo.go, newApplicationValueFiles with the variants/ layout:
#          values-global.yaml and variants/hub/values-{hub,<Platform>,<Platform>-<version>,
#          <Platform>-hub,<version>-hub,<cluster name>}.yaml), then the hub's
#          clusterGroup.sharedValueFiles, templated; the operator's parameters.
#   spoke  exactly what the hub's ACM policy group-one-clustergroup-policy gives the spoke's
#          clustergroup app: its value files and parameters, read from the acm render by
#          scripts/argo_app_args.py, with the policy's {{ lookup ... }} templates filled in
#          for that spoke (platform, OpenShift version, cluster name, region). That list is
#          values-global.yaml, variants/hub/values-group-one.yaml and the files keyed on the
#          spoke's platform, version and name under variants/hub/; it has no
#          clusterGroup.sharedValueFiles, so nothing under overrides/ reaches a spoke's
#          clustergroup chart.
#   spoke apps  each app as the spoke's clustergroup chart hands it to Argo CD: the value files
#          and parameters of that Application in the spoke render (sharedValueFiles included).
#
# Output, in ${RENDER_DIR:-.render} (relative to the repo root):
#   clustergroup/<case>.yaml        the clustergroup chart (the app of apps) for:
#                                     hub             the hub, on AWS
#                                     hub-gcp         the hub, on Google Cloud
#                                     spoke-aws       a group-one spoke on AWS
#                                     spoke-gcp       a group-one spoke on Google Cloud
#                                     spoke-azure     a group-one spoke on Azure
#                                     spoke-baremetal a group-one spoke on a platform with no
#                                                     GPU machine file (BareMetal)
#                                     spoke-gcp-nomachine
#                                                     a Google Cloud spoke of a fork that deleted
#                                                     variants/hub/values-GCP-group-one.yaml
#                                     spoke-reuse     an AWS spoke of a fork that deleted the GPU
#                                                     operator blocks of values-group-one.yaml and
#                                                     set global.gpuOperators: reuse
#   clustergroup/<case>.valuefiles  the values files that render used (the ones that exist)
#   clustergroup/<case>.listed      spokes only: every file the ACM policy lists, resolved
#   clustergroup-version.yaml       the clustergroup chart version rendered, and the newest one
#                                   main.multiSourceConfig.clusterGroupChartVersion allows
#   acm-version.yaml                the same for the acm chart and the range
#                                   clusterGroup.applications.acm.chartVersion in
#                                   variants/hub/values-hub.yaml allows
#   acm/hub.yaml                    the acm chart as the hub renders it (spoke policies)
#   charts/<chart>-<platform>.yaml  each spoke chart (ray-serve-llm, nfd-config,
#                                   nvidia-gpu-config) as Argo CD renders it on that spoke
#   charts/ray-serve-llm-GCP-cache-node.yaml
#                                   the server chart on Google Cloud with compileCache.mode
#                                   node, which adds the compile-cache volume
#   charts/ray-serve-llm-AWS-keda.yaml, charts/ray-serve-llm-AWS-cache-shared.yaml,
#   charts/nvidia-gpu-config-AWS-time-slicing.yaml
#                                   settings that are off by default: global.scaleOut.mode
#                                   keda, compileCache.mode shared, timeSlicing.enabled
#   charts/ray-serve-llm-AWS-reuse.yaml
#                                   the server chart on the spoke-reuse fork
# and the same pattern installed from a private repository (TOKEN_SECRET, an SSH key;
# README, "Installing from a private fork"):
#   install/public.yaml, install/private.yaml
#                                   the pattern-install chart as `make install` renders
#                                   it, without and with TOKEN_SECRET (the Pattern object)
#   clustergroup/hub-private.yaml, clustergroup/spoke-{aws,gcp,azure}-private.yaml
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
# The clustergroup chart the clusters pull: values-global.yaml asks for
# main.multiSourceConfig.clusterGroupChartVersion "0.9.*", which the operator (hub) and the ACM
# policy (spokes, global.multiSourceTargetRevision) hand to Argo CD, and Argo CD takes the newest
# 0.9.x on charts.validatedpatterns.io. That was 0.9.62 (published 2026-12-17) when this pin was
# set. The renders use the pin, so that they do not change by themselves; the script warns when
# a newer chart in that range is out, and the pin should then follow it.
CLUSTERGROUP_CHART_VERSION="${CLUSTERGROUP_CHART_VERSION:-0.9.62}"
# The acm chart the hub pulls: variants/hub/values-hub.yaml asks for "0.2.*", and 0.2.13 was the
# newest when this pin was set. Pinned and checked the same way as the clustergroup chart.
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
CHART_REPO=https://charts.validatedpatterns.io
rm -rf "${RENDER_DIR:?}/clustergroup" "${RENDER_DIR:?}/charts" "${RENDER_DIR:?}/acm" "${RENDER_DIR:?}/install"
mkdir -p "${RENDER_DIR}/clustergroup" "${RENDER_DIR}/charts" "${RENDER_DIR}/acm" "${RENDER_DIR}/install"
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

# Runs a command up to 3 times, 5 s apart: one slow chart download should not fail the run.
retry() {
  local try
  for try in 1 2 3; do
    if "$@"; then return 0; fi
    echo "retry: attempt ${try} of 3 failed: $*" >&2
    sleep 5
  done
  return 1
}

# The chart the clusters would pull today for a version range, against the pin. Arguments: chart
# name, range, pinned version, the variable that sets the pin, and the output file.
check_pin() {
  local chart="$1" range="$2" pinned="$3" variable="$4" out="$5" newest
  newest="$(retry helm show chart "${chart}" --repo "${CHART_REPO}" --version "${range}" | yq -r '.version')"
  printf 'range: "%s"\nnewest: "%s"\nrendered: "%s"\n' "${range}" "${newest}" "${pinned}" > "${RENDER_DIR}/${out}"
  if [[ "${newest}" != "${pinned}" ]]; then
    echo "WARNING: the clusters would pull ${chart} ${newest} (\"${range}\"), but these" \
      "renders use ${pinned}: set ${variable} in scripts/render-charts.sh" >&2
  fi
}
check_pin clustergroup "$(yq -r '.main.multiSourceConfig.clusterGroupChartVersion' values-global.yaml)" \
  "${CLUSTERGROUP_CHART_VERSION}" CLUSTERGROUP_CHART_VERSION clustergroup-version.yaml
check_pin acm "$(yq -r '.clusterGroup.applications.acm.chartVersion' variants/hub/values-hub.yaml)" \
  "${ACM_CHART_VERSION}" ACM_CHART_VERSION acm-version.yaml

# Each chart is downloaded once, and every render below reads the local copy.
retry helm pull clustergroup --repo "${CHART_REPO}" --version "${CLUSTERGROUP_CHART_VERSION}" \
  --untar --untardir "${WORK}/charts" >/dev/null
retry helm pull acm --repo "${CHART_REPO}" --version "${ACM_CHART_VERSION}" \
  --untar --untardir "${WORK}/charts" >/dev/null

# The OpenShift version of every cluster in the renders.
CLUSTER_VERSION=4.20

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

# The parameters the operator passes to the hub's clustergroup chart (patterns-operator,
# newApplicationParameters) and, through it, to every app on the hub. Sets the array SETS.
operator_sets() {
  local platform="$1" domain="$2"
  SETS=(
    --set "global.repoURL=${REPO_URL}"
    --set "global.originURL=${REPO_URL}"
    --set "global.targetRevision=main"
    --set "global.pattern=${PATTERN}"
    --set-string "global.clusterVersion=${CLUSTER_VERSION}"
    --set "global.clusterPlatform=${platform}"
    --set "global.clusterDomain=${domain}"
    --set "global.localClusterDomain=apps.${domain}"
    --set "global.hubClusterDomain=apps.hub.example.com"
    --set "global.localClusterName=${domain%%.*}"
    --set "global.vpArgoNamespace=vp-gitops"
    --set-string "global.vpNewFolderDir=true"
    --set-string "global.multiSourceSupport=true"
    --set "global.multiSourceRepoUrl=${CHART_REPO}"
    --set "global.multiSourceTargetRevision=${CLUSTERGROUP_CHART_VERSION}"
    # Typed, as Argo CD passes parameters: the string "false" would count as true in the
    # acm chart's {{ if $.Values.global.privateRepo }}.
    --set "global.privateRepo=${PRIVATE_REPO}"
  )
}

# The hub's values files: the operator's list (those that exist; Argo CD skips the others),
# then each clusterGroup.sharedValueFiles entry, templated with helm's own tpl as the operator
# does, kept if the file exists. Sets FILES and FARGS.
hub_value_files() {
  local platform="$1" domain="$2" chart="${WORK}/svf" f
  # The cluster's name, as the operator takes it from the domain. The rendered hub is named
  # hub, so values-<name>.yaml is values-hub.yaml again: listed twice, as on such a cluster.
  local name="${domain%%.*}"
  FILES=()
  for f in values-global.yaml variants/hub/values-hub.yaml "variants/hub/values-${platform}.yaml" \
    "variants/hub/values-${platform}-${CLUSTER_VERSION}.yaml" "variants/hub/values-${platform}-hub.yaml" \
    "variants/hub/values-${CLUSTER_VERSION}-hub.yaml" "variants/hub/values-${name}.yaml"; do
    if [[ -f "${f}" ]]; then FILES+=("${f}"); fi
  done
  FARGS=()
  for f in "${FILES[@]}"; do FARGS+=(-f "${f}"); done
  mkdir -p "${chart}/templates"
  printf 'apiVersion: v2\nname: svf\nversion: 0.0.1\n' > "${chart}/Chart.yaml"
  cat > "${chart}/templates/files.yaml" <<'TPL'
files:
{{- range .Values.clusterGroup.sharedValueFiles }}
  - {{ tpl . $ | quote }}
{{- end }}
TPL
  operator_sets "${platform}" "${domain}"
  helm template svf "${chart}" "${FARGS[@]}" "${SETS[@]}" --show-only templates/files.yaml > "${WORK}/svf.yaml"
  while IFS= read -r f; do
    f="${f#/}"
    if [[ -n "${f}" && -f "${f}" ]]; then FILES+=("${f}") FARGS+=(-f "${f}"); fi
  done < <(yq -r '.files[]' "${WORK}/svf.yaml")
}

render_hub() {
  local name="$1" platform="$2" domain="$3"
  hub_value_files "${platform}" "${domain}"
  operator_sets "${platform}" "${domain}"
  printf '%s\n' "${FILES[@]}" > "${RENDER_DIR}/clustergroup/${name}.valuefiles"
  helm template "${PATTERN}-hub" "${WORK}/charts/clustergroup" \
    "${FARGS[@]}" "${SETS[@]}" > "${RENDER_DIR}/clustergroup/${name}.yaml"
  echo "rendered clustergroup/${name}.yaml with: ${FILES[*]}"
}

# The acm chart as the hub's Argo CD renders it: the policies that put the clustergroup
# chart on every cluster labeled clusterGroup=group-one.
render_acm() {
  local name="$1"
  operator_sets AWS hub.example.com
  helm template acm "${WORK}/charts/acm" \
    --namespace open-cluster-management -f values-global.yaml -f variants/hub/values-hub.yaml \
    "${SETS[@]}" > "${RENDER_DIR}/acm/${name}.yaml"
  echo "rendered acm/${name}.yaml"
}

# helm arguments for one Application (scripts/argo_app_args.py). Sets ARGS and the META_*
# variables; the files used and listed are in ${WORK}/app/.
app_args() {
  rm -rf "${WORK}/app"
  python3 "${REPO_ROOT}/scripts/argo_app_args.py" "$@" --out "${WORK}/app"
  mapfile -d '' -t ARGS < "${WORK}/app/args"
  local k v
  while IFS='=' read -r k v; do printf -v "META_${k^^}" '%s' "${v}"; done < "${WORK}/app/meta"
}

# A group-one spoke's clustergroup chart, from the hub's ACM policy in acm/<acm>.yaml.
# Arguments: case name, platform, cluster name, region, acm render name, and the repository
# root the files are read from (a fork's copy for the fork cases).
render_spoke() {
  local name="$1" platform="$2" cluster="$3" region="$4" acm="$5" root="$6"
  app_args policy "${RENDER_DIR}/acm/${acm}.yaml" group-one --root "${root}" \
    --fact "platform=${platform}" --fact "version=${CLUSTER_VERSION}" \
    --fact "domain=apps.${cluster}.example.com" --fact "region=${region}"
  if [[ "${META_CHART}" != clustergroup || "${META_VERSION}" != "${CLUSTERGROUP_CHART_VERSION}" \
    || "${META_REPO}" != "${CHART_REPO}" ]]; then
    echo "render_spoke: the policy names chart ${META_CHART} ${META_VERSION} from ${META_REPO}" >&2
    return 1
  fi
  cp "${WORK}/app/used" "${RENDER_DIR}/clustergroup/${name}.valuefiles"
  cp "${WORK}/app/listed" "${RENDER_DIR}/clustergroup/${name}.listed"
  helm template "${META_RELEASE}" "${WORK}/charts/clustergroup" \
    --namespace "${META_NAMESPACE}" "${ARGS[@]}" > "${RENDER_DIR}/clustergroup/${name}.yaml"
  echo "rendered clustergroup/${name}.yaml with: $(tr '\n' ' ' < "${WORK}/app/used")"
}

# The spoke charts, as Argo CD renders each app on a spoke: the Application's value files
# (values-global.yaml; files under variants/group-one/, which does not exist, so Argo CD skips
# them; the spoke's sharedValueFiles that exist) and its parameters, the app's overrides
# among them, passed with --set (typed, so "false" is a boolean) unless forceString is set.
# Arguments: the spoke render's case name, a suffix for the output names, the repository root,
# then app names. Extra helm arguments for every chart go in the array CHART_SETS (empty by
# default).
CHART_SETS=()
render_spoke_charts() {
  local spoke="$1" suffix="$2" root="$3" app
  shift 3
  for app in "$@"; do
    app_args app "${RENDER_DIR}/clustergroup/${spoke}.yaml" "${app}" --root "${root}"
    helm lint --strict "${root}/${META_PATH}" --namespace "${META_NAMESPACE}" "${ARGS[@]}" \
      "${CHART_SETS[@]}" >/dev/null
    helm template "${META_RELEASE}" "${root}/${META_PATH}" --namespace "${META_NAMESPACE}" "${ARGS[@]}" \
      "${CHART_SETS[@]}" > "${RENDER_DIR}/charts/${app}${suffix}.yaml"
  done
  echo "rendered charts/<app>${suffix}.yaml for $* with: $(tr '\n' ' ' < "${WORK}/app/used")"
}

# A fork of this repository: a copy of the files the clusters read, for the cases that show
# what a documented edit in a fork does. Sets FORK.
make_fork() {
  FORK="${WORK}/fork-$1"
  mkdir -p "${FORK}"
  cp -r values-global.yaml variants overrides charts "${FORK}/"
}

render_hub hub AWS hub.example.com
render_hub hub-gcp GCP hub.example.com
render_acm hub

render_spoke spoke-aws AWS spoke1 us-east-1 hub "${REPO_ROOT}"
render_spoke spoke-gcp GCP spoke2 us-central1 hub "${REPO_ROOT}"
render_spoke spoke-azure Azure spoke3 eastus hub "${REPO_ROOT}"
render_spoke spoke-baremetal BareMetal spoke4 "" hub "${REPO_ROOT}"
for platform in AWS GCP Azure; do
  spoke="spoke-${platform,,}"
  render_spoke_charts "${spoke}" "-${platform}" "${REPO_ROOT}" ray-serve-llm nfd-config nvidia-gpu-config
done
# The compile caches on a volume too, to check that volume's disk class on Google Cloud
# (overrides/values-GCP.yaml).
CHART_SETS=(--set compileCache.mode=node)
render_spoke_charts spoke-gcp -GCP-cache-node "${REPO_ROOT}" ray-serve-llm
# Settings that are off by default, each rendered once so their objects are checked: the keda
# scale-out (the chart supports it; the pattern does not install the autoscaler), a compile
# cache shared by every server pod, and GPU time-slicing.
CHART_SETS=(--set global.scaleOut.mode=keda)
render_spoke_charts spoke-aws -AWS-keda "${REPO_ROOT}" ray-serve-llm
CHART_SETS=(--set compileCache.mode=shared)
render_spoke_charts spoke-aws -AWS-cache-shared "${REPO_ROOT}" ray-serve-llm
CHART_SETS=(--set timeSlicing.enabled=true)
render_spoke_charts spoke-aws -AWS-time-slicing "${REPO_ROOT}" nvidia-gpu-config
CHART_SETS=()

# A fork that turns the GPU machine off on Google Cloud spokes (README, "Remove the GPU machine").
make_fork nomachine
rm -f "${FORK}/variants/hub/values-GCP-group-one.yaml"
render_spoke spoke-gcp-nomachine GCP spoke2 us-central1 hub "${FORK}"

# A fork whose spokes already run both GPU operators (README, "Reuse the spokes' GPU
# operators"): the blocks marked in variants/hub/values-group-one.yaml deleted, and
# global.gpuOperators set to reuse.
make_fork reuse
yq -i 'del(.clusterGroup.namespaces."openshift-nfd") | del(.clusterGroup.namespaces."nvidia-gpu-operator")
  | del(.clusterGroup.subscriptions.nfd) | del(.clusterGroup.subscriptions.nvidia)
  | del(.clusterGroup.applications."nfd-config") | del(.clusterGroup.applications."nvidia-gpu-config")' \
  "${FORK}/variants/hub/values-group-one.yaml"
yq -i '.global.gpuOperators = "reuse"' "${FORK}/values-global.yaml"
render_spoke spoke-reuse AWS spoke1 us-east-1 hub "${FORK}"
render_spoke_charts spoke-reuse -AWS-reuse "${FORK}" ray-serve-llm

# ---- the same pattern from a private repository ---------------------------------------------
# The pattern-install chart as `make install` renders it (rhvp.cluster_utils install_settings:
# -f values-global.yaml, the remote URL and branch, and with TOKEN_SECRET the Secret's name
# and namespace), which makes the Pattern object the operator reads.
retry helm pull oci://quay.io/validatedpatterns/pattern-install --version "${PATTERN_INSTALL_CHART_VERSION}" \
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
render_hub hub-private AWS hub.example.com
render_acm hub-private
render_spoke spoke-aws-private AWS spoke1 us-east-1 hub-private "${REPO_ROOT}"
render_spoke spoke-gcp-private GCP spoke2 us-central1 hub-private "${REPO_ROOT}"
render_spoke spoke-azure-private Azure spoke3 eastus hub-private "${REPO_ROOT}"
render_spoke_charts spoke-gcp-private -GCP-private "${REPO_ROOT}" ray-serve-llm
repo_mode public

echo "render-charts.sh: OK, output in ${RENDER_DIR}"
