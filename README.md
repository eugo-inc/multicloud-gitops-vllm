# Multicloud GitOps with vLLM inference, a community pattern by [Eugo](https://eugo.io/)

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)

This pattern takes Red Hat's [Multicloud GitOps](https://validatedpatterns.io/patterns/multicloud-gitops/) pattern and
adds one application, an OpenAI-compatible LLM server that runs on every GPU cluster the hub manages. You install the
hub once. After that, any installer-provisioned OpenShift cluster on Google Cloud, Azure or AWS that you import into Red
Hat Advanced Cluster Management (ACM) with the label `clusterGroup=group-one` gets the NVIDIA GPU stack, one GPU worker
and the server, with no further steps. [Prerequisites](#prerequisites) lists what each cluster needs beforehand.

**Community sandbox pattern by Eugo.**

To work with Eugo, visit [eugo.io](https://eugo.io/) or write to [info@eugo.io](mailto:info@eugo.io).

The server comes from Eugo's single-cluster pattern,
[vllm-ray-inference-server](https://github.com/eugo-inc/vllm-ray-inference-server), and runs Ray Serve LLM with the vLLM
engine in one pod. Each managed cluster, which this page calls a spoke, builds the server image from this repository
using stock PyPI wheels on NVIDIA's CUDA UBI 9 image. No Eugo package, image or registry is used, and the pattern does
not install or call the Performance Cloud.

## The problem it solves

Teams that run OpenShift on more than one cloud often want the same GPU workload, such as an LLM server, in each of
them. Setting that up by hand means installing the GPU operators on every cluster, adding a GPU machine of a type its
cloud offers, building the server image, deploying the server and delivering the model token. The details differ a
little on each cloud, so the clusters drift apart, and every new cluster means doing it all again.

Here the whole setup lives in one Git repository, and a cluster opts in with a label. The hub holds the configuration
and, in Vault, the optional Hugging Face token. When you import a cluster with `clusterGroup=group-one`, ACM installs
OpenShift GitOps on it, and that cluster's own Argo CD applies the GPU operators, the GPU machine for its cloud and the
server. Later changes to the settings or the charts are commits that every spoke syncs from Git. Only a new server image
needs a command on each spoke (see [Update](#update)).

In the live runs, a new spoke was answering requests 22 to 27 minutes after it joined the hub when the hub installed
this public repository, and after 31 to 35 minutes from a private fork. Nothing was set up by hand on the spoke (see
[Where this has run](#where-this-has-run)).

A few design decisions shape how this works:

- The hub picks the value file for each cloud. ACM reads the cloud from the spoke itself, so an installer-provisioned
  spoke on Google Cloud, Azure or AWS gets a GPU machine that its cloud offers without any setting per cluster.
- Each spoke builds the server image and pushes it to its own internal registry, so you do not run an external registry
  or trust a prebuilt server image. The build starts from NVIDIA's base image, pinned by digest, and installs
  hash-locked PyPI packages, which means the Python packages change only with a commit. For a cluster that cannot build,
  you can set a prebuilt image in `image.override` in `charts/all/ray-serve-llm/values.yaml`. That option has not been
  run, and no offline check covers it.
- Ray Serve LLM and vLLM run together in one standard pod, so serving needs nothing else installed on the spoke.

[Why this pattern, and where it fits](#why-this-pattern-and-where-it-fits) compares it with Red Hat's own AI products
and with other patterns.

## Each spoke costs money

By default, **every spoke on Google Cloud, Azure or AWS gets one billable GPU machine**, and the cloud charges for it by
the hour while it runs.

| Cloud | GPU machine |
| --- | --- |
| Google Cloud | `g2-standard-8` with one NVIDIA L4 |
| Azure | `Standard_NC8as_T4_v3` with one NVIDIA T4 (Azure offers no L4) |
| AWS | `g6.2xlarge` with one NVIDIA L4 |

Removing a spoke from the hub, or uninstalling the pattern, does **not** delete that machine. You have to [remove the
GPU machine](#remove-the-gpu-machine) yourself.

If you do not want the machine on a cloud, delete that cloud's file **in your fork**, then commit and push **before**
you import a spoke, and bring your own GPU worker (see [Prerequisites](#prerequisites)). The files are
`variants/hub/values-GCP-group-one.yaml`, `variants/hub/values-Azure-group-one.yaml` and
`variants/hub/values-AWS-group-one.yaml`. There is no switch for this in `values-global.yaml`.

## Why this pattern, and where it fits

The pattern shows how Multicloud GitOps can put one GPU workload on OpenShift clusters in several clouds from a single
hub. You can also use it as a template for an application of your own, although the steps in [Put your own application
on every spoke](#put-your-own-application-on-every-spoke) have not been run.

### Red Hat OpenShift AI and Red Hat AI Inference

If you need a supported way to serve models on OpenShift, use [Red Hat OpenShift
AI](https://www.redhat.com/en/products/ai/openshift-ai) or [Red Hat AI
Inference](https://www.redhat.com/en/products/ai/inference). They remain the supported servers, and this pattern
complements them.

This pattern serves with open source vLLM and Ray Serve LLM from PyPI, so it needs no OpenShift AI subscription. The
server is one pod in a plain Deployment, without KServe or KubeRay, and it does not serve one model across several
machines.

The pattern has not been tried on spokes that run OpenShift AI. If your spokes already run Node Feature Discovery and
the NVIDIA GPU Operator, as OpenShift AI GPU clusters do, see [Reuse the spokes' GPU
operators](#reuse-the-spokes-gpu-operators). That setting has been checked only in the offline renders.

### Multicloud GitOps

This repository is [Multicloud GitOps](https://validatedpatterns.io/patterns/multicloud-gitops/), which deploys no GPU
and no GPU workload itself, with one application added. The hub, ACM, Vault, External Secrets and the `config-demo` and
`hello-world` apps are unchanged. Each `group-one` spoke additionally gets Node Feature Discovery, the NVIDIA GPU
Operator, one GPU worker for its cloud and the inference server. The single-cluster `standalone` variant is gone because
it would not run the server, as are two workflows that run only in the validatedpatterns organization (see [What is in
this repository](#what-is-in-this-repository)).

### Intel's Multicloud GitOps variants

Two Intel sandbox patterns also add AI to Multicloud GitOps, [Intel AMX accelerated Multicloud
GitOps](https://validatedpatterns.io/patterns/multicloud-gitops-amx/) and [Intel AMX accelerated Multicloud GitOps with
OpenShift AI](https://validatedpatterns.io/patterns/multicloud-gitops-amx-rhoai/). They run AI inference on Intel Xeon
CPUs with Intel Advanced Matrix Extensions (AMX), and the second one adds OpenShift AI and the OpenVINO Toolkit
Operator. This pattern serves an LLM on NVIDIA GPUs instead, adds the GPU machine on Google Cloud, Azure and AWS, and
installs no OpenShift AI.

### The RAG and model-as-a-service AI patterns

The closest overlap is with [AI Generation with LLM and RAG](https://validatedpatterns.io/patterns/rag-llm-gitops/) and
[RAG-LLM pattern on Microsoft Azure](https://validatedpatterns.io/patterns/azure-rag-llm-gitops/), which also serve an
LLM on NVIDIA GPU nodes. Each deploys an LLM application with retrieval (RAG) and OpenShift AI on one OpenShift cluster.
The first is documented on AWS and the second on Azure.

The [RAG AI Quickstart](https://validatedpatterns.io/patterns/rag-quickstart/) deploys a chatbot that answers from your
documents, and the [MaaS Code Assistant AI Quickstart](https://validatedpatterns.io/patterns/maas-quickstart/) deploys a
multi-tenant code assistant with rate limits. Both run on a single OpenShift cluster with OpenShift AI.

This pattern stops at the serving layer. It gives every managed cluster an OpenAI-compatible API and leaves retrieval,
the user interface, user accounts and rate limits to you.

### Eugo's single-cluster pattern

[vLLM Ray Inference Server](https://validatedpatterns.io/patterns/vllm-ray-inference-server/) runs the same server on
one OpenShift cluster, with a notebook that times it and an optional comparison of two server images. Use that one to
measure a server on one GPU, and this one to run the same server on many clusters. This pattern copies its server and
charts at commit `9807772` and leaves out the notebook, the rebuild-on-commit job and the image comparison.

### Eugo's role

[Eugo](https://eugo.io/) maintains this pattern as community content. Eugo is building the Performance Cloud, making
high-performance computing the default for AI, agents, scientific discovery, and enterprise data. This pattern does not
install or call the Performance Cloud. It uses only the inference server's code from Eugo, which each spoke builds with
stock packages. The two Eugo files, `inference-server/serve_app.py` and `inference-server/rhvp_status.py`, carry Eugo's
BSD-3-Clause license header, and the rest of the repository is Apache-2.0 (see [License](#license)).

## What runs where

```mermaid
%% Architecture of multicloud-gitops-vllm. Source for the README section "What runs where"
%% and for static/images/multicloud-gitops-vllm/architecture.svg in the docs pull request.
flowchart TB
  fork["Your fork on GitHub"]

  subgraph hub["Hub cluster (no GPU)"]
    vpo["Validated Patterns Operator"]
    hubargo["OpenShift GitOps (Argo CD)"]
    acm["Red Hat Advanced Cluster Management"]
    vault["HashiCorp Vault"]
  end

  subgraph spoke["Each managed cluster on Google Cloud, Azure or AWS"]
    spokeargo["OpenShift GitOps (Argo CD)"]
    gpuops["Node Feature Discovery and NVIDIA GPU Operator"]
    job["Imperative job that adds the GPU machine set"]
    build["BuildConfig for the server image"]
    eso["External Secrets Operator"]
    server["Inference server pod (Ray Serve LLM and vLLM)"]
    gpunode["GPU node (L4 on Google Cloud and AWS, T4 on Azure)"]
  end

  vpo --> hubargo
  fork -->|"hub values"| hubargo
  hubargo --> acm
  hubargo --> vault
  acm -->|"policies install GitOps and the clustergroup app"| spokeargo
  fork -->|"group-one values and the cloud's value file"| spokeargo
  spokeargo --> eso
  spokeargo --> build
  spokeargo --> gpuops
  spokeargo --> job
  vault -->|"optional Hugging Face token"| eso
  eso --> server
  build -->|"image"| server
  gpuops -->|"driver and device plugin"| gpunode
  job -->|"creates"| gpunode
  server -.->|"runs on"| gpunode
```

| | Hub | Each `group-one` spoke |
| --- | --- | --- |
| From Multicloud GitOps | OpenShift GitOps, ACM, Vault, External Secrets, `config-demo`, `hello-world` | OpenShift GitOps (pushed by ACM), External Secrets reading the hub's Vault, `config-demo`, `hello-world` |
| Added by this pattern | the Hugging Face token in Vault, under the `global` prefix | Node Feature Discovery and the NVIDIA GPU Operator, one GPU worker, and the inference server in namespace `vllm-inference` |

The hub runs no GPU and no server. A spoke's apps come from this repository at the branch the hub installed, so a push
changes every spoke. A spoke gets the server like this:

1. You import an OpenShift cluster into ACM on the hub with the label `clusterGroup=group-one`.
2. ACM's policies install OpenShift GitOps on it and create the clustergroup app with `values-global.yaml`,
   `variants/hub/values-group-one.yaml` and the file for the spoke's cloud, `variants/hub/values-<GCP, Azure or
   AWS>-group-one.yaml`. ACM fills in the cloud from the spoke's own Infrastructure object.
3. On the spoke, Argo CD installs Node Feature Discovery and the NVIDIA GPU Operator from
   `variants/hub/values-group-one.yaml`, and an imperative job adds the GPU worker described in the cloud's file.
4. The spoke builds the server image from `inference-server/`. In the [live runs](#where-this-has-run) this took 12 to
   17 minutes from this public repository, and 19.5 to 25 minutes from a private fork, including the wait for its key.
5. The server pod starts on the GPU node, downloads the model and turns Ready.

## What is in this repository

Everything from Multicloud GitOps is kept as it is, with a few exceptions. The single-cluster `standalone` variant
(`variants/standalone/`) and its test (`tests/ci/test_standalone.py`) are removed because they would not run the server.
Two workflows, `.github/workflows/sync-rhdp-branch.yml` and `.github/workflows/update-metadata.yml`, are removed because
they run only in the validatedpatterns organization. `README.md` is rewritten for this pattern, and the following files
are added or changed.

| Path | What it does here |
| --- | --- |
| `variants/hub/values-group-one.yaml` | Defines the spoke group. It now has the `vllm-inference` namespace and the `ray-serve-llm` app, plus Node Feature Discovery and the NVIDIA GPU Operator (namespaces, subscriptions, and the `nfd-config` and `nvidia-gpu-config` apps) in three blocks marked "GPU operators". |
| `variants/hub/values-AWS-group-one.yaml`, `variants/hub/values-GCP-group-one.yaml`, `variants/hub/values-Azure-group-one.yaml` | Add the GPU machine job for spokes on that cloud. The hub's ACM policy loads the matching one after `values-group-one.yaml`. |
| `values-global.yaml` | Holds the pattern name and the server's settings (`gpuOperators`, `model`, `scaleOut`). |
| `pattern-metadata.yaml` | Holds this pattern's name, description and URLs, the sandbox tier, its owner, the GPU worker per spoke, `hypershift_support: false`, and the `hub` variant only. |
| `values-secret.yaml.template` | Has the `hfmodel` secret under the `global` prefix, so that every spoke can read it, and the deploy key of a private fork, commented out ([Installing from a private fork](#installing-from-a-private-fork)). |
| `charts/all/ray-serve-llm`, `charts/all/nfd-config`, `charts/all/nvidia-gpu-config`, `inference-server/` | Copied from [vllm-ray-inference-server](https://github.com/eugo-inc/vllm-ray-inference-server) at commit `9807772`, with the changes listed below. |
| `LICENSES/BSD-3-Clause.txt` | The license of the two server files ported from Eugo (see [License](#license)). |
| `ansible/create-gpu-machineset.yaml`, `ansible/tasks/`, `ansible/templates/` | The GPU machine job for Google Cloud and Azure spokes, with a MachineSet template for each. The machine type and the zones per cloud are in `ansible/vars/gpu-machineset.yaml`. |
| `overrides/values-GCP.yaml` | Puts the server's volumes on the StorageClass `ssd-csi` on Google Cloud instead of the cluster's default (see [Prerequisites](#prerequisites)). |
| `scripts/render-charts.sh`, `scripts/argo_app_args.py`, `tests/run-offline.sh`, `tests/lint.sh`, `tests/test_spoke.py`, `tests/ansible/` | The offline checks ([Local checks](#local-checks)). `.gitignore` leaves out their output. |
| `.ansible-lint`, `.github/linters/` | Settings for the repository's lint workflows. `.github/linters/.gitleaks.toml` turns on gitleaks' default rules (`[extend] useDefault = true`), because the copy from Multicloud GitOps sets no rules and its secret scan matched nothing. |
| `.github/workflows/jsonschema.yaml` | Has a step that checks this pattern's values files under `variants/hub/`. |

The copied charts differ from the single-cluster pattern in a few ways. The server reads its token from
`secret/data/global/hfmodel`, the GPU Operator tolerates any `nvidia.com/gpu` taint, and the rebuild-on-commit job and
its RBAC are left out. Comments that name files of the other repository say so.

AWS spokes use the framework's `create_machineset` job, which writes AWS MachineSets only. The playbook in `ansible/`
does the same work on Google Cloud and Azure. It copies one of the spoke's worker MachineSets (the first listed, or the
first in the zones you choose) and applies a GPU version of it, with the GPU taint and label.

The GPU machine files sit under `variants/hub/` because files under `overrides/` cannot do this. On a spoke, those reach
the apps only, never the clustergroup chart that creates namespaces, subscriptions, apps and jobs.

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
`values-global.yaml`), as in Multicloud GitOps, and the clusters pull the newest chart in each range. The NVIDIA driver
follows the GPU Operator, which upgrades it automatically (`autoUpgrade: true` in
`charts/all/nvidia-gpu-config/templates/cluster-policy.yaml`). The server's Python packages change only with a commit,
but the system packages that the image build installs with `dnf` are the newest in the UBI 9 repositories at build time.

## Prerequisites

You need a hub cluster on OpenShift 4.22 or newer with cluster-admin access. Multicloud GitOps sizes it at 3
control-plane and 3 compute nodes (see `pattern-metadata.yaml`), and it needs no GPU.

You also need one or more spoke clusters on OpenShift 4.22 or newer that the hub can import. Each spoke needs the
following:

- The internal image registry set to `Managed`, and the `Build` and `ImageRegistry` capabilities enabled, since each
  spoke builds the server image.
- An untainted x86_64 worker for that build, because a BuildConfig cannot tolerate the GPU taint.
- A StorageClass that provisions volumes dynamically, for the model cache. On Google Cloud the server uses `ssd-csi`
  (pd-ssd), which OpenShift creates there and `overrides/values-GCP.yaml` selects, because Google Cloud does not attach
  the default class's pd-standard disks to the `g2-standard-8` GPU worker. OpenShift creates only `hyperdisk-balanced`
  on a Google Cloud Dedicated region, so set a class of your own in that file there.
- Outbound internet access. The image build reaches github.com (or your Git host), nvcr.io, pypi.org and
  files.pythonhosted.org, and the server downloads the model from huggingface.co. The server pod gets no proxy settings,
  so a spoke that reaches the internet only through a proxy is not supported.
- A GPU worker, which the pattern adds on an installer-provisioned cluster on Google Cloud, Azure or AWS. On another
  platform, or if you deleted the cloud's file, bring your own x86_64 worker with an NVIDIA GPU. It must have either no
  taint or a `NoSchedule` taint with the key `nvidia.com/gpu` (any value), since the GPU Operator's driver and device
  plugin, and the server, tolerate only that key.

On AWS the framework's job copies the first MachineSet listed by name, whatever its role or zone, and has no zone
setting. It therefore does not support a cluster installed into existing subnets, or one with edge (Local Zone or
Wavelength) or infra MachineSets, whose names sort before the worker ones. For such a cluster, delete
`variants/hub/values-AWS-group-one.yaml` in your fork and add the GPU worker yourself.

Each GPU spoke also needs cloud capacity and quota in its region. Quotas belong to the AWS account, Google Cloud project
or Azure subscription, so spokes that share one add up (for example, 16 vCPUs for two AWS spokes in `us-east-1`).

| Cloud | Quota, at least | Zone that must offer the machine |
| --- | --- | --- |
| AWS | 8 vCPUs of "Running On-Demand G and VT instances" (AWS's default is 0) | `g6.2xlarge` in the zone of the first MachineSet listed |
| Google Cloud | 1 of `NVIDIA_L4_GPUS` in the region, and 1 of the project-wide "GPUs (all regions)" (`GPUS_ALL_REGIONS`) | `g2-standard-8` in the zone of the spoke's first worker MachineSet (for example `us-central1-a`, `-b` or `-c`) |
| Azure | 8 vCPUs of "Standard NCASv3_T4 Family vCPUs" | `Standard_NC8as_T4_v3` in the zone of the spoke's first worker MachineSet |

Not every zone of a region offers these machines. If the first zone does not, on Google Cloud or Azure you can list
zones that do under `zones` for `GCP` or `Azure` in `ansible/vars/gpu-machineset.yaml` in your fork.

If your Azure subscription has no T4 family quota, you can run the GPU machine as a Spot VM by setting `spot: true`
under `Azure` in that same file before the machine is created. A Spot VM uses the region's Spot vCPU quota instead, one
pool shared by every VM family, and needs at least 8 vCPUs of it. Azure can evict it at any time. If the job already
created a GPU machine (for example one that failed for lack of T4 quota), delete that Machine after the change so that a
Spot one is created.

On your workstation, install Podman 4.3 or newer and Git, and log `oc` in to the hub. Finally, you need a fork of this
repository, cloned, with your branch pushed and an upstream set. Argo CD on the hub and on every spoke deploys what is
in your fork on GitHub, not the files on your disk.

The server runs on x86_64 GPU nodes by default (`arch: amd64` in `charts/all/ray-serve-llm/values.yaml`).

## Install

1. Fork and clone this repository.
2. Edit your fork if the defaults do not suit you, then commit and push.
   - To add no GPU machine on a cloud's spokes, delete `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml`.
   - If your spokes already run Node Feature Discovery and the NVIDIA GPU Operator, follow [Reuse the spokes' GPU
     operators](#reuse-the-spokes-gpu-operators).
   - To serve another model, change `global.model.id`, `global.model.source` and `global.model.revision` (the pinned
     Hugging Face commit) in `values-global.yaml`.
3. Add secrets if you need them. The default model,
   [`Qwen/Qwen2.5-0.5B-Instruct`](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct), needs none because it is not gated
   and is licensed under Apache-2.0. For a gated model, copy `values-secret.yaml.template` to
   `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml` and put your `hf_...` token in the `hftoken`
   field. The auto-import route in step 5 needs this file too, for the spokes' kubeconfigs. Never commit a filled-in
   secrets file.
4. Log in to the hub and install:

   ```sh
   oc login --token=<token> --server=<hub-api-url>
   ./pattern.sh make install
   ```

5. Import each spoke into ACM with the label `clusterGroup=group-one`, in one of the ways below.

The live runs used two ways to import a spoke. Runs 3 and 5 used the auto-import file, and run 3 imported three spokes
with it at once. Add each spoke's kubeconfig to your secrets file (you need that file here even for the default model)
and load it into the hub's Vault with `./pattern.sh make load-secrets`. Then list the spoke in
`overrides/values-imported-clusters.yaml`, commit and push. The comments in that file and in
`values-secret.yaml.template` show the entries.

Runs 1 and 2 used ACM's command-line import, which the [ACM
documentation](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16)
describes. On the hub, you create a `ManagedCluster` with that label, a namespace of the same name holding a
`KlusterletAddonConfig`, and an `auto-import-secret` with the spoke's kubeconfig.

Two other ways exist but have not been run with this pattern yet. The [Multicloud GitOps
docs](https://validatedpatterns.io/patterns/multicloud-gitops/mcg-managed-cluster/) describe importing with the ACM
console, or the `cm` or `clusteradm` tools. The framework also has `./pattern.sh make import-default-spoke`, which
applies the `clusterGroup=group-one` label. Set `VP_HUBCONFIG` and `VP_SPOKECONFIG` to the hub's and the spoke's
kubeconfig files under your home folder before you run it.

On each spoke, the server is ready when the pod in `vllm-inference` is Ready:

```sh
oc get pods -n vllm-inference -l app.kubernetes.io/name=ray-serve-llm
```

## Installing from a private fork

A private fork needs one read-only SSH deploy key. Four things clone the fork, and the install hands the key to each:

| What clones the fork | Where | How it gets the key |
| --- | --- | --- |
| The patterns operator and Argo CD | hub | `make install` with `TOKEN_SECRET` creates Secret `private-repo` first, and the operator copies it into Argo CD's namespace as `vp-private-repo-credentials` |
| Argo CD | each spoke | the hub's ACM policies copy `vp-private-repo-credentials` to every `group-one` spoke |
| The imperative job (GPU machine) | hub and spokes | it reads `vp-private-repo-credentials` from Argo CD's namespace |
| The server image build | each spoke | the server chart makes Secret `private-repo-ssh` from Vault (`secret/data/global/private-repo-key`) |

1. Make a key without a passphrase, and add its public half to your fork as a deploy key. Deploy keys are read-only
   unless you allow writes. Then save GitHub's host keys:

   ```sh
   ssh-keygen -t ed25519 -N '' -C multicloud-gitops-vllm-deploy -f ~/.ssh/multicloud-gitops-vllm-deploy-key
   gh repo deploy-key add ~/.ssh/multicloud-gitops-vllm-deploy-key.pub --title multicloud-gitops-vllm-deploy \
     -R <your-org>/multicloud-gitops-vllm
   gh api meta --jq '.ssh_keys[] | "github.com " + .' > ~/.ssh/github-known-hosts
   ```

2. Copy `values-secret.yaml.template` to `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml`, and
   uncomment `bootstrap_secrets` and the `private-repo-key` secret in the copy. Set `url` to your fork's SSH URL,
   `git@github.com:<your-org>/multicloud-gitops-vllm.git`.
3. Point your clone's remote at that same URL, so that the install sends the clusters the SSH URL:

   ```sh
   git remote set-url origin git@github.com:<your-org>/multicloud-gitops-vllm.git
   ```

4. Install with the Secret's name and namespace:

   ```sh
   ./pattern.sh make TOKEN_SECRET=private-repo TOKEN_NAMESPACE=openshift-operators install
   ```

   The install first checks, from inside the utility container, that your branch exists on the remote. If that container
   has no SSH access to GitHub, run `git ls-remote --exit-code --heads origin <branch>` yourself and add
   `DISABLE_VALIDATE_ORIGIN=true` to the install command.

Nothing in the repository changes. A private install sets `global.privateRepo` to true, which turns on the ACM policies
and the server chart's build key. A fork reached over HTTPS with a token works for Argo CD and the imperative job, but
the build key above is SSH only. In that case, set `build.sourceSecret` to a `kubernetes.io/basic-auth` Secret of yours
in `vllm-inference` on each spoke (see the comment in `variants/hub/values-group-one.yaml`).

On a spoke, check that the key arrived and that the first build cloned the fork:

```sh
oc get secret vp-private-repo-credentials -n <argo-namespace>   # vp-gitops, or openshift-gitops on older operators
oc get externalsecret private-repo-ssh -n vllm-inference          # SecretSynced
oc get builds -n vllm-inference                                   # ray-serve-llm-1 Running or Complete
```

If the first build failed because the key had not arrived yet, start another with `oc start-build ray-serve-llm -n
vllm-inference --follow`. If the GPU machine does not appear on a spoke, read the log of the `git-init` container of the
newest imperative job (namespace `imperative`), because the job does not fail when the framework's clone there does.

After you import a spoke, the hub's ACM policy `private-group-one-policy` shows **NonCompliant** and the hub's `acm` app
shows **Degraded**. This is expected. The framework's policy copies the Secret into Argo CD's namespace on the spoke,
which works, and also into namespace `multicloud-gitops-vllm-group-one`, which this pattern does not create
(`global.singleArgoCD: true`). If `vp-private-repo-credentials` is on the spoke, the copy that matters arrived.

The key is in Vault under the `global` prefix so that every spoke can read it. That also means anyone who can create an
ExternalSecret against the `vault-backend` ClusterSecretStore, on the hub or on any spoke, can read it. The key is
read-only. Remove it from your fork's deploy keys when you no longer need it.

## Use the API

The server has no authentication, so no Route is created by default. From a workstation logged in to a spoke:

```sh
oc port-forward -n vllm-inference svc/ray-serve-llm 8000:8000
curl -s http://localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "qwen2.5-0.5b-instruct", "messages": [{"role": "user", "content": "Hello"}]}'
```

The model name is `global.model.id`.

## Update

Push changes to the settings or the charts to your branch, and Argo CD on the hub and on every spoke syncs them
automatically.

A push alone does not rebuild the server image. On each spoke, run `oc start-build ray-serve-llm -n vllm-inference
--follow`. The server rolls when the build finishes.

## Reuse the spokes' GPU operators

Every `group-one` spoke installs Node Feature Discovery and the NVIDIA GPU Operator. If your spokes already run both,
make these changes in your fork:

1. Delete the three blocks marked "GPU operators" in `variants/hub/values-group-one.yaml`. They hold the `openshift-nfd`
   and `nvidia-gpu-operator` namespaces, the `nfd` and `nvidia` subscriptions, and the `nfd-config` and
   `nvidia-gpu-config` apps.
2. Set `global.gpuOperators: reuse` in `values-global.yaml`. This value removes nothing by itself. It records what you
   did, and the charts read it.
3. Commit and push.

The pattern then creates no ClusterPolicy and does not change the spokes' own. If you want time-slicing, set it up in
that ClusterPolicy's `devicePlugin.config`.

## Put your own application on every spoke

Every `group-one` spoke runs the apps listed in `variants/hub/values-group-one.yaml`. If you add your application to
that file in your fork, Argo CD on each spoke deploys it next to the inference server, or instead of it.

These steps use the same keys as the server's own entry. They have not been run on a cluster with a second application,
so run the offline checks ([Local checks](#local-checks)) after each change.

1. Add your Helm chart as `charts/all/<your-app>/`. By this repository's convention, the application key and the chart
   folder have the same name.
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
3. If your application needs a secret, add an entry with a placeholder value to `values-secret.yaml.template`, under the
   `global` Vault prefix as the `hfmodel` entry is. Put the real value only in your copy,
   `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml`, never commit a filled-in file, and load it
   into the hub's Vault with `./pattern.sh make load-secrets`. In your chart, read the secret with an ExternalSecret
   that uses the ClusterSecretStore `vault-backend` and the key `secret/data/global/<secret-name>`, as
   `charts/all/ray-serve-llm/templates/externalsecret.yaml` does. Every spoke can read the `global` prefix, and so can
   anyone who can create an ExternalSecret against `vault-backend` on the hub or on any spoke.
4. If your application needs a GPU, give its pods a toleration for the taint `nvidia.com/gpu` and a request for the
   resource `nvidia.com/gpu`, as `charts/all/ray-serve-llm/templates/deployment.yaml` does. The GPU worker has one GPU
   and the server takes it, so your pods stay Pending until you [make room for them](#make-room-on-the-gpu).
5. If your application needs no GPU and replaces the server, delete the three files `variants/hub/values-<GCP, Azure or
   AWS>-group-one.yaml` in your fork before you import a spoke, and no spoke gets a GPU machine. To stop installing Node
   Feature Discovery and the NVIDIA GPU Operator as well, follow [Reuse the spokes' GPU
   operators](#reuse-the-spokes-gpu-operators). The offline checks expect these files, the three "GPU operators" blocks
   and the value `install` (for example `test_gpu_operators_switch_matches_the_group_file`), so change
   `tests/test_spoke.py` too.
6. If your application needs a different value on one cloud, put it in `overrides/values-<GCP, Azure or AWS>.yaml`,
   which every app on a spoke of that cloud reads. `overrides/values-GCP.yaml` sets the server's disk class this way.
   `overrides/values-Azure.yaml` does not exist by default, and a missing file is skipped, so create it if you need it.
   Keys under `clusterGroup`, such as namespaces, subscriptions, apps and jobs, do nothing in that file on a spoke. Put
   those in `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml` instead.
7. Commit and push. Argo CD on every spoke syncs the change. On a spoke, check it with `oc get applications.argoproj.io
   -A` and `oc get pods -n my-app`.

### Make room on the GPU

There are three ways to run a second GPU application, and none of them has been run on a cluster.

You can replace the server. Delete the `ray-serve-llm` application, the `vllm-inference` namespace and the
`vllm-inference` project from `variants/hub/values-group-one.yaml`, and change `tests/test_spoke.py`, since the offline
checks expect the server. What a removed application leaves behind on a running spoke has not been checked.

You can add GPU machines, each of which the cloud bills and counts against its own GPU quota. On AWS, raise
`machineset_replicas` in `variants/hub/values-AWS-group-one.yaml`. On Google Cloud and Azure, raise `gpu_replicas` in
`ansible/vars/gpu-machineset.yaml`. The job applies that number only when it creates the GPU MachineSet, so on a spoke
that already has one, scale it with `oc scale machineset <name> -n openshift-machine-api --replicas=2`. The job keeps
the count.

Or you can share the GPU by turning on `timeSlicing` in `charts/all/nvidia-gpu-config/values.yaml`. The pods then take
turns on the one GPU, and each still sees all of its memory, so lower the server's share as the comment in that file
says.

## Remove the GPU machine

In your fork, delete the file for that cloud, `variants/hub/values-<GCP, Azure or AWS>-group-one.yaml`, push, and wait
for the spokes to sync. This turns the job off on every spoke of that cloud. If you skip this step, the job creates the
machine again within 10 minutes.

Then delete the GPU MachineSet on each of those spokes. Its name is `<infrastructure-name>-nvidia-gpu-<zone>`, where
`<zone>` is the zone's letter on Google Cloud (`a`), the location and zone number on Azure (`eastus1`), and the full
zone on AWS (`us-east-1a`):

```sh
oc get machinesets -n openshift-machine-api | grep nvidia-gpu
oc delete machineset <name from the line above> -n openshift-machine-api
```

Removing the spoke from ACM or uninstalling the pattern does not delete the MachineSet.

If one spoke leaves the hub but keeps running, delete that spoke's clustergroup app first. This stops the job and
removes everything else the pattern deployed there. Then delete the GPU MachineSet as above.

```sh
oc delete application.argoproj.io multicloud-gitops-vllm-group-one -n <argo-namespace>   # vp-gitops, or openshift-gitops
```

To pause the machine instead, scale the GPU MachineSet to 0. On Google Cloud and Azure the job sets the replica count
only when it creates the MachineSet, so the 0 stays. On AWS the framework's job sets it back to 1 within 10 minutes.

## Uninstall

The Validated Patterns framework marks uninstalling as experimental (see the [uninstall
announcement](https://validatedpatterns.io/blog/2026-02-16-pattern-uninstall/)). On a hub with no spoke (run 4), only
`make uninstall` had anything to do, and it finished in 8 minutes. With spokes attached (three in run 3, one in run 5),
`make uninstall` timed out both times. The uninstall finished only after the spokes were detached by hand, and the
pattern's apps stayed on the spokes. [Uninstalling with spokes attached](#uninstalling-with-spokes-attached) has the
details.

Stop the GPU machines first, because removing a spoke from the hub or uninstalling the pattern leaves them running, and
the cloud keeps billing them.

1. In your fork, delete the file of each cloud that your spokes run on, `variants/hub/values-<GCP, Azure or
   AWS>-group-one.yaml`. Commit, push, and wait for the spokes to sync. Otherwise the job creates the GPU machine again
   within 10 minutes.
2. On each spoke, delete the GPU MachineSet, as [Remove the GPU machine](#remove-the-gpu-machine) shows.
3. Keep the spokes attached, log in to the hub and run `./pattern.sh make uninstall`. The framework is meant to remove
   the apps on the spokes, then detach the spokes, then remove the apps on the hub. In runs 3 and 5 the Validated
   Patterns Operator (0.0.86) did not remove the apps on the spokes but kept waiting for them, and `make uninstall`
   stopped at its time limit with `Timed out waiting on resource`. Meanwhile the operator's log, which `make uninstall`
   tells you how to follow, repeated `spoke cluster apps still exist`. The framework's default limit is 3600 seconds,
   and both runs set 1800.
4. If `make uninstall` timed out, detach the spokes. On the hub, run `oc delete managedcluster <name>` for each name
   that `oc get managedclusters` lists other than `local-cluster`. The operator then removes the apps on the hub and
   finishes the uninstall by itself, which took 9.5 minutes in run 5. Run `./pattern.sh make uninstall` again to wait
   for it. In run 3, that second command finished in 6 minutes. If it stops with an error that says the pattern is not
   present on the cluster you are logged into, and you are logged in to the hub, the uninstall has already finished. The
   Validated Patterns Operator and OpenShift GitOps stay installed on the hub.
5. Check what is left on each spoke. In runs 3 and 5, all 7 apps and the `vllm-inference` namespace stayed on every
   spoke, and the apps keep syncing from your fork. Removing them from a spoke that keeps running has not been run. Look
   for the server's leftover model volume with `oc get pv`, because the cloud bills its disk until it is deleted. The
   framework also leaves the operators' custom resource definitions in place.

## When the GPU machine does not start

The server pod stays Pending until the GPU node is ready, which took 6.5 to 11 minutes from the GPU MachineSet's
creation on the [live runs](#where-this-has-run). If no GPU node comes up, look at the GPU Machine on the spoke:

```sh
oc get machines -n openshift-machine-api | grep nvidia-gpu
oc get machine <name from the line above> -n openshift-machine-api -o jsonpath='{.status.errorMessage}{"\n"}'
```

If the message is about quota, or the cloud has no capacity at that moment, raise the quota or wait, then delete the
Machine. The MachineSet creates a new one.

If the zone does not offer the machine type and you are on Google Cloud or Azure, list zones that do under `zones` for
that cloud in `ansible/vars/gpu-machineset.yaml` in your fork, push, and delete the GPU MachineSet. On its next run,
within 10 minutes, the job creates one in the first listed zone that has a worker MachineSet. You have to delete the old
one because the job leaves a GPU MachineSet of another zone as it is and creates no second one. On AWS the job has no
zone setting.

If there is no GPU MachineSet at all, read the log of the `create-gpu-machineset` container of the newest imperative job
(namespace `imperative`). The job says there when the cluster has no MachineSet to copy, or none in the zones you
listed. With a private fork, also check the `git-init` container, as [Installing from a private
fork](#installing-from-a-private-fork) explains.

## Local checks

`tests/run-offline.sh` runs every check that needs no cluster, in the Validated Patterns utility container and the
linters' own images. It needs Docker or Podman, and access to charts.validatedpatterns.io, quay.io, PyPI, docker.io,
ghcr.io and raw.githubusercontent.com.

It first renders the charts the way the clusters do. The hub is rendered as the patterns operator feeds it, and a
`group-one` spoke on Google Cloud, Azure and AWS as the hub's ACM policy feeds it, with `scripts/argo_app_args.py`
reading the value files and parameters from the rendered policy and filling in the spoke's platform, version and name.
Each spoke app is rendered as the spoke's clustergroup chart hands it to Argo CD. The script also renders these
variations:

- a spoke on a platform with no GPU machine file, a fork without the Google Cloud file, and a fork that reuses the
  spokes' GPU operators
- an install from a private fork, with the Pattern object `make install` creates, the hub, spokes on all three clouds,
  the ACM policies and the server's chart
- the server chart with keda scale-out and a shared compile cache, and GPU time-slicing, which are off by default

The renders use clustergroup 0.9.62 and acm 0.2.13, which were the newest charts on December 17, 2026, in the `0.9.*`
range of `values-global.yaml` and the `0.2.*` range of `variants/hub/values-hub.yaml`. The clusters pull whatever is
newest in those ranges, so the script warns when a newer one is out.

`tests/test_spoke.py` then checks the renders:

- The hub runs no GPU and no server, and the policies target `clusterGroup=group-one`.
- Each spoke gets the GPU operators and its cloud's GPU machine job. The server reads the token under `global` and
  builds from this repository, and on Google Cloud its volumes use `ssd-csi`.
- With a private fork, each of the four clones above gets the key, and the secrets template and the server chart name
  the same Vault secret.
- The GPU Operator tolerates every `nvidia.com/gpu` taint the server does.
- The server's own code accepts the config the chart renders, and the charts refuse each bad setting they check.

The GPU playbook gets a syntax check, and `tests/ansible/` runs its MachineSet choice and its Google Cloud and Azure
templates against sample MachineSets. The samples cover zones, an existing GPU MachineSet, Spot sources, the longest
names, and the two cases where the job stops with a message. Those two show up in the output as failed tasks that are
rescued.

Last, `tests/lint.sh` runs the checks of the repository's lint workflows at their pinned versions. These are
ansible-lint, black, flake8, ruff, mypy, hadolint, markdownlint and the clustergroup schema check, plus a byte-compile
of the Python files. Super linter's other checks (textlint, gitleaks, trivy, zizmor, actionlint and more) do not run
here.

## Where this has run

The pattern had five live runs on December 18, 20 and 21, 2026. They checked that the hub puts a working server on each
GPU spoke with nothing set up by hand there. They were not speed tests.

| Run | Hub | Spokes | Installed from |
| --- | --- | --- | --- |
| 1, December 18 | Google Cloud | Google Cloud, then AWS | private fork, commit `e26053f` |
| 2, December 18 | Google Cloud | Azure | private fork, commit `f0bbbf2` plus one changed line on a temporary branch |
| 3, December 20 | AWS | AWS, Google Cloud and Azure at the same time | this repository, temporary branch from `main` commit `11b2c6b` |
| 4, December 20 | Azure | none | this repository, temporary branch from `main` commit `11b2c6b` |
| 5, December 21 | Azure | Azure | this repository, temporary branch from `main` commit `ac8d1a2` |

The Azure subscription had no T4 family quota, so every Azure GPU machine ran as a Spot VM. That is the one line changed
in run 2 and the one option set on the branches of runs 3 to 5 (`spot: true` under `Azure` in
`ansible/vars/gpu-machineset.yaml`, see [Prerequisites](#prerequisites)).

Runs 1 and 2 used one read-only deploy key, as [Installing from a private fork](#installing-from-a-private-fork)
describes. Runs 3 to 5 installed over HTTPS with no deploy key and no secrets file for the model. In those runs, later
commits on the branch made the import (runs 3 and 5) and step 1 of [Uninstall](#uninstall).

No spoke joined the hub in run 4, so its ACM policies were not evaluated, but every hub check that needs no spoke
passed. The maintainers' test scripts could not create the cloud account for the spoke cluster's installer, which had
nothing to do with the pattern. Run 5 then checked a spoke managed by a hub on Azure.

### Clusters and versions

| Hub | Region | OpenShift | Nodes | Minutes to create | Minutes for `make install` |
| --- | --- | --- | --- | --- | --- |
| Run 1 | Google Cloud `us-central1` | 4.22.25 | 3 x `n2-standard-16` (compact) | 42 | 14 |
| Run 2 | Google Cloud `us-central1` | 4.22.25 | 3 x `n2-standard-16` (compact) | 37 | 12 |
| Run 3 | AWS `us-east-1` | 4.22.18 | 3 x `m5.xlarge` control plane, 3 x `m5.2xlarge` compute | 39 | 15.5 |
| Run 4 | Azure `eastus` | 4.22.25 | 3 x `Standard_D16ds_v4` (compact) | 39 | 15.5 |
| Run 5 | Azure `eastus` | 4.22.25 | 3 x `Standard_D16ds_v4` (compact) | 40 | 19.5 |

The spokes had the same shape in every run. The pattern added the GPU worker.

| Spoke | Region | OpenShift | Nodes | GPU worker | Model volume |
| --- | --- | --- | --- | --- | --- |
| Google Cloud | `us-central1` | 4.22.25 | 3 x `n2-standard-8` (compact) | 1 x `g2-standard-8`, NVIDIA L4, `us-central1-a` | 50 GiB on `ssd-csi` |
| AWS | `us-east-1` | 4.22.18 | 3 x `m5.2xlarge` (compact) | 1 x `g6.2xlarge`, NVIDIA L4, `us-east-1a` | 50 GiB on `gp3-csi` |
| Azure | `eastus` | 4.22.25 | 3 x `Standard_D8s_v4` (compact) | 1 x `Standard_NC8as_T4_v3`, NVIDIA T4, Spot VM, `eastus` zone 1 | 50 GiB on `managed-csi` |

The hubs ran ACM 2.16.7 in runs 1 and 2, and ACM 2.16.8 with the Validated Patterns Operator 0.0.86 in runs 3 to 5.
Every spoke got OpenShift GitOps 1.22.7, Node Feature Discovery 4.22.0, the NVIDIA GPU Operator 26.7.3 (driver
595.91.07) and External Secrets 1.3.0.

### What was checked on each spoke

The spokes of runs 1 and 2 were imported with ACM's command-line import. Those of runs 3 and 5 came in through
`overrides/values-imported-clusters.yaml`, with their kubeconfigs loaded into the hub's Vault by `./pattern.sh make
load-secrets` ([Install](#install) step 5). In run 3 the hub's `acm` app synced the import commit about 4.5 minutes
after the push and created a labeled `ManagedCluster` for each spoke, with its `auto-import-secret` coming from Vault
through an ExternalSecret. The three spokes joined within 11 seconds of each other.

The following held on every spoke, with no setup step by hand:

- ACM detected the cloud and installed OpenShift GitOps and the clustergroup app with that cloud's value file. All 7
  spoke apps were Synced and Healthy.
- The 5 `group-one` policies were Compliant. Counting their copies for each spoke, that made 20 policies in run 3 and 10
  in run 5. With the private fork of runs 1 and 2, `private-group-one-policy` was NonCompliant, as expected.
- Node Feature Discovery and the NVIDIA GPU Operator installed, and the imperative job added the cloud's GPU MachineSet
  in the first zone. No cloud was out of GPU capacity. The node came up with `nvidia.com/gpu: 1`.
- The spoke built the server image from this repository, the model volume was Bound, and the server pod turned Ready on
  the GPU node.
- `GET /v1/models` listed `qwen2.5-0.5b-instruct`, and a chat completion returned an answer. In runs 1 and 2 it was a
  correct one-sentence answer. In runs 3 and 5 the check was HTTP 200 with an answer.

In runs 3 and 5, where there was no key to hand out, no spoke had `vp-private-repo-credentials` or a `private-repo-ssh`
ExternalSecret, and each server build cloned this repository over HTTPS with no source secret.

Azure did not evict a Spot VM during the checks. In runs 2 and 5, Azure's own record of the VM showed priority Spot,
eviction policy Delete and the regular price as its price limit.

In runs 1 and 2, removing the spoke from the hub with `oc delete managedcluster` took 41 to 45 seconds.

### Timings

All times are in minutes, from the clusters' own timestamps. An empty cell means there is no figure for that step in
that run.

| Step | Google Cloud, run 1 | AWS, run 1 | Azure, run 2 | AWS, run 3 | Google Cloud, run 3 | Azure, run 3 | Azure, run 5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Create the spoke cluster (`openshift-install`) | 40 | 40 | 37 | 40 | 39.5 | 37.5 | 42 |
| Import commit pushed to the hub's `acm` app synced | | | | 4.5 | 4.5 | 4.5 | 3.5 |
| Join the hub | 0.2 | 0.2 | 0.3 | 0.4 | 0.2 | 0.2 | 0.2 |
| Join to the GPU Operator's install starting (its CSV created) | | | | 2 | 3.5 | 4.5 | |
| Join to the GPU operators installed | 5 | 3 | 4 | | | | |
| Join to the GPU MachineSet created (the job runs every 10 minutes) | | | | 10 | 10.5 | 10.5 | 7 |
| GPU MachineSet created to GPU usable | 10 | 6.5 | 8 | 7 | 8.5 | 8 | 11 |
| Join to the spoke reading the hub's Vault | about 15 | about 8 | about 11 | about 12 | about 10 | about 8 | |
| Server image build (runs 1 and 2 include the wait for its key) | 23 | 25 | 19.5 | 17 | 12 | 14 | 13.5 |
| Server pod created to Ready (image pull, model download, vLLM start) | 7 | 6 | 5 | 6 | 7 | 4.5 | 4.5 |
| Join to the server answering | 35 | 35 | 31 | about 27 | about 27 | about 23 | about 22.5 |

The private-fork runs were slower because the server build had to wait for its deploy key. A new spoke cannot read the
hub's Vault until a job on the hub, which runs every 5 minutes, registers it, and External Secrets then retries with a
growing delay. The build recovered on its own on all three spokes, without a restart. In run 3, with no key to wait for,
it started about 4 minutes after the join.

### How the runs differed from these steps

Runs 3 to 5 did not follow this page exactly:

- The hubs installed a temporary branch of this repository, not a fork.
- `./pattern.sh make` ran its targets inside the framework's utility container, started with Docker because the test
  machine has no Podman. The Podman launcher in `./pattern.sh` did not run.
- The hub login was the installer's admin kubeconfig, not `oc login --token`.
- The spokes' kubeconfigs in Vault were the installers' admin kubeconfigs, which do not expire.
- The clusters came from the maintainers' own install scripts, with the sizes in the tables. The Azure hubs of runs 4
  and 5 were compact 3-node hubs, not the 3 control-plane and 3 compute nodes in `pattern-metadata.yaml`.
- Step 1 of [Uninstall](#uninstall) waited at most 10 minutes for the spokes to sync, and `make uninstall` had a time
  limit of 1800 seconds (`uninstall_wait_timeout`) instead of the framework's default of 3600 seconds.

### Uninstalling with spokes attached

Runs 3 and 5 followed [Uninstall](#uninstall) with their spokes attached, three in run 3 and one in run 5.

1. The commit that deletes the cloud files synced to the spokes in 2 to 5 minutes in run 3 and in 3 minutes in run 5.
   The imperative job's list then had no GPU machine step.
2. After the GPU MachineSets were deleted, the GPU machines were gone within 3 minutes on Google Cloud and Azure and
   within 15 minutes on AWS in run 3, and within 2 minutes in run 5. The job did not create them again.
3. `./pattern.sh make uninstall` stopped at its 1800-second limit both times with `Timed out waiting on resource` for
   the Pattern. In run 3 the Validated Patterns Operator (0.0.86) logged that the apps on the spokes were gone and moved
   on, but it had not deleted them. It then logged `spoke cluster apps still exist` every minute until the limit, for 21
   apps in run 3 (7 on each spoke) and for the spoke's 7 apps in run 5.
4. `oc delete managedcluster` detached the spokes in about a minute, and the operator went on to remove the apps on the
   hub. In run 3, a second `./pattern.sh make uninstall` then finished in 6 minutes. In run 5 the operator finished by
   itself 9.5 minutes after the `oc delete managedcluster` command. The maintainers' test script started the second
   `make uninstall` late, by mistake, 10 minutes after that command, so it reported that the pattern was not present on
   the cluster. Only run 3 therefore shows that the second command waits for the operator.
5. At the end the hub had no Argo CD app of the pattern and no ACM, and still had the Validated Patterns Operator and
   OpenShift GitOps. Each spoke still had all 7 of the pattern's apps, still syncing from the branch, along with the
   `vllm-inference` namespace and its 50 GiB model volume. The GPU machines were gone.

Three of the apps on each spoke ended up Degraded. In run 5 these were `config-demo`, `openshift-external-secrets` and
`ray-serve-llm`, within about 3 minutes after the hub's Vault was removed. From step 2 until then, `ray-serve-llm` was
Progressing, with its server pod waiting for a GPU node.

In run 4, with no spoke attached, `./pattern.sh make uninstall` finished on its first try in 8 minutes, with the same
end state on the hub.

### Not checked yet

- On Azure, the regular (not Spot) GPU machine, which is the default, and a Spot eviction with the replacement machine
  that follows it.
- A GPU other than the L4 and the T4, and more than one GPU per spoke.
- Importing a spoke with the ACM console, the `cm` or `clusteradm` tools, or `./pattern.sh make import-default-spoke`.
- With the auto-import file, a spoke kubeconfig that expires, such as one from `oc login`.
- Removing the pattern's apps from a spoke that keeps running after [Uninstall](#uninstall).
- [Reusing the spokes' GPU operators](#reuse-the-spokes-gpu-operators) on a cluster, and spokes that run OpenShift AI.
- [Putting your own application on every spoke](#put-your-own-application-on-every-spoke), and a prebuilt server image
  (`image.override` in `charts/all/ray-serve-llm/values.yaml`).
- Speed, load, long runs, upgrades, and models other than `qwen2.5-0.5b-instruct`.
- Three behaviors of the GPU job that a default install does not use. The `zones` setting, keeping a replica count set
  by hand, and leaving a GPU MachineSet of another name alone ran only in the offline tests ([Local
  checks](#local-checks)).

## Support

Support is community best effort, through [GitHub issues](https://github.com/eugo-inc/multicloud-gitops-vllm/issues). No
response time is promised.

## License

This repository is licensed under [Apache-2.0](LICENSE), as Multicloud GitOps is. Server code ported from Eugo is
licensed under BSD-3-Clause, Copyright (c) 2026, Eugo, and those files say so in their header (see
[LICENSES/](LICENSES/)). Packages installed at build time keep their own licenses.

## Trademarks

Red Hat, Red Hat OpenShift and OpenShift are trademarks or registered trademarks of Red Hat, LLC or its subsidiaries in
the United States and other countries. vLLM and Ray are trademarks of LF Projects, LLC. NVIDIA and CUDA are trademarks
or registered trademarks of NVIDIA Corporation. Google Cloud is a trademark of Google LLC. Azure is a trademark of the
Microsoft group of companies. AWS is a trademark of Amazon.com, Inc. or its affiliates. Other names are trademarks of
their respective owners. They are used here only to identify the software and services this pattern uses, and their use
does not imply endorsement.
