{{/* Common labels. */}}
{{- define "ray-serve-llm.labels" -}}
app.kubernetes.io/name: ray-serve-llm
app.kubernetes.io/part-of: multicloud-gitops-vllm
{{- end }}

{{/* True when the image is built in the cluster (no image.override). */}}
{{- define "ray-serve-llm.inClusterBuild" -}}
{{- if not .Values.image.override }}true{{ end }}
{{- end }}

{{/* True when the chart makes the build's git credentials from Vault (build.privateRepo):
     the image is built here, global.privateRepo is true (a bool from Argo CD, or the string
     "true"), no Secret of your own is named in build.sourceSecret, and build.privateRepo.key
     is set. */}}
{{- define "ray-serve-llm.privateRepoSecret" -}}
{{- $private := .Values.build.privateRepo | default dict -}}
{{- if and (include "ray-serve-llm.inClusterBuild" .) (eq (toString (.Values.global.privateRepo | default false)) "true") (not .Values.build.sourceSecret) $private.key }}true{{ end }}
{{- end }}

{{/* Name of the Secret the BuildConfig clones with; empty for none. */}}
{{- define "ray-serve-llm.sourceSecret" -}}
{{- if .Values.build.sourceSecret -}}
{{ .Values.build.sourceSecret }}
{{- else if include "ray-serve-llm.privateRepoSecret" . -}}
{{ .Values.build.privateRepo.secretName }}
{{- end -}}
{{- end }}

{{/* Image the server container runs. */}}
{{- define "ray-serve-llm.image" -}}
{{- if .Values.image.override -}}
{{ .Values.image.override }}
{{- else -}}
image-registry.openshift-image-registry.svc:5000/{{ .Release.Namespace }}/ray-serve-llm:latest
{{- end -}}
{{- end }}
