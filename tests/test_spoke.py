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


def app_params(app):
    """Helm parameters of an Argo CD Application, single- or multi-source."""
    sources = app["spec"].get("sources") or [app["spec"]["source"]]
    return {p["name"]: p["value"] for s in sources for p in s.get("helm", {}).get("parameters", [])}


# The private-repository install (scripts/render-charts.sh, repo_mode private): the names
# in values-secret.yaml.template and in charts/all/ray-serve-llm/values.yaml.
TOKEN_SECRET = "private-repo"
TOKEN_NAMESPACE = "openshift-operators"
PRIVATE_BUILD_SECRET = "private-repo-ssh"
REPO_CREDENTIALS = "vp-private-repo-credentials"  # the framework's copy for Argo CD
VP_ARGO_NAMESPACE = "vp-gitops"  # global.vpArgoNamespace in the renders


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
    # A public repository: the build clones without credentials.
    assert "sourceSecret" not in bc["spec"]["source"]
    assert ("ExternalSecret", PRIVATE_BUILD_SECRET) not in names
    dep = by_kind(ds, "Deployment")["ray-serve-llm"]
    pod = dep["spec"]["template"]["spec"]
    assert any(t.get("key") == "nvidia.com/gpu" for t in pod["tolerations"])
    assert dep["spec"]["strategy"]["type"] == "Recreate"


# ---- the server's volumes on Google Cloud (overrides/values-GCP.yaml) ----------------------
# OpenShift's default StorageClass on Google Cloud, standard-csi, makes pd-standard disks,
# which the G2 GPU worker (g2-standard-8) cannot attach. ssd-csi (pd-ssd) is the other class
# OpenShift creates there. Other clouds keep their cluster's default class.

GCP_DISK_CLASS = "ssd-csi"
GCP_SERVER_RENDERS = ["ray-serve-llm-GCP", "ray-serve-llm-GCP-private", "ray-serve-llm-GCP-cache-node"]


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
    assert claims["ray-serve-llm-compile-cache"]["spec"]["storageClassName"] == GCP_DISK_CLASS


@pytest.mark.parametrize("platform", ["AWS", "Azure"])
def test_other_clouds_keep_the_default_class(platform):
    for name, pvc in pvcs(f"charts/ray-serve-llm-{platform}.yaml").items():
        assert "storageClassName" not in pvc["spec"], name


@pytest.mark.parametrize("case, platform", [("spoke-gcp", "GCP"), ("spoke-aws", "AWS"), ("spoke-azure", "Azure")])
def test_server_app_loads_the_platform_file(case, platform):
    # The spoke's Argo CD gives the server app this cluster's /overrides/values-<platform>.yaml
    # (a missing file is skipped: ignoreMissingValueFiles). Only the Google Cloud one sets the
    # server's volumes; values-AWS.yaml is upstream's, all comments.
    app = by_kind(docs(f"clustergroup/{case}.yaml"), "Application")["ray-serve-llm"]
    helm = app["spec"]["source"]["helm"]
    assert f"/overrides/values-{platform}.yaml" in helm["valueFiles"]
    assert helm["ignoreMissingValueFiles"] is True
    path = REPO / "overrides" / f"values-{platform}.yaml"
    sets = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    assert ("modelStorage" in sets) == (platform == "GCP")


def test_gcp_file_sets_only_server_volumes():
    # Every app on a Google Cloud cluster loads the file, the hub's included, and on the hub
    # the operator gives it to the clustergroup chart too: it must not change the hub.
    assert values("overrides/values-GCP.yaml") == {
        "modelStorage": {"storageClassName": GCP_DISK_CLASS},
        "compileCache": {"storageClassName": GCP_DISK_CLASS},
    }


def test_gcp_hub_renders_like_the_aws_hub():
    assert kinds_names(docs("clustergroup/hub-gcp.yaml")) == kinds_names(docs("clustergroup/hub.yaml"))
    assert "overrides/values-GCP.yaml" in (RENDER / "clustergroup" / "hub-gcp.valuefiles").read_text().split()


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
    assert secret["metadata"]["labels"]["argocd.argoproj.io/secret-type"] == "repository"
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


def test_private_imperative_job_clones_with_the_repo_secret():
    # (3) git-init reads the framework's copy in Argo CD's namespace; with an sshPrivateKey
    # field it clones the SSH URL with that key.
    ds = docs("clustergroup/spoke-gcp-private.yaml")
    cronjob = by_kind(ds, "CronJob")["imperative-cronjob"]
    spec = cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    (git_init,) = [c for c in spec["initContainers"] if c["name"] == "git-init"]
    script = " ".join(git_init["command"])
    assert f"-n {VP_ARGO_NAMESPACE} {REPO_CREDENTIALS}" in script
    assert "sshPrivateKey" in script
    assert "git@github.com:example/multicloud-gitops-vllm.git" in script


def test_private_spoke_server_app_gets_private_repo():
    app = by_kind(docs("clustergroup/spoke-gcp-private.yaml"), "Application")["ray-serve-llm"]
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
    assert bc["spec"]["source"]["git"]["uri"] == "git@github.com:example/multicloud-gitops-vllm.git"


def test_private_server_chart_differs_only_in_the_build():
    public = docs("charts/ray-serve-llm-GCP.yaml")
    private = docs("charts/ray-serve-llm-GCP-private.yaml")
    assert kinds_names(private) - kinds_names(public) == {("ExternalSecret", PRIVATE_BUILD_SECRET)}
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
        assert fields[name]["path"] == {f["name"]: f for f in vault["fields"]}[name]["path"]

    # The chart reads exactly that Vault secret and those fields.
    chart = values("charts/all/ray-serve-llm/values.yaml")["build"]["privateRepo"]
    assert chart["key"] == f"secret/data/global/{vault['name']}"
    assert chart["secretName"] == PRIVATE_BUILD_SECRET
    assert [chart["privateKeyProperty"], chart["knownHostsProperty"]] == vault_fields
