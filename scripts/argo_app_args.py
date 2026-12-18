#!/usr/bin/env python3
"""The helm arguments Argo CD uses for one Application found in a render.

scripts/render-charts.sh runs this inside the Validated Patterns utility container (it has
python3 and PyYAML). Two modes:

  argo_app_args.py policy RENDER GROUP --root DIR --out DIR --fact platform=GCP \
      --fact version=4.20 --fact domain=apps.spoke2.example.com --fact region=us-central1
      The clustergroup app that the hub's ACM policy GROUP-clustergroup-policy (acm chart,
      templates/policies/application-policies.yaml) creates on each spoke of GROUP. The
      policy's {{ lookup ... }} templates are resolved on the spoke by ACM; here they are
      filled in from the facts: platform (Infrastructure spec.platformSpec.type: AWS, GCP,
      Azure, ...), version (OpenShift major.minor), domain (Ingress spec.domain,
      apps.<cluster name>.<base domain>) and region.

  argo_app_args.py app RENDER NAME --root DIR --out DIR
      The app NAME from a clustergroup render, as the spoke's Argo CD renders it.

Writes to --out:
  listed     every value file the Application names, resolved, one per line
  used       those that exist under --root (Argo CD skips the others: ignoreMissingValueFiles)
  args       NUL-separated helm arguments, in Argo CD's order: --values for each used file,
             --values for the Application's inline values, then --set (or --set-string with
             forceString) for each parameter, with $ARGOCD_APP_NAME and $ARGOCD_APP_NAMESPACE
             substituted as Argo CD does
  meta       release, namespace, repo, chart, path and version of the helm source, as key=value
Any template it cannot resolve, or any other $VARIABLE, is an error: an acm chart that changes
its templates must fail the render, not skip a file silently.
"""

import argparse
import re
import sys
from pathlib import Path

import yaml

# The managed-cluster templates of the acm chart (templates/_helpers.tpl,
# acm.app.policies.multisourcevaluefiles and acm.app.policies.helmparameters), each mapped to
# the fact it reads.
INGRESS = '(lookup "config.openshift.io/v1" "Ingress" "" "cluster").spec.domain'
PLATFORM = '(lookup "config.openshift.io/v1" "Infrastructure" "" "cluster").spec.platformSpec.type'
CLUSTER_VERSION = '(lookup "config.openshift.io/v1" "ClusterVersion" "" "version")'
VERSION_PART = f"(semver (index {CLUSTER_VERSION}.status.history 0).version)"
VERSION = f'printf "%d.%d" ({VERSION_PART}.Major) ({VERSION_PART}.Minor)'
EXPRESSIONS = {
    PLATFORM: lambda f: f["platform"],
    VERSION: lambda f: f["version"],
    f'(split "." {INGRESS})._1': lambda f: f["domain"].split(".")[1],
    INGRESS: lambda f: f["domain"],
    f'{INGRESS} | replace "apps." ""': lambda f: f["domain"].replace("apps.", ""),
}
TEMPLATE = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}")
# global.clusterRegion: several templates in one value; the region however it is found.
REGION_START = (
    '{{ $infra := (lookup "config.openshift.io/v1" "Infrastructure" "" "cluster") }}'
)
KNOWN_ENV = ("ARGOCD_APP_NAME", "ARGOCD_APP_NAMESPACE")


def die(msg):
    sys.exit(f"argo_app_args.py: {msg}")


def resolve(text, facts):
    if text is None or "{{" not in str(text):
        return text
    text = str(text)
    if text.startswith(REGION_START):
        return facts["region"]

    def one(m):
        expr = m.group(1)
        if expr not in EXPRESSIONS:
            die(f"unknown template {{{{ {expr} }}}}")
        return EXPRESSIONS[expr](facts)

    out = TEMPLATE.sub(one, text)
    if "{{" in out:
        die(f"template left in {text!r}")
    return out


def envsubst(value, env):
    # Argo CD's build environment (util/app/v1alpha1 Env.Envsubst, os.Expand): $$ is a $.
    def one(m):
        name = m.group(1) or m.group(2)
        if name == "$":
            return "$"
        if name not in env:
            die(f"${name} in a parameter: not one of {', '.join(KNOWN_ENV)}")
        return env[name]

    return re.sub(r"\$(?:\{(\w+)\}|(\w+|\$))", one, value)


def clean_set(value):
    # Argo CD escapes commas in --set values unless the value is a {list}.
    if value.startswith("{") and value.endswith("}"):
        return value
    return re.sub(r"(?<!\\),", r"\\,", value)


def policy_app(docs, group):
    name = f"{group}-clustergroup-policy"
    policies = [
        d for d in docs if d.get("kind") == "Policy" and d["metadata"]["name"] == name
    ]
    if len(policies) != 1:
        die(f"{len(policies)} Policy named {name}")
    apps = [
        o["objectDefinition"]
        for t in policies[0]["spec"]["policy-templates"]
        for o in t["objectDefinition"]["spec"].get("object-templates", [])
        if o["objectDefinition"].get("kind") == "Application"
    ]
    if len(apps) != 1:
        die(f"{len(apps)} Applications in {name}")
    return apps[0]


def named_app(docs, name):
    apps = [
        d
        for d in docs
        if d.get("kind") == "Application" and d["metadata"]["name"] == name
    ]
    if len(apps) != 1:
        die(f"{len(apps)} Applications named {name}")
    return apps[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["policy", "app"])
    p.add_argument("render")
    p.add_argument("name")
    p.add_argument("--root", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--fact", action="append", default=[])
    a = p.parse_args()

    facts = dict(f.split("=", 1) for f in a.fact)
    if a.mode == "policy":
        missing = {"platform", "version", "domain", "region"} - set(facts)
        if missing:
            die(f"missing facts: {', '.join(sorted(missing))}")
    docs = [d for d in yaml.safe_load_all(Path(a.render).read_text()) if d]
    app = policy_app(docs, a.name) if a.mode == "policy" else named_app(docs, a.name)

    spec = app["spec"]
    sources = spec.get("sources") or [spec["source"]]
    helm_sources = [s for s in sources if "helm" in s]
    if len(helm_sources) != 1:
        die(
            f"{len(helm_sources)} helm sources in Application {app['metadata']['name']}"
        )
    src = helm_sources[0]
    helm = src["helm"]
    if not helm.get("ignoreMissingValueFiles"):
        die(
            "ignoreMissingValueFiles is not set: a missing value file would fail the sync"
        )
    namespace = spec["destination"]["namespace"]
    release = helm.get("releaseName") or app["metadata"]["name"]
    env = {
        "ARGOCD_APP_NAME": app["metadata"]["name"],
        "ARGOCD_APP_NAMESPACE": namespace,
    }

    root = Path(a.root)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    listed, used, args = [], [], []
    for vf in helm.get("valueFiles") or []:
        path = resolve(vf, facts)
        for prefix in ("$patternref/", "/"):
            if path.startswith(prefix):
                path = path[len(prefix) :]
                break
        if "$" in path:
            die(f"value file {vf!r} names another source")
        listed.append(path)
        if (root / path).is_file():
            used.append(path)
            args += ["--values", str(root / path)]
    inline = helm.get("values")
    if inline and inline.strip():
        (out / "values.yaml").write_text(inline)
        args += ["--values", str(out / "values.yaml")]
    for param in helm.get("parameters") or []:
        value = resolve(param.get("value"), facts)
        value = "" if value is None else str(value)
        flag = "--set-string" if param.get("forceString") else "--set"
        args += [flag, f"{param['name']}={clean_set(envsubst(value, env))}"]
    if helm.get("fileParameters"):
        die("fileParameters are not supported here")

    (out / "listed").write_text("".join(f"{f}\n" for f in listed))
    (out / "used").write_text("".join(f"{f}\n" for f in used))
    (out / "args").write_bytes(b"".join(x.encode() + b"\0" for x in args))
    meta = {
        "release": release,
        "namespace": namespace,
        "repo": src.get("repoURL", ""),
        "chart": src.get("chart", ""),
        "path": src.get("path", ""),
        "version": src.get("targetRevision", ""),
    }
    (out / "meta").write_text("".join(f"{k}={v}\n" for k, v in meta.items()))


if __name__ == "__main__":
    main()
