"""Checks of the hub and spoke renders made by scripts/render-charts.sh.

Run tests/run-offline.sh, which renders first and then runs these inside the Validated
Patterns utility container (it has helm, yq, ansible, PyYAML and pytest).
"""

import os
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
RENDER = Path(os.environ.get("RENDER_DIR", REPO / ".render"))


def docs(rel):
    path = RENDER / rel
    if not path.exists():
        pytest.skip(f"{rel} not rendered; run tests/run-offline.sh")
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def by_kind(ds, kind):
    return {d["metadata"]["name"]: d for d in ds if d["kind"] == kind}


def imperative_jobs(ds):
    cronjobs = [d for d in ds if d["kind"] == "CronJob" and d["metadata"]["name"] == "imperative-cronjob"]
    assert len(cronjobs) == 1
    spec = cronjobs[0]["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    containers = spec.get("initContainers", []) + spec.get("containers", [])
    return {c["name"]: c for c in containers if c["name"] not in ("fetch-ca", "git-init", "done")}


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


def kinds_names(ds):
    return {(d["kind"], d["metadata"]["name"]) for d in ds}


# ---- the hub ------------------------------------------------------------------------------


def test_hub_runs_no_gpu_and_no_server():
    ds = docs("clustergroup/hub.yaml")
    names = kinds_names(ds)
    assert ("Application", "acm") in names
    assert ("Application", "vault") in names
    assert ("Application", "ray-serve-llm") not in names
    assert not (GPU_OBJECTS & names)
    assert set(imperative_jobs(ds)) == {"hello-world"}


def test_hub_policies_target_group_one():
    ds = docs("acm/hub.yaml")
    placements = by_kind(ds, "Placement")
    assert "group-one-placement" in placements
    selector = placements["group-one-placement"]["spec"]["predicates"][0]["requiredClusterSelector"]
    assert selector["labelSelector"]["matchLabels"] == {"clusterGroup": "group-one"}


def test_name_length_limit():
    # The installer refuses len(pattern) + 2 * len(cluster group) >= 47.
    pattern = values("values-global.yaml")["global"]["pattern"]
    for group in ("hub", "group-one"):
        assert len(pattern) + 2 * len(group) < 47, group


# ---- the spokes ---------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["spoke-aws", "spoke-gcp", "spoke-azure", "spoke-none"])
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


def test_spoke_reuse_installs_no_gpu_operator():
    ds = docs("clustergroup/spoke-reuse.yaml")
    names = kinds_names(ds)
    assert ("Application", "ray-serve-llm") in names
    assert not (GPU_OBJECTS & names)


@pytest.mark.parametrize(
    "case, playbook",
    [
        ("spoke-aws", "rhvp.cluster_utils.create_machineset"),
        ("spoke-gcp", "ansible/create-gpu-machineset.yaml"),
        ("spoke-azure", "ansible/create-gpu-machineset.yaml"),
        ("spoke-reuse", "rhvp.cluster_utils.create_machineset"),
    ],
)
def test_gpu_machine_job_per_cloud(case, playbook):
    jobs = imperative_jobs(docs(f"clustergroup/{case}.yaml"))
    assert list(jobs) == ["hello-world", "create-gpu-machineset"]
    assert playbook in jobs["create-gpu-machineset"]["command"]


@pytest.mark.parametrize("case", ["spoke-none"])
def test_no_gpu_machine_job(case):
    assert list(imperative_jobs(docs(f"clustergroup/{case}.yaml"))) == ["hello-world"]


@pytest.mark.parametrize("case", ["spoke-aws", "spoke-gcp", "spoke-azure"])
def test_imperative_role_can_write_machinesets(case):
    role = by_kind(docs(f"clustergroup/{case}.yaml"), "ClusterRole")["imperative-cluster-role"]
    assert any("machinesets" in r["resources"] and "*" in r["verbs"] for r in role["rules"])


@pytest.mark.parametrize("case", ["spoke-aws", "spoke-gcp"])
def test_server_app_overrides(case):
    app = by_kind(docs(f"clustergroup/{case}.yaml"), "Application")["ray-serve-llm"]
    params = {p["name"]: p["value"] for p in app["spec"]["source"]["helm"]["parameters"]}
    assert params["hfmodel.key"] == "secret/data/global/hfmodel"
    assert params["rebuildOnCommit.enabled"] == "false"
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
    dep = by_kind(ds, "Deployment")["ray-serve-llm"]
    pod = dep["spec"]["template"]["spec"]
    assert any(t.get("key") == "nvidia.com/gpu" for t in pod["tolerations"])
    assert dep["spec"]["strategy"]["type"] == "Recreate"


def test_build_source_is_in_this_repo():
    # The spoke builds from global.repoURL, which is this repo: the build folder must be here.
    assert (REPO / "inference-server" / "Containerfile").is_file()
    for lock in ("requirements-x86_64.lock", "requirements-aarch64.lock"):
        assert (REPO / "inference-server" / lock).is_file()


# ---- secrets -------------------------------------------------------------------------------


def test_secret_template_token_is_global():
    secrets = {s["name"]: s for s in values("values-secret.yaml.template")["secrets"]}
    hf = secrets["hfmodel"]
    assert hf["vaultPrefixes"] == ["global"]
    field = {f["name"]: f for f in hf["fields"]}["hftoken"]
    # null stops the secrets loader; it must stay a non-empty string.
    assert isinstance(field["value"], str) and field["value"]


# ---- the override files stay in step ---------------------------------------------------------


def test_gpu_overrides_restate_group_jobs():
    group_jobs = values("variants/hub/values-group-one.yaml")["clusterGroup"]["imperative"]["jobs"]
    for cloud in ("AWS", "GCP", "Azure"):
        jobs = values(f"overrides/values-gpu-machineset-create-{cloud}.yaml")["clusterGroup"]["imperative"]["jobs"]
        assert jobs[: len(group_jobs)] == group_jobs, cloud
        assert jobs[-1]["name"] == "create-gpu-machineset"
