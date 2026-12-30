output "namespace" {
  description = "Namespace Kubernetes provisionné par Terraform."
  value       = kubernetes_namespace_v1.smartnotify.metadata[0].name
}

output "configmap_name" {
  description = "Nom du ConfigMap SmartNotify AI."
  value       = kubernetes_config_map_v1.smartnotify_config.metadata[0].name
}

output "pvc_name" {
  description = "Nom du volume persistant SQLite."
  value       = kubernetes_persistent_volume_claim_v1.smartnotify_data.metadata[0].name
}
