output "cluster_id" {
  description = "Managed Kubernetes cluster ID"
  value       = yandex_kubernetes_cluster.main.id
}

output "cluster_external_endpoint" {
  description = "Public Kubernetes API endpoint (empty when cluster_public_endpoint=false)"
  value       = yandex_kubernetes_cluster.main.master[0].external_v4_endpoint
}

output "cluster_internal_endpoint" {
  description = "Internal VPC Kubernetes API endpoint"
  value       = yandex_kubernetes_cluster.main.master[0].internal_v4_endpoint
}

output "container_registry_id" {
  description = "Yandex Container Registry ID"
  value       = yandex_container_registry.images.id
}

output "kms_key_id" {
  description = "KMS symmetric key ID used for Secrets encryption"
  value       = yandex_kms_symmetric_key.k8s_secrets.id
}
