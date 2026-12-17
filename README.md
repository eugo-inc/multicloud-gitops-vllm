# Multicloud GitOps with vLLM inference: a community pattern by [Eugo](https://eugo.io/)

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)

This pattern is Red Hat's [Multicloud GitOps](https://validatedpatterns.io/patterns/multicloud-gitops/) pattern with
one application added: an OpenAI-compatible LLM server that runs on every GPU cluster the hub manages, on Google
Cloud, Azure and AWS. You install the hub once. Every OpenShift cluster you then import into Red Hat Advanced Cluster
Management (ACM) with the label `clusterGroup=group-one` gets the NVIDIA GPU stack, one GPU worker, and the server,
with no further steps.

**Community sandbox pattern by Eugo. It is not produced, supported or validated by Red Hat.**

To work with Eugo, visit [eugo.io](https://eugo.io/) or write to [info@eugo.io](mailto:info@eugo.io).

The server is the one from Eugo's single-cluster pattern,
[vllm-ray-inference-server](https://github.com/eugo-inc/vllm-ray-inference-server): one pod that runs Ray Serve LLM
with the vLLM engine. Each cluster builds the server image from this repository, using stock packages only: PyPI
wheels on NVIDIA's CUDA UBI 9 image. No Eugo package, image or registry is used.

## Read this first: each spoke costs money

- With the default `global.gpuMachineSet: create`, **every spoke gets one billable GPU machine**: a
  `g2-standard-8` with one NVIDIA L4 on Google Cloud, a `Standard_NC8as_T4_v3` with one NVIDIA T4 on Azure (Azure
  offers no L4), or a `g6.2xlarge` with one NVIDIA L4 on AWS. The cloud bills it by the hour while it runs.
- To stop that, set `global.gpuMachineSet: none` in `values-global.yaml` **in your fork**, then commit and push,
  **before** you install, and bring your own GPU worker.
- Removing a spoke from the hub, or uninstalling the pattern, does **not** delete that machine. See
  [Remove the GPU machine](#remove-the-gpu-machine).

## What runs where

| | Hub | Each `group-one` spoke |
|---|---|---|
| From Multicloud GitOps | OpenShift GitOps, ACM, Vault, External Secrets, `config-demo`, `hello-world` | OpenShift GitOps (pushed by ACM), External Secrets reading the hub's Vault, `config-demo`, `hello-world` |
| Added by this pattern | the Hugging Face token in Vault, under the `global` prefix | Node Feature Discovery and the NVIDIA GPU Operator, one GPU worker, and the inference server in namespace `vllm-inference` |

The hub runs no GPU and no server. A spoke's apps come from this repository at the branch the hub installed, so a
push changes every spoke.

How a spoke gets the server, step by step:

1. You import an OpenShift cluster into ACM on the hub with the label `clusterGroup=group-one`.
2. ACM's policies install OpenShift GitOps on it and create the clustergroup app with
   `variants/hub/values-group-one.yaml`.
3. On the spoke, an imperative job adds the GPU worker for that cloud
   (`overrides/values-gpu-machineset-create-<GCP, Azure or AWS>.yaml`), and Argo CD installs Node Feature Discovery and the
   NVIDIA GPU Operator (`overrides/values-gpu-operators-install.yaml`).
4. The spoke builds the server image from `inference-server/` (about 17 minutes on the pattern's single-cluster AWS
   runs), and the server pod starts on the GPU node, downloads the model and turns Ready.

## What is in this repository

Everything from Multicloud GitOps is kept as it is, except the single-cluster `standalone` variant, which would not
run the server. Added or changed:

- `variants/hub/values-group-one.yaml`: the spoke group, now with the `vllm-inference` namespace and the
  `ray-serve-llm` app, and two more `sharedValueFiles` for the GPU machine and the GPU operators.
- `values-global.yaml`: the pattern name and the server's settings (`gpuMachineSet`, `gpuOperators`, `model`,
  `scaleOut`).
- `values-secret.yaml.template`: the `hfmodel` secret, under the `global` prefix so that every spoke can read it.
- `charts/all/ray-serve-llm`, `charts/all/nfd-config`, `charts/all/nvidia-gpu-config` and `inference-server/`:
  copied from [vllm-ray-inference-server](https://github.com/eugo-inc/vllm-ray-inference-server) at commit
  `9807772`. The server reads its token from `secret/data/global/hfmodel` here, and the rebuild-on-commit job of the
  single-cluster pattern is not included.
- `overrides/values-gpu-machineset-create-AWS.yaml`: the framework's `create_machineset` job for AWS spokes.
- `overrides/values-gpu-machineset-create-GCP.yaml`, `overrides/values-gpu-machineset-create-Azure.yaml` and
  `ansible/create-gpu-machineset.yaml`: the same for Google Cloud and Azure spokes. The framework's job writes AWS
  MachineSets only, so this playbook copies the spoke's first worker MachineSet and applies a GPU version of it, with
  the GPU taint and label. The machine type per cloud is in `ansible/vars/gpu-machineset.yaml`.
- `scripts/render-charts.sh`, `tests/run-offline.sh`, `tests/test_spoke.py` and `tests/ansible/`: the offline checks
  ([Local checks](#local-checks)).

## Prerequisites

- **A hub cluster:** OpenShift 4.18 or newer with cluster-admin access; Multicloud GitOps sizes it at 3 control-plane
  and 3 compute nodes (see `pattern-metadata.yaml`). It needs no GPU.
- **One or more spoke clusters:** OpenShift 4.18 or newer that the hub can import, each with:
  - the internal image registry set to `Managed`, and the `Build` and `ImageRegistry` capabilities enabled, since each
    spoke builds the server image;
  - a StorageClass that provisions volumes dynamically, for the model cache;
  - an untainted x86_64 worker for the image build, since a BuildConfig cannot tolerate the GPU taint;
  - for the GPU machine job: an installer-provisioned cluster on Google Cloud, Azure or AWS. On AWS, a cluster
    installed into existing subnets is not supported by the framework's job; use `gpuMachineSet: none` there.
- **Cloud capacity for the GPU machine:**
  - AWS: quota for "Running On-Demand G and VT instances" of at least 8 vCPUs in the spoke's region (AWS's default
    is 0), and `g6.2xlarge` offered in the zone of the spoke's first worker MachineSet.
  - Google Cloud: quota for `NVIDIA_L4_GPUS` of at least 1 in the spoke's region, and `g2-standard-8` offered in the
    zone of the spoke's first worker MachineSet (for example `us-central1-a`, `-b` or `-c`).
  - Azure: quota for "Standard NCASv3_T4 Family vCPUs" of at least 8 in the spoke's region, and
    `Standard_NC8as_T4_v3` offered in the zone of the spoke's first worker MachineSet.
- **On your workstation:** podman 4.3 or newer, git, and `oc` logged in to the hub.
- **A fork of this repository**, cloned, with your branch pushed and an upstream set. Argo CD on the hub and on
  every spoke deploys what is in your fork on GitHub, not the files on your disk.

The server runs on x86_64 GPU nodes by default (`arch: amd64` in `charts/all/ray-serve-llm/values.yaml`).

## Install

1. Fork and clone this repository.
2. Edit `values-global.yaml` if needed:
   - `global.gpuMachineSet`: `create` (the default) or `none`.
   - `global.gpuOperators`: `install` (the default) or `reuse`, when every spoke already runs Node Feature Discovery
     and the NVIDIA GPU Operator.
   - `global.model.id`, `global.model.source`, `global.model.revision`: the model and its pinned Hugging Face commit.

   Commit and push.
3. Secrets are optional for the default model, which is not gated. For a gated model, copy
   `values-secret.yaml.template` to `~/.config/validated-patterns/values-secret-multicloud-gitops-vllm.yaml` and put
   your `hf_...` token in the `hftoken` field. Never commit a filled-in secrets file.
4. Log in to the hub and install:
   ```sh
   oc login --token=<token> --server=<hub-api-url>
   ./pattern.sh make install
   ```
5. Import each spoke into ACM with the label `clusterGroup=group-one`, in one of the ways the
   [Multicloud GitOps docs](https://validatedpatterns.io/patterns/multicloud-gitops/mcg-managed-cluster/) describe:
   the ACM console, the `cm` or `clusteradm` tools, or the auto-import of `overrides/values-imported-clusters.yaml`.

On each spoke, the server is ready when the pod in `vllm-inference` is Ready:

```sh
oc get pods -n vllm-inference -l app.kubernetes.io/name=ray-serve-llm
```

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

## Remove the GPU machine

On each spoke: set `global.gpuMachineSet: none`, push, wait for the sync, then delete the MachineSet named
`<infrastructure-name>-nvidia-gpu-<zone>`:

```sh
oc get machinesets -n openshift-machine-api
oc delete machineset <infrastructure-name>-nvidia-gpu-<zone> -n openshift-machine-api
```

Without the first step the job creates the machine again within 10 minutes. Removing the spoke from ACM or
uninstalling the pattern does not delete the MachineSet.

## Local checks

`tests/run-offline.sh` runs every check that needs no cluster, in the Validated Patterns utility container (it needs
docker or podman and access to charts.validatedpatterns.io):

- renders the hub and a `group-one` spoke on Google Cloud, Azure and AWS, with the GPU machine off, and with the
  cluster's own GPU operators, plus the hub's ACM policies and the server's charts on a spoke;
- checks those renders (`tests/test_spoke.py`): the hub runs no GPU and no server, the policies target
  `clusterGroup=group-one`, each cloud gets its own GPU machine job, the server reads the token under `global` and
  builds from this repository;
- syntax-checks the GPU playbook and tests its Google Cloud and Azure MachineSet templates against sample
  MachineSets (`tests/ansible/`).

## Where this has run

So far only the local checks above. The live runs come next, in this order: a hub and a spoke on Google Cloud,
then a spoke on Azure, then one on AWS. This section will list what they checked.

## Support

Support is community best effort, through
[GitHub issues](https://github.com/eugo-inc/multicloud-gitops-vllm/issues). No response time is promised. Red Hat
does not support this pattern.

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
