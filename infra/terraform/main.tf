resource "kubernetes_namespace_v1" "smartnotify" {
  metadata {
    name = var.namespace
    labels = {
      "app.kubernetes.io/part-of"    = "smartnotify-ai"
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
}

resource "kubernetes_config_map_v1" "smartnotify_config" {
  metadata {
    name      = "smartnotify-config"
    namespace = kubernetes_namespace_v1.smartnotify.metadata[0].name
  }

  data = {
    SMARTNOTIFY_ENV               = "production"
    SMARTNOTIFY_DB_PATH           = "/data/smartnotify.sqlite3"
    SMARTNOTIFY_WHISPER_MODEL     = var.whisper_model
    SMARTNOTIFY_CPU_THREADS       = "2"
    SMARTNOTIFY_TRUSTED_PROXY_IPS = "10.0.0.0/8,172.16.0.0/12,127.0.0.1"
  }
}

resource "kubernetes_persistent_volume_claim_v1" "smartnotify_data" {
  metadata {
    name      = "smartnotify-data-pvc"
    namespace = kubernetes_namespace_v1.smartnotify.metadata[0].name
  }

  spec {
    access_modes = ["ReadWriteOnce"]
    resources {
      requests = {
        storage = var.storage_size
      }
    }
  }
}
