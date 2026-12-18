"""Checks of the hub and spoke renders made by scripts/render-charts.sh.

Run tests/run-offline.sh, which renders first and then runs these inside the Validated
Patterns utility container (it has helm, yq, ansible, PyYAML and pytest).
"""

import fnmatch
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
RENDER = Path(os.environ.get("RENDER_DIR", REPO / ".render"))


def docs(rel):
    path = RENDER / rel
    if not path.exists():
        # A failure, not a skip: a render case dropped from render-charts.sh must not pass.
        pytest.fail(f"{rel} not rendered; run tests/run-offline.sh")
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def by_kind(ds, kind):
    return {d["metadata"]["name"]: d for d in ds if d["kind"] == kind}


def imperative_jobs(ds):
    cronjobs = [
        d
        for d in ds
        if d["kind"] == "CronJob" and d["metadata"]["name"] == "imperative-cronjob"
    ]
    assert len(cronjobs) == 1
    spec = cronjobs[0]["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    containers = spec.get("initContainers", []) + spec.get("containers", [])
    return {
        c["name"]: c
        for c in containers
        if c["name"] not in ("fetch-ca", "git-init", "done")
    }


def values(rel):
    return yaml.safe_load((REPO / rel).read_text())


GPU_OBJECTS = {
    ("Namespace", "openshift-nfd"),
    ("Namespace", "nvidia-gpu-operator"),
    ("Subscription", "nfd"),
    ("Subscription", "gpu-operator-certified"),
    ("Application", "nfd-config"),
    ("Application", "nvidia-gpu-config"),
}


# The group-one spokes render-charts.sh renders from the hub's ACM policy, with their platform
# (Infrastructure spec.platformSpec.type).
SPOKES = {
    "spoke-aws": "AWS",
    "spoke-gcp": "GCP",
    "spoke-azure": "Azure",
    "spoke-aws-private": "AWS",
    "spoke-gcp-private": "GCP",
    "spoke-azure-private": "Azure",
}
PLATFORMS = ["AWS", "GCP", "Azure"]
# The GPU machine job's playbook per cloud (variants/hub/values-<Platform>-group-one.yaml).
GPU_PLAYBOOK = {
    "AWS": "rhvp.cluster_utils.create_machineset",
    "GCP": "ansible/create-gpu-machineset.yaml",
    "Azure": "ansible/create-gpu-machineset.yaml",
}


def kinds_names(ds):
    return {(d["kind"], d["metadata"]["name"]) for d in ds}


def app_helm(app):
    """The helm block of an Argo CD Application, single- or multi-source."""
    sources = app["spec"].get("sources") or [app["spec"]["source"]]
    (helm,) = [s["helm"] for s in sources if "helm" in s]
    return helm


def app_params(app):
    """Helm parameters of an Argo CD Application, single- or multi-source."""
    return {p["name"]: p["value"] for p in app_helm(app).get("parameters", [])}


# The private-repository install (scripts/render-charts.sh, repo_mode private): the names
# in values-secret.yaml.template and in charts/all/ray-serve-llm/values.yaml.
TOKEN_SECRET = "private-repo"
TOKEN_NAMESPACE = "openshift-operators"
PRIVATE_BUILD_SECRET = "private-repo-ssh"
REPO_CREDENTIALS = "vp-private-repo-credentials"  # the framework's copy for Argo CD
VP_ARGO_NAMESPACE = "vp-gitops"  # global.vpArgoNamespace in the renders


# ---- the hub ------------------------------------------------------------------------------

HUBS = ["hub", "hub-gcp", "hub-private"]


@pytest.mark.parametrize("case", HUBS)
def test_hub_runs_no_gpu_and_no_server(case):
    ds = docs(f"clustergroup/{case}.yaml")
    names = kinds_names(ds)
    assert ("Application", "acm") in names
    assert ("Application", "vault") in names
    assert ("Application", "ray-serve-llm") not in names
    assert not (GPU_OBJECTS & names)
    assert set(imperative_jobs(ds)) == {"hello-world"}


@pytest.mark.parametrize("case", HUBS)
def test_hub_loads_no_group_one_file(case):
    # The operator gives the hub variants/hub/values-{hub,<Platform>,<Platform>-hub,...}.yaml;
    # the group-one files, the per-cloud GPU machine files included, reach spokes only.
    files = (RENDER / "clustergroup" / f"{case}.valuefiles").read_text().split()
    assert files[:2] == ["values-global.yaml", "variants/hub/values-hub.yaml"]
    assert not [f for f in files if "group-one" in f]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_no_platform_file_in_the_hub_folder(platform):
    # variants/hub/values-<Platform>.yaml would reach the hub too (the operator lists it), and
    # every spoke of every group on that platform (the ACM policy lists it): the GPU machine
    # files are keyed on the group, values-<Platform>-group-one.yaml.
    assert not (REPO / "variants" / "hub" / f"values-{platform}.yaml").exists()


def test_hub_policies_target_group_one():
    ds = docs("acm/hub.yaml")
    placements = by_kind(ds, "Placement")
    assert "group-one-placement" in placements
    selector = placements["group-one-placement"]["spec"]["predicates"][0][
        "requiredClusterSelector"
    ]
    assert selector["labelSelector"]["matchLabels"] == {"clusterGroup": "group-one"}


def test_name_length_limit():
    # The installer refuses len(pattern) + 2 * len(cluster group) >= 47.
    pattern = values("values-global.yaml")["global"]["pattern"]
    for group in ("hub", "group-one"):
        assert len(pattern) + 2 * len(group) < 47, group


@pytest.mark.parametrize("chart", ["clustergroup", "acm"])
def test_renders_use_a_chart_the_clusters_can_pull(chart):
    # values-global.yaml (clustergroup) and variants/hub/values-hub.yaml (acm) ask for a version
    # range ("0.9.*", "0.2.*"); the clusters pull the newest chart in it, and render-charts.sh
    # warns when its pin is older than that.
    path = RENDER / f"{chart}-version.yaml"
    if not path.exists():
        pytest.fail(f"{chart}-version.yaml not rendered; run tests/run-offline.sh")
    versions = yaml.safe_load(path.read_text())
    if chart == "clustergroup":
        wanted = values("values-global.yaml")["main"]["multiSourceConfig"][
            "clusterGroupChartVersion"
        ]
    else:
        wanted = values("variants/hub/values-hub.yaml")["clusterGroup"]["applications"][
            "acm"
        ]["chartVersion"]
    assert versions["range"] == wanted
    assert fnmatch.fnmatch(versions["rendered"], versions["range"])
    assert fnmatch.fnmatch(versions["newest"], versions["range"])


# ---- the spokes ---------------------------------------------------------------------------
# A spoke's clustergroup app is made by the hub's ACM policy, not by the operator: it gets the
# value files the acm chart lists (values-global.yaml, variants/hub/values-group-one.yaml and
# files keyed on the spoke's platform, version and name under variants/hub/), and never the
# group's clusterGroup.sharedValueFiles. render-charts.sh renders the spokes from that policy.


@pytest.mark.parametrize("case", SPOKES)
def test_spoke_files_come_from_the_acm_policy(case):
    platform = SPOKES[case]
    listed = (RENDER / "clustergroup" / f"{case}.listed").read_text().split()
    assert listed[:2] == ["values-global.yaml", "variants/hub/values-group-one.yaml"]
    assert f"variants/hub/values-{platform}-group-one.yaml" in listed
    assert all(f.startswith("variants/hub/") for f in listed[1:])
    assert not [f for f in listed if f.startswith("overrides/")]
    used = (RENDER / "clustergroup" / f"{case}.valuefiles").read_text().split()
    assert used == [
        "values-global.yaml",
        "variants/hub/values-group-one.yaml",
        f"variants/hub/values-{platform}-group-one.yaml",
    ]


@pytest.mark.parametrize("case", [*SPOKES, "spoke-baremetal", "spoke-gcp-nomachine"])
def test_spoke_gets_server_and_gpu_operators(case):
    ds = docs(f"clustergroup/{case}.yaml")
    names = kinds_names(ds)
    assert ("Application", "ray-serve-llm") in names
    assert ("Namespace", "vllm-inference") in names
    assert ("AppProject", "vllm-inference") in names
    assert GPU_OBJECTS <= names
    # Spokes read secrets from the hub's Vault: no Vault of their own.
    assert ("Application", "vault") not in names
    assert ("Application", "acm") not in names


def test_gpu_operator_namespace_is_scraped_by_cluster_monitoring():
    ns = by_kind(docs("clustergroup/spoke-gcp.yaml"), "Namespace")[
        "nvidia-gpu-operator"
    ]
    assert ns["metadata"]["labels"]["openshift.io/cluster-monitoring"] == "true"


def test_spoke_reuse_installs_no_gpu_operator():
    # A fork that deleted the GPU operator blocks of variants/hub/values-group-one.yaml.
    ds = docs("clustergroup/spoke-reuse.yaml")
    names = kinds_names(ds)
    assert ("Application", "ray-serve-llm") in names
    assert not (GPU_OBJECTS & names)
    # The server chart accepts global.gpuOperators: reuse.
    assert ("Deployment", "ray-serve-llm") in kinds_names(
        docs("charts/ray-serve-llm-AWS-reuse.yaml")
    )


def test_gpu_operators_switch_matches_the_group_file():
    # global.gpuOperators no longer picks a file: it says what variants/hub/values-group-one.yaml
    # holds, and the server and nvidia-gpu-config charts read it.
    group = values("variants/hub/values-group-one.yaml")["clusterGroup"]
    assert values("values-global.yaml")["global"]["gpuOperators"] == "install"
    assert {"openshift-nfd", "nvidia-gpu-operator"} <= set(group["namespaces"])
    assert {"nfd", "nvidia"} <= set(group["subscriptions"])
    assert {"nfd-config", "nvidia-gpu-config"} <= set(group["applications"])
    # Nothing reads a GPU machine switch any more: the per-cloud files decide.
    assert "gpuMachineSet" not in values("values-global.yaml")["global"]


@pytest.mark.parametrize("case", [*SPOKES, "spoke-reuse"])
def test_gpu_machine_job_per_cloud(case):
    platform = SPOKES.get(case, "AWS")
    jobs = imperative_jobs(docs(f"clustergroup/{case}.yaml"))
    assert list(jobs) == ["hello-world", "create-gpu-machineset"]
    assert GPU_PLAYBOOK[platform] in jobs["create-gpu-machineset"]["command"]


@pytest.mark.parametrize("case", ["spoke-baremetal", "spoke-gcp-nomachine"])
def test_no_gpu_machine_job(case):
    # No file for the platform (BareMetal), or a fork that deleted it: no job, and the
    # imperative job keeps the framework's read-only role.
    ds = docs(f"clustergroup/{case}.yaml")
    assert list(imperative_jobs(ds)) == ["hello-world"]
    role = by_kind(ds, "ClusterRole")["imperative-cluster-role"]
    assert not any(
        "machinesets" in r["resources"] and "*" in r["verbs"] for r in role["rules"]
    )


@pytest.mark.parametrize("case", SPOKES)
def test_imperative_role_can_write_machinesets(case):
    role = by_kind(docs(f"clustergroup/{case}.yaml"), "ClusterRole")[
        "imperative-cluster-role"
    ]
    assert any(
        "machinesets" in r["resources"] and "*" in r["verbs"] for r in role["rules"]
    )
    # The jobs read Infrastructure and MachineSets and apply MachineSets: no other write.
    writes = [r for r in role["rules"] if set(r["verbs"]) - {"get", "list", "watch"}]
    assert [r["resources"] for r in writes] == [["machinesets"]]


@pytest.mark.parametrize("case", SPOKES)
def test_server_app_overrides(case):
    app = by_kind(docs(f"clustergroup/{case}.yaml"), "Application")["ray-serve-llm"]
    params = app_params(app)
    assert params["hfmodel.key"] == "secret/data/global/hfmodel"
    # The chart has no rebuild-on-commit job here, so nothing turns it off.
    assert "rebuildOnCommit.enabled" not in params
    assert app["spec"]["syncPolicy"]["automated"] == {}
    assert app["spec"]["syncPolicy"]["retry"]["limit"] == 20
    ignored = app["spec"]["ignoreDifferences"]
    assert any(i.get("kind") == "Deployment" for i in ignored)
    assert any(i.get("kind") == "BuildConfig" for i in ignored)


# ---- the server chart on a spoke ----------------------------------------------------------


@pytest.mark.parametrize("platform", ["AWS", "GCP", "Azure"])
def test_server_chart_on_spoke(platform):
    ds = docs(f"charts/ray-serve-llm-{platform}.yaml")
    names = kinds_names(ds)
    assert {
        ("Deployment", "ray-serve-llm"),
        ("BuildConfig", "ray-serve-llm"),
        ("ImageStream", "ray-serve-llm"),
        ("Service", "ray-serve-llm"),
        ("ExternalSecret", "huggingface-secret"),
    } <= names
    # No rebuild job on the spokes, so no Role for it.
    assert ("Role", "rebuild-on-commit") not in names
    es = by_kind(ds, "ExternalSecret")["huggingface-secret"]
    assert es["spec"]["data"][0]["remoteRef"]["key"] == "secret/data/global/hfmodel"
    bc = by_kind(ds, "BuildConfig")["ray-serve-llm"]
    assert bc["spec"]["source"]["contextDir"] == "inference-server"
    assert bc["spec"]["source"]["git"]["uri"].endswith("/multicloud-gitops-vllm.git")
    # A public repository: the build clones without credentials.
    assert "sourceSecret" not in bc["spec"]["source"]
    assert ("ExternalSecret", PRIVATE_BUILD_SECRET) not in names
    dep = by_kind(ds, "Deployment")["ray-serve-llm"]
    pod = dep["spec"]["template"]["spec"]
    assert any(t.get("key") == "nvidia.com/gpu" for t in pod["tolerations"])
    assert dep["spec"]["strategy"]["type"] == "Recreate"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_gpu_operator_tolerates_every_gpu_taint_the_server_does(platform):
    # The GPU Operator's node daemonsets (driver, device plugin, feature discovery) must run on
    # every node the server can land on: a taint with the key nvidia.com/gpu and any value,
    # the pattern's own nvidia.com/gpu=true or a GPU worker of your own. A list in the
    # ClusterPolicy replaces the operator's default (key nvidia.com/gpu, operator Exists).
    policy = by_kind(
        docs(f"charts/nvidia-gpu-config-{platform}.yaml"), "ClusterPolicy"
    )["nvidia-gpu-cluster-policy"]
    tolerations = policy["spec"]["daemonsets"]["tolerations"]
    assert {
        "key": "nvidia.com/gpu",
        "operator": "Exists",
        "effect": "NoSchedule",
    } in tolerations
    dep = by_kind(docs(f"charts/ray-serve-llm-{platform}.yaml"), "Deployment")[
        "ray-serve-llm"
    ]
    server = dep["spec"]["template"]["spec"]["tolerations"]
    assert server == [{"key": "nvidia.com/gpu", "operator": "Exists"}]


# ---- the server's volumes on Google Cloud (overrides/values-GCP.yaml) ----------------------
# OpenShift's default StorageClass on Google Cloud, standard-csi, makes pd-standard disks,
# which the G2 GPU worker (g2-standard-8) cannot attach. ssd-csi (pd-ssd) is the other class
# OpenShift creates there. Other clouds keep their cluster's default class.

GCP_DISK_CLASS = "ssd-csi"
GCP_SERVER_RENDERS = [
    "ray-serve-llm-GCP",
    "ray-serve-llm-GCP-private",
    "ray-serve-llm-GCP-cache-node",
]


def pvcs(rel):
    return by_kind(docs(rel), "PersistentVolumeClaim")


@pytest.mark.parametrize("render", GCP_SERVER_RENDERS)
def test_gcp_server_volumes_use_a_disk_g2_attaches(render):
    claims = pvcs(f"charts/{render}.yaml")
    assert "ray-serve-llm-models" in claims
    for name, pvc in claims.items():
        assert pvc["spec"].get("storageClassName") == GCP_DISK_CLASS, name


def test_gcp_compile_cache_volume_uses_the_same_class():
    claims = pvcs("charts/ray-serve-llm-GCP-cache-node.yaml")
    assert set(claims) == {"ray-serve-llm-models", "ray-serve-llm-compile-cache"}
    assert (
        claims["ray-serve-llm-compile-cache"]["spec"]["storageClassName"]
        == GCP_DISK_CLASS
    )


@pytest.mark.parametrize("platform", ["AWS", "Azure"])
def test_other_clouds_keep_the_default_class(platform):
    for name, pvc in pvcs(f"charts/ray-serve-llm-{platform}.yaml").items():
        assert "storageClassName" not in pvc["spec"], name


@pytest.mark.parametrize("case", SPOKES)
def test_server_app_loads_the_platform_file(case):
    # The spoke's clustergroup chart gives the server app this cluster's
    # /overrides/values-<platform>.yaml through the group's sharedValueFiles (a missing file is
    # skipped: ignoreMissingValueFiles). Only the Google Cloud one sets the server's volumes;
    # values-AWS.yaml is upstream's, all comments.
    platform = SPOKES[case]
    app = by_kind(docs(f"clustergroup/{case}.yaml"), "Application")["ray-serve-llm"]
    helm = app_helm(app)
    assert f"/overrides/values-{platform}.yaml" in helm["valueFiles"]
    assert helm["ignoreMissingValueFiles"] is True
    path = REPO / "overrides" / f"values-{platform}.yaml"
    sets = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    assert ("modelStorage" in sets) == (platform == "GCP")


@pytest.mark.parametrize("platform", PLATFORMS)
def test_overrides_platform_file_sets_no_cluster_group(platform):
    # On a spoke, overrides/ reaches only the apps, never the clustergroup chart: clusterGroup
    # keys there would do nothing on a spoke (and would change the hub).
    path = REPO / "overrides" / f"values-{platform}.yaml"
    sets = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    assert "clusterGroup" not in sets


def test_build_source_is_in_this_repo():
    # The spoke builds from global.repoURL, which is this repo: the build folder must be here.
    assert (REPO / "inference-server" / "Containerfile").is_file()
    for lock in ("requirements-x86_64.lock", "requirements-aarch64.lock"):
        assert (REPO / "inference-server" / lock).is_file()


def server_module():
    """inference-server/serve_app.py, imported as the image runs it (next to rhvp_scale.py).
    Reading and checking its config needs no Ray, vLLM or GPU."""
    sys.path.insert(0, str(REPO / "inference-server"))
    try:
        import serve_app
    finally:
        sys.path.pop(0)
    return serve_app


@pytest.mark.parametrize("platform", PLATFORMS)
def test_server_accepts_the_config_the_chart_renders(platform, tmp_path):
    # The server reads llm.yaml from the chart's ConfigMap, and RHVP_* overrides from its
    # environment, only when it starts; a value it refuses would show on a spoke, after the
    # image build. Here the server's own code reads what the chart renders on each cloud.
    serve_app = server_module()
    ds = docs(f"charts/ray-serve-llm-{platform}.yaml")
    config = by_kind(ds, "ConfigMap")["ray-serve-llm-config"]["data"]["llm.yaml"]
    (server,) = [
        c
        for c in by_kind(ds, "Deployment")["ray-serve-llm"]["spec"]["template"]["spec"][
            "containers"
        ]
        if c["name"] == "server"
    ]
    env = {e["name"]: e["value"] for e in server.get("env", []) if "value" in e}
    path = tmp_path / "llm.yaml"
    path.write_text(config)
    cfg = serve_app.load_config(str(path), env=env)
    model = values("values-global.yaml")["global"]["model"]
    assert cfg["model_id"] == model["id"]
    assert cfg["model_source"] == model["source"]
    assert cfg["model_revision"] == model["revision"]
    kwargs = serve_app.build_llm_config_kwargs(cfg)
    assert kwargs["model_loading_config"]["model_id"] == model["id"]


# ---- settings that are off by default, and the charts' checks ------------------------------


def test_keda_mode_adds_the_autoscaler_objects():
    ds = docs("charts/ray-serve-llm-AWS-keda.yaml")
    names = kinds_names(ds)
    assert {
        ("ScaledObject", "ray-serve-llm"),
        ("ServiceMonitor", "ray-serve-llm"),
    } <= names
    assert any(kind == "TriggerAuthentication" for kind, _ in names)
    assert any(kind == "Secret" for kind, _ in names)
    dep = by_kind(ds, "Deployment")["ray-serve-llm"]
    (server,) = [
        c
        for c in dep["spec"]["template"]["spec"]["containers"]
        if c["name"] == "server"
    ]
    assert "metrics" in {p["name"] for p in server["ports"]}
    # Not in the default render.
    assert not any(
        kind in ("ScaledObject", "TriggerAuthentication")
        for kind, _ in kinds_names(docs("charts/ray-serve-llm-AWS.yaml"))
    )


def test_shared_compile_cache_is_read_write_many():
    claims = pvcs("charts/ray-serve-llm-AWS-cache-shared.yaml")
    assert claims["ray-serve-llm-compile-cache"]["spec"]["accessModes"] == [
        "ReadWriteMany"
    ]


def test_time_slicing_config_reaches_the_cluster_policy():
    ds = docs("charts/nvidia-gpu-config-AWS-time-slicing.yaml")
    config = by_kind(ds, "ConfigMap")["time-slicing-config"]
    assert "replicas: 2" in config["data"]["any"]
    policy = by_kind(ds, "ClusterPolicy")["nvidia-gpu-cluster-policy"]
    assert policy["spec"]["devicePlugin"]["config"] == {
        "default": "any",
        "name": "time-slicing-config",
    }


def helm_template(chart, tmp_path, sets=(), values=None):
    """helm template of a chart in charts/all/ with values-global.yaml, then a values file
    (typed, as YAML is) and --set arguments (as Argo CD passes app overrides)."""
    args = ["helm", "template", "x", str(REPO / "charts" / "all" / chart)]
    args += ["-f", str(REPO / "values-global.yaml")]
    if values is not None:
        path = tmp_path / "values.yaml"
        path.write_text(yaml.safe_dump(values))
        args += ["-f", str(path)]
    for item in sets:
        args += ["--set", item]
    return subprocess.run(args, capture_output=True, text=True, check=False)


KEDA = "global.scaleOut.mode=keda"
TWO_REPLICAS = [
    "server.autoscaling.maxReplicas=2",
    "server.autoscaling.targetOngoingRequests=5",
]
SHARED_GPU = {
    "server": {
        "autoscaling": {"maxReplicas": 2, "targetOngoingRequests": 5},
        "gpuPerReplica": 0.5,
        "engineKwargs": {"gpu_memory_utilization": 0.99},
    }
}


@pytest.mark.parametrize(
    "chart, sets, values, message",
    [
        (
            "ray-serve-llm",
            ["global.scaleOut.mode=bogus"],
            None,
            "global.scaleOut.mode must be none or keda",
        ),
        (
            "ray-serve-llm",
            ["global.gpuOperators=bogus"],
            None,
            "global.gpuOperators must be install or reuse",
        ),
        (
            "ray-serve-llm",
            ["server.minReplicas=1"],
            None,
            "moved to server.autoscaling.minReplicas",
        ),
        (
            "ray-serve-llm",
            ["server.autoscaling.minReplicas=0"],
            None,
            "minReplicas must be a whole number",
        ),
        (
            "ray-serve-llm",
            ["server.autoscaling.maxReplicas=0"],
            None,
            "maxReplicas must be a whole number",
        ),
        (
            "ray-serve-llm",
            ["server.autoscaling.targetOngoingRequests=-1"],
            None,
            "targetOngoingRequests must be a",
        ),
        (
            "ray-serve-llm",
            ["server.autoscaling.maxReplicas=2"],
            None,
            "targetOngoingRequests must be set",
        ),
        (
            "ray-serve-llm",
            ["server.gpuPerReplica=0"],
            None,
            "gpuPerReplica must be a number above 0",
        ),
        (
            "ray-serve-llm",
            ["server.gpuPerReplica=2"],
            None,
            "must be at most 1 when a replica has one worker",
        ),
        (
            "ray-serve-llm",
            [
                "server.gpuPerReplica=3",
                "server.gpuCount=3",
                "server.engineKwargs.tensor_parallel_size=2",
            ],
            None,
            "must be 1 or equal engineKwargs.tensor_parallel_size",
        ),
        ("ray-serve-llm", TWO_REPLICAS, None, "is more than server.gpuCount"),
        (
            "ray-serve-llm",
            [],
            SHARED_GPU,
            "gpu_memory_utilization (0.99) must be at most",
        ),
        (
            "ray-serve-llm",
            ["server.metricsPort=8000"],
            None,
            "server.metricsPort must be a port number",
        ),
        (
            "ray-serve-llm",
            ["server.streamBatchingIntervalMs=70000"],
            None,
            "streamBatchingIntervalMs must be",
        ),
        (
            "ray-serve-llm",
            ["compileCache.mode=bogus"],
            None,
            "compileCache.mode must be none, node or shared",
        ),
        (
            "ray-serve-llm",
            ["modelStorage.accessMode=bogus"],
            None,
            "modelStorage.accessMode must be",
        ),
        (
            "ray-serve-llm",
            [KEDA, "scaleOut.minPods=0"],
            None,
            "scaleOut.minPods must be",
        ),
        (
            "ray-serve-llm",
            [KEDA, "scaleOut.maxPods=0"],
            None,
            "scaleOut.maxPods must be",
        ),
        (
            "ray-serve-llm",
            [KEDA, "scaleOut.waitingRequestsPerPod=0"],
            None,
            "waitingRequestsPerPod must be",
        ),
        (
            "ray-serve-llm",
            [KEDA, "scaleOut.pollingIntervalSeconds=0"],
            None,
            "pollingIntervalSeconds must be",
        ),
        (
            "ray-serve-llm",
            [KEDA, "scaleOut.cooldownSeconds=4000"],
            None,
            "cooldownSeconds must be",
        ),
        (
            "ray-serve-llm",
            [KEDA, "scaleOut.thanosUrl=ftp://x"],
            None,
            "thanosUrl must be an http",
        ),
        # Argo CD passes app overrides like --set, which makes 0.5 a string (values.yaml says so).
        ("ray-serve-llm", ["server.gpuPerReplica=0.5"], None, "got 0.5 (string)"),
        (
            "nvidia-gpu-config",
            ["timeSlicing.enabled=true", "global.gpuOperators=reuse"],
            None,
            "timeSlicing.enabled needs global.gpuOperators install",
        ),
        (
            "nvidia-gpu-config",
            ["timeSlicing.enabled=true", "timeSlicing.replicas=1"],
            None,
            "timeSlicing.replicas",
        ),
    ],
)
def test_charts_refuse_bad_settings(chart, sets, values, message, tmp_path):
    result = helm_template(chart, tmp_path, sets, values)
    assert result.returncode != 0, f"rendered with {sets} {values}"
    assert message in result.stderr, result.stderr


def test_a_shared_gpu_renders_from_a_values_file(tmp_path):
    values = yaml.safe_load(yaml.safe_dump(SHARED_GPU))
    values["server"]["engineKwargs"]["gpu_memory_utilization"] = 0.45
    values["server"]["gpuCount"] = 1
    result = helm_template("ray-serve-llm", tmp_path, values=values)
    assert result.returncode == 0, result.stderr


# ---- secrets -------------------------------------------------------------------------------


def test_secret_template_token_is_global():
    secrets = {s["name"]: s for s in values("values-secret.yaml.template")["secrets"]}
    hf = secrets["hfmodel"]
    assert hf["vaultPrefixes"] == ["global"]
    field = {f["name"]: f for f in hf["fields"]}["hftoken"]
    # null stops the secrets loader; it must stay a non-empty string.
    assert isinstance(field["value"], str) and field["value"]


# ---- the override files stay in step ---------------------------------------------------------


@pytest.mark.parametrize("platform", PLATFORMS)
def test_gpu_machine_files_restate_group_jobs(platform):
    # imperative.jobs is a list, and a later values file replaces it whole.
    group_jobs = values("variants/hub/values-group-one.yaml")["clusterGroup"][
        "imperative"
    ]["jobs"]
    jobs = values(f"variants/hub/values-{platform}-group-one.yaml")["clusterGroup"][
        "imperative"
    ]["jobs"]
    assert jobs[: len(group_jobs)] == group_jobs
    assert [j["name"] for j in jobs[len(group_jobs) :]] == ["create-gpu-machineset"]


# ---- a private repository (README, "Installing from a private fork") -------------------------
# Every place that clones the repository: (1) the operator and Argo CD on the hub, (2) Argo CD
# on each spoke, (3) the imperative job's git-init on hub and spokes, (4) the server image
# build on each spoke. One SSH deploy key serves all four.


def test_public_install_names_no_token_secret():
    pattern = by_kind(docs("install/public.yaml"), "Pattern")["multicloud-gitops-vllm"]
    git = pattern["spec"]["gitSpec"]
    assert git["targetRepo"].startswith("https://")
    assert "tokenSecret" not in git


def test_public_hub_copies_no_repo_secret():
    # global.privateRepo false: the acm chart renders none of its private-repo policies.
    names = kinds_names(docs("acm/hub.yaml"))
    assert not {n for _, n in names if n.startswith(("private-", "vp-private-"))}


def test_private_install_names_the_token_secret():
    # (1) make install with TOKEN_SECRET keeps the SSH remote URL and names the Secret on
    # the Pattern; the operator clones with it and copies it into the hub's Argo CD namespace.
    pattern = by_kind(docs("install/private.yaml"), "Pattern")["multicloud-gitops-vllm"]
    git = pattern["spec"]["gitSpec"]
    assert git["targetRepo"] == "git@github.com:example/multicloud-gitops-vllm.git"
    assert git["tokenSecret"] == TOKEN_SECRET
    assert git["tokenSecretNamespace"] == TOKEN_NAMESPACE


def test_private_hub_passes_private_repo_to_acm():
    acm = by_kind(docs("clustergroup/hub-private.yaml"), "Application")["acm"]
    params = app_params(acm)
    assert params["global.privateRepo"] == "true"
    assert params["global.repoURL"].startswith("git@github.com:")


def test_private_policies_copy_repo_secret_to_spokes():
    # (2) The hub copies the operator's Secret to open-cluster-management, and from there
    # to Argo CD's namespace on every group-one spoke.
    ds = docs("acm/hub-private.yaml")
    policies = by_kind(ds, "Policy")
    assert "vp-private-hub-policy" in policies
    templates = policies["private-group-one-policy"]["spec"]["policy-templates"]
    objects = [
        o["objectDefinition"]
        for t in templates
        for o in t["objectDefinition"]["spec"]["object-templates"]
    ]
    copies = {o["metadata"]["namespace"]: o for o in objects if o["kind"] == "Secret"}
    secret = copies[VP_ARGO_NAMESPACE]
    assert secret["metadata"]["name"] == REPO_CREDENTIALS
    assert (
        secret["metadata"]["labels"]["argocd.argoproj.io/secret-type"] == "repository"
    )
    assert "copySecretData" in secret["data"]
    placement = by_kind(ds, "Placement")["private-group-one-placement"]
    selector = placement["spec"]["predicates"][0]["requiredClusterSelector"]
    assert selector["labelSelector"]["matchLabels"] == {"clusterGroup": "group-one"}
    # The spoke's own clustergroup chart gets the SSH URL and global.privateRepo.
    group = policies["group-one-clustergroup-policy"]["spec"]["policy-templates"][0]
    apps = [
        o["objectDefinition"]
        for o in group["objectDefinition"]["spec"]["object-templates"]
        if o["objectDefinition"]["kind"] == "Application"
    ]
    (app,) = apps
    params = app_params(app)
    assert params["global.privateRepo"] == "true"
    assert params["global.repoURL"].startswith("git@github.com:")


PRIVATE_SPOKES = [c for c in SPOKES if c.endswith("-private")]


@pytest.mark.parametrize("case", PRIVATE_SPOKES)
def test_private_imperative_job_clones_with_the_repo_secret(case):
    # (3) git-init reads the framework's copy in Argo CD's namespace; with an sshPrivateKey
    # field it clones the SSH URL with that key.
    ds = docs(f"clustergroup/{case}.yaml")
    cronjob = by_kind(ds, "CronJob")["imperative-cronjob"]
    spec = cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    (git_init,) = [c for c in spec["initContainers"] if c["name"] == "git-init"]
    script = " ".join(git_init["command"])
    assert f"-n {VP_ARGO_NAMESPACE} {REPO_CREDENTIALS}" in script
    assert "sshPrivateKey" in script
    assert "git@github.com:example/multicloud-gitops-vllm.git" in script


@pytest.mark.parametrize("case", PRIVATE_SPOKES)
def test_private_spoke_server_app_gets_private_repo(case):
    app = by_kind(docs(f"clustergroup/{case}.yaml"), "Application")["ray-serve-llm"]
    params = app_params(app)
    assert params["global.privateRepo"] == "true"
    assert params["global.repoURL"].startswith("git@github.com:")


def test_private_server_build_uses_ssh_key_from_vault():
    # (4) The chart makes the build's SSH key Secret from Vault, under the global prefix
    # that every spoke reads, and the BuildConfig clones the SSH URL with it.
    ds = docs("charts/ray-serve-llm-GCP-private.yaml")
    es = by_kind(ds, "ExternalSecret")[PRIVATE_BUILD_SECRET]
    target = es["spec"]["target"]
    assert target["name"] == PRIVATE_BUILD_SECRET
    assert target["template"]["type"] == "kubernetes.io/ssh-auth"
    data = target["template"]["data"]
    assert set(data) == {"ssh-privatekey", "known_hosts"}
    for value in data.values():
        # One trailing newline: OpenSSH refuses some keys without it.
        assert value.endswith("| trim }}\n") and value.count("\n") == 1
    refs = {d["secretKey"]: d["remoteRef"] for d in es["spec"]["data"]}
    assert refs["sshPrivateKey"]["key"] == "secret/data/global/private-repo-key"
    assert refs["sshPrivateKey"]["property"] == "sshPrivateKey"
    assert refs["sshKnownHosts"]["property"] == "sshKnownHosts"
    bc = by_kind(ds, "BuildConfig")["ray-serve-llm"]
    assert bc["spec"]["source"]["sourceSecret"] == {"name": PRIVATE_BUILD_SECRET}
    assert (
        bc["spec"]["source"]["git"]["uri"]
        == "git@github.com:example/multicloud-gitops-vllm.git"
    )


def test_private_server_chart_differs_only_in_the_build():
    public = docs("charts/ray-serve-llm-GCP.yaml")
    private = docs("charts/ray-serve-llm-GCP-private.yaml")
    assert kinds_names(private) - kinds_names(public) == {
        ("ExternalSecret", PRIVATE_BUILD_SECRET)
    }
    assert kinds_names(public) <= kinds_names(private)
    skip = {("BuildConfig", "ray-serve-llm"), ("ExternalSecret", PRIVATE_BUILD_SECRET)}
    pub = {(d["kind"], d["metadata"]["name"]): d for d in public}
    for d in private:
        key = (d["kind"], d["metadata"]["name"])
        if key not in skip:
            assert d == pub[key], key


def uncomment(text, first_line):
    """The commented-out YAML block that starts at first_line, with its comment marks removed."""
    lines = text.splitlines()
    start = lines.index(first_line)
    indent = len(first_line) - len(first_line.lstrip())
    block = []
    for line in lines[start:]:
        if not line.strip() or line[indent : indent + 1] != "#":
            break
        block.append(line[:indent] + line[indent + 1 :])
    return yaml.safe_load("\n".join(block))


def test_secret_template_private_repo_entries():
    text = (REPO / "values-secret.yaml.template").read_text()
    template = yaml.safe_load(text)
    # Commented out: a default install loads no key.
    assert "bootstrap_secrets" not in template
    assert "private-repo-key" not in {s["name"] for s in template["secrets"]}

    (boot,) = uncomment(text, "#bootstrap_secrets:")["bootstrap_secrets"]
    assert boot["name"] == TOKEN_SECRET
    assert boot["targetNamespaces"] == [TOKEN_NAMESPACE]
    assert boot["labels"] == {"argocd.argoproj.io/secret-type": "repository"}
    fields = {f["name"]: f for f in boot["fields"]}
    assert fields["type"]["value"] == "git"
    assert fields["url"]["value"].startswith("git@github.com:")
    assert {"sshPrivateKey", "sshKnownHosts"} <= set(fields)

    (vault,) = uncomment(text, "  #- name: private-repo-key")
    # A secrets entry named like a bootstrap_secrets entry is skipped by the loader.
    assert vault["name"] != boot["name"]
    assert vault["vaultPrefixes"] == ["global"]
    vault_fields = [f["name"] for f in vault["fields"]]
    for name in ("sshPrivateKey", "sshKnownHosts"):
        assert (
            fields[name]["path"]
            == {f["name"]: f for f in vault["fields"]}[name]["path"]
        )

    # The chart reads exactly that Vault secret and those fields.
    chart = values("charts/all/ray-serve-llm/values.yaml")["build"]["privateRepo"]
    assert chart["key"] == f"secret/data/global/{vault['name']}"
    assert chart["secretName"] == PRIVATE_BUILD_SECRET
    assert [chart["privateKeyProperty"], chart["knownHostsProperty"]] == vault_fields
