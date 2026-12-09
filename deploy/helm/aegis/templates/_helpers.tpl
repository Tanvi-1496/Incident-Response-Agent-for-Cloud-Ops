{{- define "aegis.fullname" -}}{{ .Release.Name | trunc 40 | trimSuffix "-" }}{{- end -}}
{{- define "aegis.labels" -}}
app.kubernetes.io/part-of: aegis
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}
{{- define "aegis.selector" -}}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}
{{- define "aegis.secretName" -}}
{{- .Values.secrets.existingSecret | default (printf "%s-secrets" (include "aegis.fullname" .)) -}}
{{- end -}}
{{- define "aegis.backendImage" -}}
{{ .Values.image.backend.repository }}:{{ .Values.image.backend.tag }}
{{- end -}}
{{- define "aegis.dep" -}}
{{- if .root.Values.bundled.enabled -}}{{ printf .bundled (include "aegis.fullname" .root) }}{{- else -}}{{ .external }}{{- end -}}
{{- end -}}

{{/* Environment shared by every backend process. Secrets come only from the Secret, never from values. */}}
{{- define "aegis.env" -}}
{{- $f := include "aegis.fullname" . -}}
{{- $s := include "aegis.secretName" . -}}
- { name: AEGIS_ENV, value: prod }
- { name: AEGIS_DATA_MODE, value: {{ .Values.dataMode | quote }} }
- name: AEGIS_DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: database-url } }
- { name: AEGIS_REDIS_URL, value: {{ include "aegis.dep" (dict "root" . "bundled" "redis://%s-redis:6379/0" "external" .Values.external.redisUrl) | quote }} }
- { name: AEGIS_QDRANT_URL, value: {{ include "aegis.dep" (dict "root" . "bundled" "http://%s-qdrant:6333" "external" .Values.external.qdrantUrl) | quote }} }
- { name: AEGIS_WARDEN_URL, value: "http://{{ $f }}-warden:8100" }
- name: AEGIS_JWT_SECRET
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: jwt-secret } }
- name: AEGIS_ALERT_WEBHOOK_SECRET
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: webhook-secret } }
- name: AEGIS_WARDEN_TOKEN
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: warden-token } }
- name: AEGIS_BOOTSTRAP_ADMIN_PASSWORD
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: bootstrap-admin-password, optional: true } }
- name: AEGIS_GEMINI_API_KEY
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: gemini-api-key, optional: true } }
- name: AEGIS_ANTHROPIC_API_KEY
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: anthropic-api-key, optional: true } }
- name: AEGIS_OPENAI_API_KEY
  valueFrom: { secretKeyRef: { name: {{ $s }}, key: openai-api-key, optional: true } }
- { name: AEGIS_LLM_PROVIDER, value: {{ .Values.llm.provider | quote }} }
- { name: AEGIS_LLM_FALLBACK, value: {{ .Values.llm.fallback | quote }} }
- { name: AEGIS_LLM_MODEL_FAST, value: {{ .Values.llm.modelFast | quote }} }
- { name: AEGIS_LLM_MODEL_STRONG, value: {{ .Values.llm.modelStrong | quote }} }
- { name: AEGIS_PROMETHEUS_URL, value: {{ .Values.observability.prometheusUrl | quote }} }
- { name: AEGIS_LOKI_URL, value: {{ .Values.observability.lokiUrl | quote }} }
- { name: AEGIS_JAEGER_URL, value: {{ .Values.observability.jaegerUrl | quote }} }
- { name: AEGIS_ALERTMANAGER_URL, value: {{ .Values.observability.alertmanagerUrl | quote }} }
- { name: AEGIS_GRAFANA_URL, value: {{ .Values.observability.grafanaUrl | quote }} }
- { name: AEGIS_REMEDIATION_NAMESPACES, value: {{ .Values.warden.namespaces | toJson | quote }} }
- { name: AEGIS_REMEDIATION_SERVICES, value: {{ .Values.warden.services | toJson | quote }} }
- { name: AEGIS_KNOWLEDGE_DIR, value: /app/knowledge }
- { name: HF_HOME, value: /data/models }
{{- end -}}

{{- define "aegis.podSecurity" -}}
securityContext: {{ toYaml .Values.podSecurityContext | nindent 2 }}
{{- end -}}
