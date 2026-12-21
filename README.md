# Multicloud GitOps with vLLM inference: a community pattern by [Eugo](https://eugo.io/)

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)

This pattern is Red Hat's [Multicloud GitOps](https://validatedpatterns.io/patterns/multicloud-gitops/) pattern with
one application added: an OpenAI-compatible LLM server that runs on every GPU cluster the hub manages, on Google
Cloud, Azure and AWS. You install the hub once. Every installer-provisioned OpenShift cluster on Google Cloud, Azure or
AWS that you then import into Red Hat Advanced Cluster Management (ACM) with the label `clusterGroup=group-one` gets the
NVIDIA GPU stack, one GPU worker, and the server, with no further steps (see [Prerequisites](#prerequisites) for what
each cluster needs).

**Community sandbox pattern by Eugo.**

To work with Eugo, visit [eugo.io](https://eugo.io/) or write to [info@eugo.io](mailto:info@eugo.io).

The server is Eugo's inference server, from Eugo's single-cluster pattern
[vllm-ray-inference-server](https://github.com/eugo-inc/vllm-ray-inference-server): one pod that runs Ray Serve LLM
with the vLLM engine. Each spoke builds the server image from this repository, using stock packages only: PyPI
wheels on NVIDIA's CUDA UBI 9 image. No Eugo package, image or registry is used, and the pattern does not install or
call the Performance Cloud.

## The problem it solves

Teams that run OpenShift on more than one cloud often want the same GPU workload, such as an LLM server, on clusters
in each cloud. Without automation, every cluster needs the same setup: install the GPU operators, add a GPU machine
of a type that its cloud offers, build the server image, deploy the server, and deliver the model token. Each step
differs a little from cloud to cloud. Done by hand, the clusters drift apart, and every new cluster or cloud repeats
the work.

This pattern turns that setup into one Git repository and one cluster label:

- You install one hub. It holds the configuration and, in Vault, the optional Hugging Face token.
- Importing a cluster into ACM with the label `clusterGroup=group-one` is the only step per cluster. ACM installs
  OpenShift GitOps on it. That cluster's Argo CD then applies the GPU operators, the GPU machine for its cloud, and
  the server, from this repository.
- Every spoke builds its server image from the same hash-pinned Python packages on the same base image, pinned by
  digest, whether it runs on Google Cloud, Azure or AWS.
- A change to the settings or the charts is a commit, and every spoke syncs it from Git. A new server image needs
  one rebuild command per spoke (see [Update](#update)).

In the live runs, each new spoke went from joining the hub to a server that answered in 22 to 27 minutes when the
hub installed this public repository, and in 31 to 35 minutes from a private fork, with no setup step by hand on the
spoke (see [Where this has run](#where-this-has-run)).

What each design decision buys:

- **One hub for many clusters (Multicloud GitOps):** a new cluster needs a label, not its own install.
- **A value file per cloud, chosen by the hub:** ACM reads each spoke's cloud from the spoke itself, so an
  installer-provisioned spoke on Google Cloud, Azure or AWS gets a GPU machine that its cloud offers, with no setting
  per cluster.
- **An image build inside each spoke:** you run no external image registry; each spoke builds the image and pushes it
  to its own internal registry, and you trust no prebuilt server image. The build starts from NVIDIA's base image,
  pinned by digest, and installs hash-locked PyPI packages, so the Python packages change only with a commit. A
  cluster that cannot build can run a prebuilt image instead (`image.override` in
  `charts/all/ray-serve-llm/values.yaml`). This has not been run, and no offline check covers it.
- **One server pod:** Ray Serve LLM and vLLM run in one standard pod, so the spoke needs nothing more installed to
  serve.

For how this compares with Red Hat's own AI products and with other patterns, see
[Why this pattern, and where it fits](#why-this-pattern-and-where-it-fits).

## Read this first: each spoke costs money

- By default **every spoke on Google Cloud, Azure or AWS gets one billable GPU machine**: a `g2-standard-8` with one
  NVIDIA L4 on Google Cloud, a `Standard_NC8as_T4_v3` with one NVIDIA T4 on Azure (Azure offers no L4), or a
  `g6.2xlarge` with one NVIDIA L4 on AWS. The cloud bills it by the hour while it runs.
- To stop that on a cloud, delete that cloud's file, `variants/hub/values-GCP-group-one.yaml`,
  `variants/hub/values-Azure-group-one.yaml` or `variants/hub/values-AWS-group-one.yaml`, **in your fork**, then
  commit and push, **before** you import a spoke, and bring your own GPU worker (see
  [Prerequisites](#prerequisites)). There is no switch for this in `values-global.yaml`.
- Removing a spoke from the hub, or uninstalling the pattern, does **not** delete that machine. See
  [Remove the GPU machine](#remove-the-gpu-machine).

## Why this pattern, and where it fits

This pattern shows how Multicloud GitOps puts one GPU workload on OpenShift clusters in several clouds from one hub.
Its workload is Eugo's inference server: a stock vLLM and Ray Serve LLM server that runs as one pod. You can also
use the pattern as a template for your own application (see
[Put your own application on every spoke](#put-your-own-application-on-every-spoke); those steps have not been run).

### Red Hat OpenShift AI and Red Hat AI Inference

If you need a supported way to serve models on OpenShift, use
[Red Hat OpenShift AI](https://www.redhat.com/en/products/ai/openshift-ai) or
[Red Hat AI Inference](https://www.redhat.com/en/products/ai/inference). They remain the supported servers, and this
pattern complements them.

This pattern serves with open source vLLM and Ray Serve LLM, installed from PyPI, so it needs no OpenShift AI
subscription. The server is one pod in a plain Deployment, with no KServe and no KubeRay. It does not serve one
model across several machines.

The pattern has not been tried on spokes that run OpenShift AI. If your spokes already run Node Feature Discovery
and the NVIDIA GPU Operator, as OpenShift AI GPU clusters do, see
[Reuse the spokes' GPU operators](#reuse-the-spokes-gpu-operators). That setting has been checked in the offline
renders only.

### Multicloud GitOps

This repository is [Multicloud GitOps](https://validatedpatterns.io/patterns/multicloud-gitops/) with one
application added. The hub, ACM, Vault, External Secrets and the `config-demo` and `hello-world` apps stay as they
are. On each `group-one` spoke, the pattern adds Node Feature Discovery and the NVIDIA GPU Operator, one GPU worker
for the spoke's cloud, and the inference server. It removes the single-cluster `standalone` variant, which would
not run the server, and two workflows that run only in the validatedpatterns organization (see
[What is in this repository](#what-is-in-this-repository)). Multicloud GitOps itself deploys no GPU and no GPU
workload.

### Intel's Multicloud GitOps variants

Two Intel sandbox patterns also add AI to Multicloud GitOps:
[Intel AMX accelerated Multicloud GitOps](https://validatedpatterns.io/patterns/multicloud-gitops-amx/) and
[Intel AMX accelerated Multicloud GitOps with OpenShift AI](https://validatedpatterns.io/patterns/multicloud-gitops-amx-rhoai/).
They run AI inference on Intel Xeon CPUs with Intel Advanced Matrix Extensions (AMX), and the second one adds
OpenShift AI and the OpenVINO Toolkit Operator. This pattern serves an LLM on NVIDIA GPUs instead, adds the GPU
machine on Google Cloud, Azure and AWS, and installs no OpenShift AI.

### The RAG and model-as-a-service AI patterns

The closest overlap is [AI Generation with LLM and RAG](https://validatedpatterns.io/patterns/rag-llm-gitops/) and
[RAG-LLM pattern on Microsoft Azure](https://validatedpatterns.io/patterns/azure-rag-llm-gitops/): they serve an LLM
on NVIDIA GPU nodes. Each deploys an LLM application with retrieval (RAG), with OpenShift AI, on one OpenShift
cluster, the first documented on AWS and the second on Azure.

The [RAG AI Quickstart](https://validatedpatterns.io/patterns/rag-quickstart/) and the
[MaaS Code Assistant AI Quickstart](https://validatedpatterns.io/patterns/maas-quickstart/) are application
patterns too: a chatbot that answers from your documents, and a multi-tenant code assistant with rate limits. Each
deploys on a single OpenShift cluster with OpenShift AI.

This pattern stays at the serving layer: an OpenAI-compatible API with no retrieval, no user interface, no user
accounts and no rate limits, on every cluster that the hub manages.

### Eugo's single-cluster pattern

[vLLM Ray Inference Server](https://validatedpatterns.io/patterns/vllm-ray-inference-server/) runs the same server
on one OpenShift cluster, with a notebook that times it and an optional comparison of two server images. This
pattern copies its server and charts at commit `9807772`. It has no notebook and no rebuild-on-commit job, it does
not include the image comparison, and it puts the server on every spoke that a hub manages. Use the single-cluster
pattern to measure a server on one GPU. Use this one to run the same server on many clusters.

### Eugo's role

[Eugo](https://eugo.io/) maintains this pattern as community content. Eugo is building the Performance Cloud, making
high-performance computing the default for AI, agents, scientific discovery, and enterprise data. This pattern does
not install or call the Performance Cloud. What the pattern takes from Eugo is the inference server's code, which each
spoke builds with stock packages only. Its two Eugo files,
`inference-server/serve_app.py` and `inference-server/rhvp_status.py`, carry Eugo's BSD-3-Clause license header; the
rest of the repository is Apache-2.0 (see [License](#license)).

## What runs where

```mermaid
%% Architecture of multicloud-gitops-vllm. Source for the README section "What runs where"
%% and for static/images/multicloud-gitops-vllm/architecture.svg in the docs pull request.
flowchart LR
  fork["Your fork on GitHub"]

  subgraph hub["Hub cluster (no GPU)"]
    vpo["Validated Patterns Operator"]
    hubargo["OpenShift GitOps (Argo CD)"]
    acm["Red Hat Advanced Cluster Management"]
    vault["HashiCorp Vault"]
  end

  subgraph spoke["Each group-one managed cluster: Google Cloud, Azure or AWS"]
    spokeargo["OpenShift GitOps (Argo CD)"]
    gpuops["Node Feature Discovery and NVIDIA GPU Operator"]
    job["Imperative job: GPU machine set"]
    gpunode["GPU node: one L4 or one T4"]
    eso["External Secrets Operator"]
    build["BuildConfig: server image"]
    server["Inference server pod: Ray Serve LLM and vLLM"]
  end

  vpo --> hubargo
  fork -->|"hub values"| hubargo
  hubargo --> acm
  hubargo --> vault
  acm -->|"policies install GitOps and the clustergroup app"| spokeargo
  fork -->|"group-one values and the cloud's value file"| spokeargo
  spokeargo --> gpuops
  spokeargo --> job
  job --> gpunode
  spokeargo --> build
  build --> server
  vault -->|"optional Hugging Face token"| eso
  eso --> server
  server -.->|"runs on"| gpunode
```

| | Hub | Each `group-one` spoke |
| --- | --- | --- |
| From Multicloud GitOps | OpenShift GitOps, ACM, Vault, External Secrets, `config-demo`, `hello-world` | OpenShift GitOps (pushed by ACM), External Secrets reading the hub's Vault, `config-demo`, `hello-world` |
| Added by this pattern | the Hugging Face token in Vault, under the `global` prefix | Node Feature Discovery and the NVIDIA GPU Operator, one GPU worker, and the inference server in namespace `vllm-inference` |

The hub runs no GPU and no server. A spoke's apps come from this repository at the branch the hub installed, so a
push changes every spoke.

How a spoke gets the server, step by step:

1. You import an OpenShift cluster into ACM on the hub with the label `clusterGroup=group-one`.
2. ACM's policies install OpenShift GitOps on it and create the clustergroup app with `values-global.yaml`,
   `variants/hub/values-group-one.yaml` and the file for the spoke's cloud, `variants/hub/values-<GCP, Azure or
   AWS>-group-one.yaml`. ACM fills in the cloud from the spoke's own Infrastructure object.
3. On the spoke, Argo CD installs Node Feature Discovery and the NVIDIA GPU Operator (from
   `variants/hub/values-group-one.yaml`), and an imperative job adds the GPU worker for that cloud (from the cloud's
   file).
4. The spoke builds the server image from `inference-server/` (12 to 17 minutes on the
   [live runs](#where-this-has-run) from this public repository; 19.5 to 25 minutes from a private fork, including
   the wait for its key), and the server pod starts on the GPU node, downloads the model and turns Ready.

## What is in this repository

Everything from Multicloud GitOps is kept as it is, except the single-cluster `standalone` variant
(`variants/standalone/`) and its test (`tests/ci/test_standalone.py`), which would not run the server, and two
workflows that run only in the validatedpatterns organization (`.github/workflows/sync-rhdp-branch.yml` and
`.github/workflows/update-metadata.yml`). Added or changed, besides `README.md`, which is rewritten for this pattern:

- `variants/hub/values-group-one.yaml`: the spoke group, now with the `vllm-inference` namespace and the
  `ray-serve-llm` app, and Node Feature Discovery and the NVIDIA GPU Operator (namespaces, subscriptions, and the
  `nfd-config` and `nvidia-gpu-config` apps), in three blocks marked "GPU operators".
- `variants/hub/values-AWS-group-one.yaml`, `variants/hub/values-GCP-group-one.yaml` and
  `variants/hub/values-Azure-group-one.yaml`: the GPU machine job for spokes on that cloud. The hub's ACM policy
  loads the one for the spoke's cloud, after `values-group-one.yaml`. Files under `overrides/` cannot do this: on a
  spoke they reach the apps only, never the clustergroup chart that creates namespaces, subscriptions, apps and jobs.
- `values-global.yaml`: the pattern name and the server's settings (`gpuOperators`, `model`, `scaleOut`).
- `pattern-metadata.yaml`: this pattern's name, description and URLs, the sandbox tier, its owner, the GPU worker per
  spoke, `hypershift_support: false`, and the `hub` variant only.
- `values-secret.yaml.template`: the `hfmodel` secret, under the `global` prefix so that every spoke can read it,
  and, commented out, the deploy key of a private fork ([Installing from a private fork](#installing-from-a-private-fork)).
- `charts/all/ray-serve-llm`, `charts/all/nfd-config`, `charts/all/nvidia-gpu-config` and `inference-server/`:
  copied from [vllm-ray-inference-server](https://github.com/eugo-inc/vllm-ray-inference-server) at commit
  `9807772`. The server reads its token from `secret/data/global/hfmodel` here; the rebuild-on-commit job of the
  single-cluster pattern and its RBAC are not included; the GPU Operator tolerates any `nvidia.com/gpu` taint; and
  comments that name files of that repository say so.
- `LICENSES/BSD-3-Clause.txt`: the license of the two server files ported from Eugo (see [License](#license)).
- `ansible/create-gpu-machineset.yaml`, `ansible/tasks/` and `ansible/templates/` (the Google Cloud and Azure
  MachineSet templates): the GPU machine job on Google Cloud and Azure spokes. AWS spokes use the framework's
  `create_machineset` job, which writes AWS MachineSets only, so this playbook does the same on the other two clouds:
  it copies one of the spoke's worker MachineSets (the first listed, or the first in the zones you choose) and applies
  a GPU version of it, with the GPU taint and label. The machine type and the zones per cloud are in
  `ansible/vars/gpu-machineset.yaml`.
- `overrides/values-GCP.yaml`: on Google Cloud, the server's volumes use the StorageClass `ssd-csi` instead of the
  cluster's default (see [Prerequisites](#prerequisites)).
- `scripts/render-charts.sh`, `scripts/argo_app_args.py`, `tests/run-offline.sh`, `tests/lint.sh`,
  `tests/test_spoke.py` and `tests/ansible/`: the offline checks ([Local checks](#local-checks)); `.gitignore` leaves
  out their output.
- `.ansible-lint` and `.github/linters/`: settings for the repository's lint workflows. Among them,
  `.github/linters/.gitleaks.toml` turns on gitleaks' default rules (`[extend] useDefault = true`): the copy from
  Multicloud GitOps sets no rules, so its secret scan matched nothing.
- `.github/workflows/jsonschema.yaml`: a step that checks this pattern's values files under `variants/hub/`.

## What the pattern installs, and which versions

| Component | Version | Set in | How it is held |
| --- | --- | --- | --- |
| OpenShift (hub and spokes) | 4.22 or newer (4.22.18 and 4.22.25 in the live runs) | your clusters | not set by the pattern |
| Validated Patterns clustergroup chart | `0.9.*` (0.9.62 in the offline renders) | `values-global.yaml` | version range |
| Red Hat Advanced Cluster Management (hub) | channel `release-2.16` (2.16.7 and 2.16.8 in the live runs); `acm` chart `0.2.*` | `variants/hub/values-hub.yaml` | channel, chart range |
| HashiCorp Vault (hub) | Validated Patterns `hashicorp-vault` chart `0.1.*` | `variants/hub/values-hub.yaml` | chart range |
| External Secrets Operator for Red Hat OpenShift (hub and spokes) | channel `stable-v1` (1.3.0 on the spokes in the live runs); `openshift-external-secrets` chart `0.0.*` | `variants/hub/values-hub.yaml`, `variants/hub/values-group-one.yaml` | channel, chart range |
| Red Hat OpenShift GitOps (spokes) | installed by ACM (1.22.7 in the live runs) | the framework's `acm` chart | set by the framework |
| Node Feature Discovery (spokes) | channel `stable`, `redhat-operators` (4.22.0 in the live runs) | `variants/hub/values-group-one.yaml` | channel |
| NVIDIA GPU Operator (spokes) | channel `stable`, `certified-operators` (26.7.3, driver 595.91.07, in the live runs) | `variants/hub/values-group-one.yaml` | channel |
| Server base image | `nvcr.io/nvidia/cuda:13.0.3-devel-ubi9` | `inference-server/Containerfile` | digest |
| Ray Serve LLM (`ray[llm]`) | 2.60.0 | `inference-server/requirements.in`, both locks | hashes |
| vLLM | 0.29.0 | `inference-server/requirements-x86_64.lock`, `requirements-aarch64.lock` | hashes |
| PyTorch | 2.13.0 | both locks | hashes |
| Model | `Qwen/Qwen2.5-0.5B-Instruct` at commit `7ae557604adf67be50417f59c2c2f167def9a775` | `values-global.yaml` | Hugging Face commit |

The operator channels move with the operators, with automatic install plans (`installPlanApproval: Automatic` in
`values-global.yaml`), as in Multicloud GitOps, and the clusters pull the newest chart in each range. The NVIDIA
driver follows the GPU Operator, which upgrades it automatically (`autoUpgrade: true` in
`charts/all/nvidia-gpu-config/templates/cluster-policy.yaml`). The server's Python packages change only with a
commit. The system packages that the image build installs with `dnf` are the newest in the UBI 9 repositories at
build time.

## Prerequisites

- **A hub cluster:** OpenShift 4.22 or newer with cluster-admin access; Multicloud GitOps sizes it at 3 control-plane
  and 3 compute nodes (see `pattern-metadata.yaml`). It needs no GPU.
- **One or more spoke clusters:** OpenShift 4.22 or newer that the hub can import, each with:
  - the internal image registry set to `Managed`, and the `Build` and `ImageRegistry` capabilities enabled, since each
    spoke builds the server image;
  - a StorageClass that provisions volumes dynamically, for the model cache. On Google Cloud the server uses
    `ssd-csi` (pd-ssd), which OpenShift creates there, set in `overrides/values-GCP.yaml`: Google Cloud does not
    attach the default class's pd-standard disks to the `g2-standard-8` GPU worker. On a Google Cloud Dedicated
    region, where OpenShift creates only `hyperdisk-balanced`, set a class of your own in that file;
  - an untainted x86_64 worker for the image build, since a BuildConfig cannot tolerate the GPU taint;
  - outbound internet access: to github.com (or your Git host), nvcr.io, pypi.org and files.pythonhosted.org for the
    image build, and to huggingface.co for the model. The server pod gets no proxy settings, so a spoke that reaches
    the internet only through a proxy is not supported;
  - for the GPU machine job: an installer-provisioned cluster on Google Cloud, Azure or AWS. On AWS the framework's
    job copies the first MachineSet listed by name, whatever its role or zone, and has no zone setting. A cluster
    installed into existing subnets, or with edge (Local Zone or Wavelength) or infra MachineSets, whose names sort
    before the worker ones, is not supported there; delete `variants/hub/values-AWS-group-one.yaml` in your fork;
  - or, without the job (a cloud's file deleted, or another platform), a GPU worker of your own: x86_64, with an
    NVIDIA GPU, and either no taint or a `NoSchedule` taint with the key `nvidia.com/gpu` (any value). The GPU
    Operator's driver and device plugin, and the server, tolerate only that key.
- **Cloud capacity for the GPU machine,** per GPU spoke. Quotas belong to the AWS account, Google Cloud project or
  Azure subscription, per region, so spokes that share one add up (for example 16 vCPUs for two AWS spokes in
  `us-east-1`):
  - AWS: quota for "Running On-Demand G and VT instances" of at least 8 vCPUs in the spoke's region (AWS's default
    is 0), and `g6.2xlarge` offered in the zone of the first MachineSet listed.
  - Google Cloud: quota for `NVIDIA_L4_GPUS` of at least 1 in the spoke's region and for the project-wide "GPUs (all
    regions)" (`GPUS_ALL_REGIONS`) of at least 1, and `g2-standard-8` offered in the zone of the spoke's first worker
    MachineSet (for example `us-central1-a`, `-b` or `-c`). Not every zone of a region offers it; where the first
    zone does not, list zones that do under `zones` for `GCP` in `ansible/vars/gpu-machineset.yaml` in your fork.
  - Azure: quota for "Standard NCASv3_T4 Family vCPUs" of at least 8 in the spoke's region, and
    `Standard_NC8as_T4_v3` offered in the zone of the spoke's first worker MachineSet, or in one of the zones listed
    under `zones` for `Azure` in `ansible/vars/gpu-machineset.yaml`. To run the GPU machine as a
    Spot VM instead, set `spot: true` under `Azure` in `ansible/vars/gpu-machineset.yaml` in your fork before the
    machine is created. A Spot VM needs at least 8 vCPUs of the region's Spot vCPU quota, one pool shared by every VM
    family, instead of the T4 family quota, and Azure can evict it at any time. If the job already created a GPU
    machine (for example one that failed for lack of T4 quota), delete that Machine after the change so a Spot one
    is created.
- **On your workstation:** Podman 4.3 or newer, Git, and `oc` logged in to the hub.
- **A fork of this repository**, cloned, with your branch pushed and an upstream set. Argo CD on the hub and on
  every spoke deploys what is in your fork on GitHub, not the files on your disk.

The server runs on x86_64 GPU nodes by default (`arch: amd64` in `charts/all/ray-serve-llm/values.yaml`).

## Install

1. Fork and clone this repository.
2. Edit your fork if needed:
   - No GPU machine on a cloud's spokes: delete `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml`.
   - Spokes that already run Node Feature Discovery and the NVIDIA GPU Operator: see
     [Reuse the spokes' GPU operators](#reuse-the-spokes-gpu-operators).
   - `global.model.id`, `global.model.source`, `global.model.revision` in `values-global.yaml`: the model and its
     pinned Hugging Face commit.

   Commit and push.
3. Secrets are optional for the default model,
   [`Qwen/Qwen2.5-0.5B-Instruct`](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct), which is not gated and is
   licensed under Apache-2.0. For a gated model, copy
   `values-secret.yaml.template` to `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml` and put
   your `hf_...` token in the `hftoken` field. Never commit a filled-in secrets file. The auto-import route in
   step 5 needs this file too, for the spokes' kubeconfigs.
4. Log in to the hub and install:

   ```sh
   oc login --token=<token> --server=<hub-api-url>
   ./pattern.sh make install
   ```

5. Import each spoke into ACM with the label `clusterGroup=group-one`. The live runs used two ways:
   - the auto-import of `overrides/values-imported-clusters.yaml` (runs 3 and 5; run 3 imported three spokes at
     once), as the comments in that file and in `values-secret.yaml.template` describe. It needs a secrets file
     even for the default model: add each spoke's kubeconfig to it, load it into the hub's Vault with
     `./pattern.sh make load-secrets`, then list the spoke in `overrides/values-imported-clusters.yaml`, commit and
     push;
   - ACM's command-line import (runs 1 and 2; see the
     [ACM documentation](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16)
     on importing a cluster): on the hub, a `ManagedCluster` with that label, a namespace of the same name holding a
     `KlusterletAddonConfig`, and an `auto-import-secret` with the spoke's kubeconfig.

   Other ways, not run with this pattern yet:
   - the ACM console, or the `cm` or `clusteradm` tools, as the
     [Multicloud GitOps docs](https://validatedpatterns.io/patterns/multicloud-gitops/mcg-managed-cluster/) describe;
   - the framework's `./pattern.sh make import-default-spoke`, with `VP_HUBCONFIG` and `VP_SPOKECONFIG` set to the
     hub's and the spoke's kubeconfig files under your home folder. It applies the `clusterGroup=group-one` label.

On each spoke, the server is ready when the pod in `vllm-inference` is Ready:

```sh
oc get pods -n vllm-inference -l app.kubernetes.io/name=ray-serve-llm
```

## Installing from a private fork

A private fork needs one read-only SSH deploy key. Four things clone it, and the install hands the key to each:

| What clones the fork | Where | How it gets the key |
| --- | --- | --- |
| The patterns operator and Argo CD | hub | `make install` with `TOKEN_SECRET` creates Secret `private-repo` first, and the operator copies it into Argo CD's namespace as `vp-private-repo-credentials` |
| Argo CD | each spoke | the hub's ACM policies copy `vp-private-repo-credentials` to every `group-one` spoke |
| The imperative job (GPU machine) | hub and spokes | it reads `vp-private-repo-credentials` from Argo CD's namespace |
| The server image build | each spoke | the server chart makes Secret `private-repo-ssh` from Vault (`secret/data/global/private-repo-key`) |

Steps:

1. Make a key without a passphrase, and add its public half to your fork as a deploy key. Deploy keys are read-only
   unless you allow writes. Then save GitHub's host keys:

   ```sh
   ssh-keygen -t ed25519 -N '' -C multicloud-gitops-vllm-deploy -f ~/.ssh/multicloud-gitops-vllm-deploy-key
   gh repo deploy-key add ~/.ssh/multicloud-gitops-vllm-deploy-key.pub --title multicloud-gitops-vllm-deploy \
     -R <your-org>/multicloud-gitops-vllm
   gh api meta --jq '.ssh_keys[] | "github.com " + .' > ~/.ssh/github-known-hosts
   ```

2. Copy `values-secret.yaml.template` to
   `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml`, and uncomment `bootstrap_secrets` and the
   `private-repo-key` secret in the copy. Set `url` to your fork's SSH URL, `git@github.com:<your-org>/multicloud-gitops-vllm.git`.
3. Point your clone's remote at that same URL, so that the install sends the clusters the SSH URL:

   ```sh
   git remote set-url origin git@github.com:<your-org>/multicloud-gitops-vllm.git
   ```

4. Install with the Secret's name and namespace:

   ```sh
   ./pattern.sh make TOKEN_SECRET=private-repo TOKEN_NAMESPACE=openshift-operators install
   ```

   The install first checks that your branch exists on the remote, from inside the utility container. If that
   container has no SSH access to GitHub, add `DISABLE_VALIDATE_ORIGIN=true` after running the same check yourself:
   `git ls-remote --exit-code --heads origin <branch>`.

Nothing in the repository changes: a private install sets `global.privateRepo` to true, which turns on the ACM
policies and the server chart's build key. A fork reached over HTTPS with a token works for Argo CD and the imperative
job, but the build key above is SSH only: set `build.sourceSecret` to a `kubernetes.io/basic-auth` Secret of yours
in `vllm-inference` on each spoke instead (see the comment in `variants/hub/values-group-one.yaml`).

On a spoke, check that the key arrived and that the first build cloned the fork:

```sh
oc get secret vp-private-repo-credentials -n <argo-namespace>   # vp-gitops, or openshift-gitops on older operators
oc get externalsecret private-repo-ssh -n vllm-inference          # SecretSynced
oc get builds -n vllm-inference                                   # ray-serve-llm-1 Running or Complete
```

If the first build failed because the key had not arrived yet, start another:
`oc start-build ray-serve-llm -n vllm-inference --follow`.

What to expect, and what to know, with a private fork:

- After you import a spoke, the hub's ACM policy `private-group-one-policy` shows **NonCompliant**, and on the hub
  the `acm` app shows **Degraded**. This is expected. The framework's policy
  copies the Secret into Argo CD's namespace on the spoke, which works, and also into namespace
  `multicloud-gitops-vllm-group-one`, which this pattern does not create (`global.singleArgoCD: true`). The first
  check above (`vp-private-repo-credentials` on the spoke) tells you the copy that matters arrived.
- The key is in Vault under the `global` prefix, so that every spoke can read it. Anyone who can create an
  ExternalSecret against the `vault-backend` ClusterSecretStore, on the hub or on any spoke, can read it. The key is
  read-only; remove it from your fork's deploy keys when you no longer need it.
- If the GPU machine does not appear on a spoke, read the log of the `git-init` container of the newest imperative
  job (namespace `imperative`). The framework's clone there does not fail the job when it fails.

## Use the API

The server has no authentication, so no Route is created by default. From a workstation logged in to a spoke:

```sh
oc port-forward -n vllm-inference svc/ray-serve-llm 8000:8000
curl -s http://localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "qwen2.5-0.5b-instruct", "messages": [{"role": "user", "content": "Hello"}]}'
```

The model name is `global.model.id`.

## Update

- **Settings and charts:** push to your branch. Argo CD on the hub and on every spoke syncs automatically.
- **The server image:** a push alone does not rebuild it on the spokes. On each spoke, run
  `oc start-build ray-serve-llm -n vllm-inference --follow`. A finished build rolls the server.

## Reuse the spokes' GPU operators

Every `group-one` spoke installs Node Feature Discovery and the NVIDIA GPU Operator. If your spokes already run both,
in your fork:

1. Delete the three blocks marked "GPU operators" in `variants/hub/values-group-one.yaml`: the `openshift-nfd` and
   `nvidia-gpu-operator` namespaces, the `nfd` and `nvidia` subscriptions, and the `nfd-config` and
   `nvidia-gpu-config` apps.
2. Set `global.gpuOperators: reuse` in `values-global.yaml`. This value does not remove anything by itself; it records
   what you did, and the charts read it.
3. Commit and push.

The pattern then creates no ClusterPolicy and does not change the spokes' own. Set up time-slicing, if you want it, in
that ClusterPolicy's `devicePlugin.config`.

## Put your own application on every spoke

Every `group-one` spoke runs the apps listed in `variants/hub/values-group-one.yaml`. To run your own application
on every spoke, next to the inference server or instead of it, add it to that file in your fork. Argo CD on each
spoke then deploys it from your fork, the same way it deploys the server.

These steps use the same keys as the server's own entry. They have not been run on a cluster with a second
application, so run the offline checks ([Local checks](#local-checks)) after each change.

1. Add your Helm chart as `charts/all/<your-app>/`. By this repository's convention, the application key and the
   chart folder have the same name.
2. In `variants/hub/values-group-one.yaml`, add a namespace, an Argo CD project and the application:

   ```yaml
   clusterGroup:
     namespaces:
       # ...the existing entries...
       my-app:
     argoProjects:
       # ...the existing entries...
       - my-app
     applications:
       # ...the existing entries...
       my-app:
         name: my-app
         namespace: my-app
         argoProject: my-app
         path: charts/all/my-app
   ```

   If your application needs an operator, add its Subscription under `clusterGroup.subscriptions`, as the `nfd` and
   `nvidia` entries do. For chart values, `ignoreDifferences` and a sync policy, copy the keys of the `ray-serve-llm`
   entry in the same file.
3. If your application needs a secret, add its entry to `values-secret.yaml.template` under the `global` Vault
   prefix, as the `hfmodel` entry is, with a placeholder value. Every spoke can read the `global` prefix. Put the
   real value only in your copy,
   `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml`, and never commit a filled-in file. In
   your chart, read the secret with an ExternalSecret that uses the ClusterSecretStore `vault-backend` and the key
   `secret/data/global/<secret-name>`, as `charts/all/ray-serve-llm/templates/externalsecret.yaml` does. Then load it
   into the hub's Vault with `./pattern.sh make load-secrets`. Anyone who can create an ExternalSecret against
   `vault-backend`, on the hub or on any spoke, can read a secret under `global`.
4. If your application needs a GPU, give its pods a toleration for the taint `nvidia.com/gpu` and a request for the
   resource `nvidia.com/gpu`, as `charts/all/ray-serve-llm/templates/deployment.yaml` does. The GPU worker that the
   pattern adds has one GPU, and the server takes it. So a second GPU application stays Pending until you do one of
   the following in your fork:
   - Replace the server: delete the `ray-serve-llm` application, the `vllm-inference` namespace and the
     `vllm-inference` project from `variants/hub/values-group-one.yaml`. The offline checks expect the server, so
     change `tests/test_spoke.py` too. What a removed application leaves behind on a running spoke has not been
     checked.
   - Add GPU machines: on AWS, raise `machineset_replicas` in `variants/hub/values-AWS-group-one.yaml`. On Google
     Cloud and Azure, raise `gpu_replicas` in `ansible/vars/gpu-machineset.yaml`; the job applies it only when it
     creates the GPU MachineSet, so on a spoke that already has one, scale that MachineSet instead
     (`oc scale machineset <name> -n openshift-machine-api --replicas=2`), and the job keeps the count. The cloud
     bills each machine, and each one needs its own GPU quota. This has not been run.
   - Share the GPU: turn on `timeSlicing` in `charts/all/nvidia-gpu-config/values.yaml`. The pods then take turns on
     the one GPU, and each still sees all of its memory, so lower the server's share as the comment in that file
     says. This has not been run on a cluster.
5. If your application needs no GPU and replaces the server, delete the three files
   `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml` in your fork, before you import a spoke. No spoke then
   gets a GPU machine. To also stop installing Node Feature Discovery and the NVIDIA GPU Operator on every spoke,
   delete the three blocks marked "GPU operators" in `variants/hub/values-group-one.yaml` and set
   `global.gpuOperators: reuse` in `values-global.yaml`, as [Reuse the spokes' GPU operators](#reuse-the-spokes-gpu-operators)
   does. The offline checks expect these files, these blocks and the value `install` (for example
   `test_gpu_operators_switch_matches_the_group_file`), so change `tests/test_spoke.py` too, as for replacing the
   server.
6. If your application needs a different value on one cloud, put it in `overrides/values-<GCP, Azure or AWS>.yaml`,
   which every app on a spoke of that cloud reads (`overrides/values-GCP.yaml` sets the server's disk class this
   way). Create the file if your fork does not have it: `overrides/values-Azure.yaml` does not exist by default, and a
   missing file is skipped. Keys under `clusterGroup`, such as namespaces, subscriptions, apps and jobs, do nothing in
   that file on a spoke. Put those in `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml` instead.
7. Commit and push. Argo CD on every spoke syncs the change. On a spoke, check it with
   `oc get applications.argoproj.io -A` and `oc get pods -n my-app`.

## Remove the GPU machine

In your fork, delete the file for that cloud, `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml`, push, and
wait for the spokes to sync. This turns the job off on every spoke of that cloud. Then, on each of those spokes,
delete the GPU MachineSet. Its name is `<infrastructure-name>-nvidia-gpu-<zone>`, where `<zone>` is the zone's letter
on Google Cloud (`a`), the location and zone number on Azure (`eastus1`), and the full zone on AWS (`us-east-1a`):

```sh
oc get machinesets -n openshift-machine-api | grep nvidia-gpu
oc delete machineset <name from the line above> -n openshift-machine-api
```

Without the first step the job creates the machine again within 10 minutes. Removing the spoke from ACM or
uninstalling the pattern does not delete the MachineSet.

To remove it from one spoke that leaves the hub but keeps running, delete that spoke's clustergroup app first, which
stops the job and removes everything else the pattern deployed there, then delete the GPU MachineSet:

```sh
oc delete application.argoproj.io multicloud-gitops-vllm-group-one -n <argo-namespace>   # vp-gitops, or openshift-gitops
```

To pause the machine instead, scale the GPU MachineSet to 0. On Google Cloud and Azure the job sets the replica count
only when it creates the MachineSet, so the 0 stays. On AWS the framework's job sets it back to 1 within 10 minutes.

## Uninstall

The Validated Patterns framework marks uninstalling as experimental (see the
[uninstall announcement](https://validatedpatterns.io/blog/2026-02-16-pattern-uninstall/)). These steps ran twice
with spokes attached: with three spokes in run 3 and with one in run 5 (see [Where this has run](#where-this-has-run)).
On a hub with no spoke (run 4), only `make uninstall` had anything to do, and it finished in 8 minutes. With spokes
attached, `make uninstall` timed out both times; after the spokes were detached by hand (step 4), the uninstall
finished, and the pattern's apps stayed on the spokes (step 5).

Removing a spoke from the hub, or uninstalling the pattern, does not delete a spoke's GPU machine, and the cloud
bills it while it runs. So stop the GPU machines first:

1. In your fork, delete the file of each cloud that your spokes run on,
   `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml`. Commit, push, and wait for the spokes to sync.
   Otherwise the job creates the GPU machine again within 10 minutes.
2. On each spoke, delete the GPU MachineSet, as [Remove the GPU machine](#remove-the-gpu-machine) shows.
3. Keep the spokes attached to the hub. Log in to the hub and run `./pattern.sh make uninstall`. The framework is
   meant to remove the apps on the spokes first, then detach the spokes, then remove the apps on the hub. In runs 3
   and 5 it did not: the Validated Patterns Operator (0.0.86) did not remove the apps on the spokes, waited for them,
   and `make uninstall` stopped at its time limit with `Timed out waiting on resource` (both runs set 1800 seconds; the
   framework's default is 3600). Meanwhile the operator's log, which `make uninstall` tells you how to follow,
   repeated `spoke cluster apps still exist`. With no spoke attached (run 4), `make uninstall` finished in 8 minutes.
4. If `make uninstall` timed out, detach each spoke: on the hub, run `oc delete managedcluster <name>` for each name
   that `oc get managedclusters` lists other than `local-cluster`. The operator then removes the apps on the hub and
   finishes the uninstall by itself (in run 5, 9.5 minutes after the `oc delete managedcluster` command). Run
   `./pattern.sh make uninstall` again to wait for it; in run 3, that second `make uninstall` finished in 6 minutes.
   If it stops with an error that says the pattern is not present on the cluster you are logged into, and you are
   logged in to the hub, the uninstall has already finished. The Validated Patterns Operator and OpenShift GitOps
   stay installed on the hub.
5. On each spoke, the pattern's apps are still there, and they keep syncing from your fork: in runs 3 and 5, all 7
   apps and the `vllm-inference` namespace stayed on every spoke. Removing them from a spoke that keeps running has not
   been run. Look also for the server's leftover model volume with `oc get pv`. The cloud bills its disk until it is
   deleted. The framework also leaves the operators' custom resource definitions in place.

## When the GPU machine does not start

The server pod stays Pending until the GPU node is ready, which took 6.5 to 11 minutes from the GPU MachineSet's
creation on the [live runs](#where-this-has-run). If no GPU node comes up, look at the GPU Machine on the spoke:

```sh
oc get machines -n openshift-machine-api | grep nvidia-gpu
oc get machine <name from the line above> -n openshift-machine-api -o jsonpath='{.status.errorMessage}{"\n"}'
```

- No quota, or no capacity at that moment: raise the quota or wait, then delete the Machine. The MachineSet creates a
  new one.
- The zone does not offer the machine type: on Google Cloud or Azure, list zones that do under `zones` for that cloud
  in `ansible/vars/gpu-machineset.yaml` in your fork, push, and delete the GPU MachineSet. On its next run, within 10
  minutes, the job creates one in the first listed zone that has a worker MachineSet. While a GPU MachineSet of
  another zone is there, the job leaves it as it is and creates no second one. On AWS the job has no zone setting.
- No GPU MachineSet at all: read the log of the `create-gpu-machineset` container of the newest imperative job
  (namespace `imperative`). The job says there when the cluster has no MachineSet to copy, or none in the zones you
  listed. With a private fork, also see the `git-init` note in
  [Installing from a private fork](#installing-from-a-private-fork).

## Local checks

`tests/run-offline.sh` runs every check that needs no cluster, in the Validated Patterns utility container and the
linters' own images (it needs Docker or Podman, and access to charts.validatedpatterns.io, quay.io, PyPI, docker.io,
ghcr.io and raw.githubusercontent.com):

- renders the hub as the patterns operator feeds it, and a `group-one` spoke on Google Cloud, Azure and AWS exactly as
  the hub's ACM policy feeds it: `scripts/argo_app_args.py` reads the value files and parameters from the rendered
  policy and fills in the spoke's platform, version and name. Also a spoke on a platform with no GPU machine file, a
  fork without the Google Cloud file, a fork that reuses the spokes' GPU operators, and each spoke app as the
  spoke's clustergroup chart hands it to Argo CD; then the install from a private fork: the Pattern object
  `make install` creates, the hub, spokes on all three clouds, the ACM policies and the server's chart; and the server
  chart with keda scale-out and a shared compile cache, and GPU time-slicing, which are off by default. The renders
  use clustergroup 0.9.62 and acm 0.2.13: the clusters pull the newest chart in the `0.9.*` range that
  `values-global.yaml` asks for and the `0.2.*` range of `variants/hub/values-hub.yaml`, and those were 0.9.62 and
  0.2.13 on December 17, 2026. The script warns when a newer one is out;
- checks those renders (`tests/test_spoke.py`): the hub runs no GPU and no server, the policies target
  `clusterGroup=group-one`, each spoke gets the GPU operators and its cloud's GPU machine job, the server reads the
  token under `global` and builds from this repository, and on Google Cloud its volumes use `ssd-csi`; for a private
  fork, that each of the four clones above gets the key, and that the secrets template and the server chart name the
  same Vault secret; that the GPU Operator tolerates every `nvidia.com/gpu` taint the server does; that the server's
  own code accepts the config the chart renders; and that the charts refuse each bad setting they check;
- syntax-checks the GPU playbook and runs its MachineSet choice and its Google Cloud and Azure templates against
  sample MachineSets (`tests/ansible/`): zones, an existing GPU MachineSet, Spot sources, the longest names, and the
  two cases where the job stops with a message (in the output, those two show as failed tasks that are rescued);
- runs the checks of the repository's lint workflows at their pinned versions (`tests/lint.sh`): ansible-lint,
  black, flake8, ruff, mypy, hadolint, markdownlint and the clustergroup schema check, plus a byte-compile of the
  Python files. Super linter's other checks (textlint, gitleaks, trivy, zizmor, actionlint and more) do not run here.

## Where this has run

Five live runs, on December 18, 20 and 21, 2026. They were works checks: does the hub put a working server on each
GPU spoke with no hand steps? They were not speed tests. Runs 1 and 2 installed the pattern from a private fork, and
runs 3 to 5 from this public repository.

### Runs 1 and 2: from a private fork, December 18, 2026

Both runs installed the pattern as a private fork with one read-only deploy key (see
[Installing from a private fork](#installing-from-a-private-fork)).

- Run 1, from commit `e26053f`: one hub on Google Cloud managed two GPU spokes, one on Google Cloud and one on AWS,
  one after the other.
- Run 2, from commit `f0bbbf2` plus one changed line on a temporary branch (`spot: true` under `Azure` in
  `ansible/vars/gpu-machineset.yaml`, see [Prerequisites](#prerequisites)): a new hub on Google Cloud, the same size
  as in run 1, managed one GPU spoke on Azure. The Azure subscription had no T4 family quota, so the GPU machine ran
  as a Spot VM.

| | Hub (one per run) | Google Cloud spoke | AWS spoke | Azure spoke |
| --- | --- | --- | --- | --- |
| Region | Google Cloud `us-central1` | Google Cloud `us-central1` | AWS `us-east-1` | Azure `eastus` |
| OpenShift | 4.22.25 | 4.22.25 | 4.22.18 | 4.22.25 |
| Nodes | 3 x `n2-standard-16` (compact) | 3 x `n2-standard-8` (compact) | 3 x `m5.2xlarge` (compact) | 3 x `Standard_D8s_v4` (compact) |
| GPU worker (added by the pattern) | none | 1 x `g2-standard-8`, NVIDIA L4, `us-central1-a` | 1 x `g6.2xlarge`, NVIDIA L4, `us-east-1a` | 1 x `Standard_NC8as_T4_v3`, NVIDIA T4, Spot VM, `eastus` zone 1 |
| Model volume | none | 50 GiB on `ssd-csi` | 50 GiB on `gp3-csi` | 50 GiB on `managed-csi` |

Versions the clusters installed: ACM 2.16.7 on both hubs; on each spoke OpenShift GitOps 1.22.7, Node Feature
Discovery 4.22.0, the NVIDIA GPU Operator 26.7.3 (driver 595.91.07) and External Secrets 1.3.0.

On each spoke, all of the following was checked. No setup step was done by hand on the spoke:

- The spoke was imported with ACM's command-line import: on the hub, a `ManagedCluster` with the label
  `clusterGroup=group-one`, a `KlusterletAddonConfig`, and an `auto-import-secret` holding the spoke's kubeconfig.
  The spoke joined the hub's ACM, and ACM detected its cloud.
- ACM installed OpenShift GitOps and the clustergroup app, with the value file for the spoke's cloud. All 7 spoke
  apps were Synced and Healthy. The 5 `group-one` policies were Compliant, and `private-group-one-policy` was
  NonCompliant, as expected with a private fork (see above).
- Node Feature Discovery and the NVIDIA GPU Operator installed. The imperative job added the cloud's GPU MachineSet
  in the first zone; no cloud was out of GPU capacity. The node came up with `nvidia.com/gpu: 1`.
- On Azure, the GPU MachineSet asked for a Spot VM, and Azure's own record of the VM showed priority Spot, eviction
  policy Delete and the regular price as its price limit. Azure did not evict it during the checks.
- The spoke built the server image from this repository, the model volume was Bound, and the server pod turned
  Ready on the GPU node.
- `GET /v1/models` listed `qwen2.5-0.5b-instruct`, and one chat completion returned a correct one-sentence answer.
- Removing the spoke from the hub (`oc delete managedcluster`) took 41-45 seconds.

Timings (minutes, from the clusters' own timestamps):

| Step | Google Cloud spoke | AWS spoke | Azure spoke |
| --- | --- | --- | --- |
| Create the spoke cluster (`openshift-install`) | 40 | 40 | 37 |
| Join the hub | 0.2 | 0.2 | 0.3 |
| Join to the GPU operators installed | 5 | 3 | 4 |
| GPU MachineSet created to GPU usable | 10 | 6.5 | 8 |
| Join to the spoke reading the hub's Vault | about 15 | about 8 | about 11 |
| Server image build, including the wait for its key | 23 | 25 | 19.5 |
| Server pod created to Ready (image pull, model download, vLLM start) | 7 | 6 | 5 |
| Join to the server answering | 35 | 35 | 31 |

The hubs took 42 and 37 minutes to create and 14 and 12 minutes for `make install`. A new spoke cannot read the
hub's Vault until the hub's Vault job, which runs every 5 minutes, registers it, and External Secrets then retries
with a growing delay. So the server build waits for its key and starts late. It recovered on its own on all three
spokes; no restart was needed.

### Runs 3 and 4: from the public repository, December 20, 2026

Both runs installed the pattern from this repository over HTTPS, with no deploy key and no secrets file for the
model. Each hub installed a temporary branch of this repository that started at `main` commit `11b2c6b` and set one
documented option, `spot: true` under `Azure` in `ansible/vars/gpu-machineset.yaml`, because the Azure subscription
has no T4 family quota. Later commits on the branch made the import (run 3) and step 1 of [Uninstall](#uninstall).

- Run 3: a new hub on AWS, of the size in `pattern-metadata.yaml`, managed three new GPU spokes at the same time,
  one on AWS, one on Google Cloud and one on Azure. All three were imported with the auto-import of
  `overrides/values-imported-clusters.yaml` ([Install](#install) step 5): `./pattern.sh make load-secrets` put
  their kubeconfigs in the hub's Vault, and one commit listed the three in that file. The server on every spoke
  answered. The run then followed [Uninstall](#uninstall) with the three spokes attached (see below).
- Run 4: a new hub on Azure installed the pattern, and every hub check that needs no spoke passed. No spoke joined
  it, so its ACM policies were not evaluated. The maintainers' test scripts could not create the cloud account for
  the spoke cluster's installer, so the spoke cluster was never created. This had nothing to do with the pattern.
  The run then followed [Uninstall](#uninstall) on the hub. Run 5 (below) checked a spoke managed by a hub on Azure.

| | Run 3 hub | Run 4 hub | AWS spoke | Google Cloud spoke | Azure spoke |
| --- | --- | --- | --- | --- | --- |
| Region | AWS `us-east-1` | Azure `eastus` | AWS `us-east-1` | Google Cloud `us-central1` | Azure `eastus` |
| OpenShift | 4.22.18 | 4.22.25 | 4.22.18 | 4.22.25 | 4.22.25 |
| Nodes | 3 x `m5.xlarge` control plane, 3 x `m5.2xlarge` compute | 3 x `Standard_D16ds_v4` (compact) | 3 x `m5.2xlarge` (compact) | 3 x `n2-standard-8` (compact) | 3 x `Standard_D8s_v4` (compact) |
| GPU worker (added by the pattern) | none | none | 1 x `g6.2xlarge`, NVIDIA L4, `us-east-1a` | 1 x `g2-standard-8`, NVIDIA L4, `us-central1-a` | 1 x `Standard_NC8as_T4_v3`, NVIDIA T4, Spot VM, `eastus` zone 1 |
| Model volume | none | none | 50 GiB on `gp3-csi` | 50 GiB on `ssd-csi` | 50 GiB on `managed-csi` |

Versions the clusters installed: ACM 2.16.8 and the Validated Patterns Operator 0.0.86 on both hubs; on each spoke
the same versions as in runs 1 and 2.

On each spoke of run 3, all of the following was checked. No setup step was done by hand on the spoke:

- On the hub, the `acm` app synced the import commit about 4.5 minutes after the push and created a
  `ManagedCluster` with the label `clusterGroup=group-one` for each spoke. Each spoke's `auto-import-secret` came
  from Vault through an ExternalSecret. The three spokes joined within 11 seconds of each other.
- All 7 spoke apps were Synced and Healthy, and all 20 ACM policies (the 5 `group-one` policies and their copies
  for each spoke) were Compliant. With no deploy key, there is no `private-group-one-policy`.
- No key was handed out: no spoke had `vp-private-repo-credentials` or a `private-repo-ssh` ExternalSecret, and
  each server build cloned this repository over HTTPS with no source secret.
- Node Feature Discovery and the NVIDIA GPU Operator installed. On its first run, 10 minutes after the joins, the
  imperative job added the cloud's GPU MachineSet in the first zone; no cloud was out of GPU capacity. The node came
  up with `nvidia.com/gpu: 1`. On Azure, the GPU MachineSet asked for a Spot VM, and Azure did not evict it during
  the checks.
- The spoke built the server image from this repository, the model volume was Bound, and the server pod turned
  Ready on the GPU node.
- `GET /v1/models` listed `qwen2.5-0.5b-instruct`, and one chat completion returned HTTP 200 with an answer.

Timings (minutes, from the clusters' own timestamps):

| Step | AWS spoke | Google Cloud spoke | Azure spoke |
| --- | --- | --- | --- |
| Create the spoke cluster (`openshift-install`) | 40 | 39.5 | 37.5 |
| Import commit pushed to the hub's `acm` app synced (all three at once) | 4.5 | 4.5 | 4.5 |
| Join the hub | 0.4 | 0.2 | 0.2 |
| Join to the GPU Operator's install starting (its CSV created) | 2 | 3.5 | 4.5 |
| Join to the GPU MachineSet created (the imperative job runs every 10 minutes) | 10 | 10.5 | 10.5 |
| GPU MachineSet created to GPU usable | 7 | 8.5 | 8 |
| Join to the spoke reading the hub's Vault | about 12 | about 10 | about 8 |
| Server image build, with no key to wait for | 17 | 12 | 14 |
| Server pod created to Ready (image pull, model download, vLLM start) | 6 | 7 | 4.5 |
| Join to the server answering | about 27 | about 27 | about 23 |

Both hubs took 39 minutes to create and 15.5 minutes for `make install`. With no deploy key, the server build did
not wait for one: it started about 4 minutes after the join and took 12 to 17 minutes, against 19.5 to 25 minutes
in runs 1 and 2.

How runs 3 and 4 differ from the steps in this README:

- The hubs installed a temporary branch of this repository, not a fork (see above).
- `./pattern.sh make` ran its targets inside the framework's utility container, started with Docker, because the
  test machine has no Podman. So the Podman launcher in `./pattern.sh` did not run.
- The hub login was the installer's admin kubeconfig, not `oc login --token`.
- In run 3, the spokes' kubeconfigs in Vault were the installers' admin kubeconfigs, which do not expire.
- The clusters came from the maintainers' own install scripts, with the sizes in the table.
- Run 4's hub was a compact 3-node hub, not the 3 control-plane and 3 compute nodes in `pattern-metadata.yaml`.
- In [Uninstall](#uninstall), step 1 waited at most 10 minutes for the spokes to sync, and `make uninstall` had a
  time limit of 1800 seconds (`uninstall_wait_timeout`), not the framework's default of 3600 seconds.

[Uninstall](#uninstall) in run 3, with the three spokes attached, step by step as the section read then:

1. The commit that deletes the three cloud files synced to the spokes in 2 to 5 minutes. The imperative job's list
   then had no GPU machine step.
2. The three GPU MachineSets were deleted. The GPU machines were gone within 3 minutes on Google Cloud and Azure and
   within 15 minutes on AWS, and the job did not create them again.
3. `./pattern.sh make uninstall`, with the spokes attached, did not finish. It stopped at its 1800-second limit with
   `Timed out waiting on resource` for the Pattern. The Validated Patterns Operator (0.0.86) logged that the apps on
   the spokes were gone and moved on, but it had not deleted them. It then waited for them, and logged
   `spoke cluster apps still exist` for the 21 apps (7 on each spoke) every minute until the limit.
4. `oc delete managedcluster` for the three spokes detached them within about a minute, and the operator went on to
   remove the apps on the hub. A second `./pattern.sh make uninstall` then finished in 6 minutes.
5. At the end, the hub matched the section: no Argo CD app of the pattern, ACM removed, and the Validated Patterns
   Operator and OpenShift GitOps still installed. Each spoke still had all 7 of the pattern's apps, still syncing
   from the branch (three of them Degraded), the `vllm-inference` namespace, and its 50 GiB model volume. The GPU
   machines were gone.

In run 4, with no spoke attached, `./pattern.sh make uninstall` finished on its first try in 8 minutes, with the same
end state on the hub.

### Run 5: a hub on Azure with an Azure spoke, December 21, 2026

Run 5 checked what run 4 could not: a spoke managed by a hub on Azure. A new hub on Azure installed the pattern from
this repository over HTTPS, as in runs 3 and 4, from a temporary branch that started at `main` commit `ac8d1a2` and
set the same `spot: true` option. A new GPU spoke on Azure was imported with the auto-import file, as in run 3. Its
server answered, and the run then followed [Uninstall](#uninstall) with the spoke attached.

| | Run 5 hub | Azure spoke |
| --- | --- | --- |
| Region | Azure `eastus` | Azure `eastus` |
| OpenShift | 4.22.25 | 4.22.25 |
| Nodes | 3 x `Standard_D16ds_v4` (compact) | 3 x `Standard_D8s_v4` (compact) |
| GPU worker (added by the pattern) | none | 1 x `Standard_NC8as_T4_v3`, NVIDIA T4, Spot VM, `eastus` zone 1 |
| Model volume | none | 50 GiB on `managed-csi` |

The versions were the same as in runs 3 and 4. On the spoke, every check listed for run 3 passed, with no setup step
by hand: the import through Vault, all 7 spoke apps Synced and Healthy, all 10 ACM policies Compliant, no key handed
out, the GPU node with `nvidia.com/gpu: 1`, the server image built from this repository, and a chat completion that
returned HTTP 200. Azure's own record of the GPU VM showed priority Spot, eviction policy Delete and the regular price
as its price limit, and Azure did not evict it during the checks.

Timings (minutes, from the clusters' own timestamps):

| Step | Azure spoke |
| --- | --- |
| Create the spoke cluster (`openshift-install`) | 42 |
| Import commit pushed to the hub's `acm` app synced | 3.5 |
| Join the hub | 0.2 |
| Join to the GPU MachineSet created (the imperative job runs every 10 minutes) | 7 |
| GPU MachineSet created to GPU usable | 11 |
| Server image build, with no key to wait for | 13.5 |
| Server pod created to Ready (image pull, model download, vLLM start) | 4.5 |
| Join to the server answering | about 22.5 |

The hub took 40 minutes to create and 19.5 minutes for `make install`. Run 5 differed from the steps in this README
in the same ways as runs 3 and 4 (see above), and also in the late start of the second `make uninstall` (see below).
Like run 4's, its hub was a compact 3-node hub.

[Uninstall](#uninstall) in run 5, with the spoke attached, step by step as the section reads now:

1. The commit that deletes the Azure file synced to the spoke in 3 minutes.
2. The GPU MachineSet was deleted. The GPU machine was gone within 2 minutes, and the job did not create it again.
3. `./pattern.sh make uninstall`, with the spoke attached, stopped at its 1800-second limit with `Timed out waiting
   on resource`, as in run 3. The operator logged `spoke cluster apps still exist` for the spoke's 7 apps every
   minute.
4. `oc delete managedcluster` detached the spoke in about a minute. The operator then removed the apps on the hub
   and ACM, and finished the uninstall by itself 9.5 minutes after the `oc delete managedcluster` command. The
   maintainers' test script started the second `./pattern.sh make uninstall` late, by mistake, 10 minutes after that
   command and after the operator had finished, so it reported that the pattern was not present on the cluster.
   Run 5 therefore did not check that the second command waits for the operator; run 3 did (see above).
5. The hub and the spoke ended as in run 3. On the spoke, `config-demo`, `openshift-external-secrets` and
   `ray-serve-llm` turned Degraded within about 3 minutes after the hub's Vault was removed. Before that, from step 2
   on, `ray-serve-llm` was Progressing, with its server pod waiting for a GPU node.

### Not checked yet

- On Azure, the regular (not Spot) GPU machine, which is the default, and a Spot eviction with the replacement
  machine that follows it.
- A GPU other than the L4 and the T4, and more than one GPU per spoke.
- The ways to import a spoke that [Install](#install) step 5 lists as not run yet: the ACM console, the `cm` or
  `clusteradm` tools, and `./pattern.sh make import-default-spoke`.
- With the auto-import file, a spoke kubeconfig that expires, such as one from `oc login`. Runs 3 and 5 loaded
  the installers' kubeconfigs, which do not expire.
- Removing the pattern's apps from a spoke that keeps running after [Uninstall](#uninstall). In runs 3 and 5 they
  stayed on every spoke.
- [Put your own application on every spoke](#put-your-own-application-on-every-spoke), and a prebuilt server image
  (`image.override` in `charts/all/ray-serve-llm/values.yaml`).
- Speed, load, long runs, upgrades, and models other than `qwen2.5-0.5b-instruct`.
- On a cluster, three behaviors of the GPU job that a default install does not use: the `zones` setting, keeping a
  replica count set by hand, and leaving a GPU MachineSet of another name alone. They ran only in the offline tests
  ([Local checks](#local-checks)).

## Support

Support is community best effort, through
[GitHub issues](https://github.com/eugo-inc/multicloud-gitops-vllm/issues). No response time is promised.

## License

This repository is licensed under [Apache-2.0](LICENSE), as Multicloud GitOps is. Server code ported from Eugo is
licensed under BSD-3-Clause, Copyright (c) 2026, Eugo; those files say so in their header (see
[LICENSES/](LICENSES/)). Packages installed at build time keep their own licenses.

## Trademarks

Red Hat, Red Hat OpenShift and OpenShift are trademarks or registered trademarks of Red Hat, LLC or its
subsidiaries in the United States and other countries. vLLM and Ray are trademarks of LF Projects, LLC. NVIDIA and
CUDA are trademarks or registered trademarks of NVIDIA Corporation. Google Cloud is a trademark of Google LLC. Azure
is a trademark of the Microsoft group of companies. AWS is a trademark of Amazon.com, Inc. or its affiliates. Other names are trademarks of their respective owners. They are
used here only to identify the software and services this pattern uses, and their use does not imply endorsement.
