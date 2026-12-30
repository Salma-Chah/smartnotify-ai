#!/usr/bin/env bash
set -euo pipefail

# Laboratoire local Kubernetes (kind) + Terraform + déploiement microservices SmartNotify AI
CLUSTER_NAME="${CLUSTER_NAME:-smartnotify-local}"

echo "=== 1. Création du cluster kind ==="
kind create cluster --name "$CLUSTER_NAME" --config infra/kind/kind-config.yaml || true

echo "=== 2. Provisionnement Terraform (Namespace, ConfigMap, PVC) ==="
(
  cd infra/terraform
  terraform init
  terraform plan -out=tfplan
  terraform apply -auto-approve tfplan
)

echo "=== 3. Build & chargement des images dans kind ==="
docker build -f Dockerfile.backend -t smartnotify-api:latest .
docker build -f Dockerfile.frontend -t smartnotify-proxy:latest .
kind load docker-image smartnotify-api:latest --name "$CLUSTER_NAME"
kind load docker-image smartnotify-proxy:latest --name "$CLUSTER_NAME"

echo "=== 4. Déploiement des microservices Kubernetes ==="
kubectl apply -f infra/k8s/smartnotify-stack.yaml
kubectl get pods -n smartnotify
