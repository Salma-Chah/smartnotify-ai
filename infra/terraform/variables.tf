variable "kubeconfig_path" {
  description = "Chemin vers le fichier kubeconfig (kind local)."
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "Contexte Kubernetes cible (cluster kind smartnotify-local)."
  type        = string
  default     = "kind-smartnotify-local"
}

variable "namespace" {
  description = "Namespace Kubernetes SmartNotify AI."
  type        = string
  default     = "smartnotify"
}

variable "storage_size" {
  description = "Taille du volume persistant SQLite."
  type        = string
  default     = "2Gi"
}

variable "whisper_model" {
  description = "Modèle Whisper par défaut."
  type        = string
  default     = "tiny"
}
