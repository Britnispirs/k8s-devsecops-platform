locals {
  name_prefix = "${var.project_name}-${var.environment}"
  labels = {
    project     = var.project_name
    environment = var.environment
    managed_by  = "terraform"
  }
}

resource "yandex_vpc_network" "main" {
  name   = "${local.name_prefix}-vpc"
  labels = local.labels
}

resource "yandex_vpc_gateway" "nat" {
  name = "${local.name_prefix}-nat-gw"
  shared_egress_gateway {}
}

resource "yandex_vpc_route_table" "private_egress" {
  name       = "${local.name_prefix}-rt"
  network_id = yandex_vpc_network.main.id

  static_route {
    destination_prefix = "0.0.0.0/0"
    gateway_id         = yandex_vpc_gateway.nat.id
  }
}

resource "yandex_vpc_subnet" "k8s" {
  name           = "${local.name_prefix}-k8s-subnet"
  zone           = var.default_zone
  network_id     = yandex_vpc_network.main.id
  v4_cidr_blocks = [var.subnet_cidr]
  route_table_id = yandex_vpc_route_table.private_egress.id
  labels         = local.labels
}

resource "yandex_vpc_security_group" "k8s_nodes" {
  name        = "${local.name_prefix}-k8s-sg"
  description = "Least-privilege security group for Managed Kubernetes nodes"
  network_id  = yandex_vpc_network.main.id
  labels      = local.labels

  ingress {
    description    = "Internal cluster pod/node communication"
    protocol       = "ANY"
    from_port      = 0
    to_port        = 65535
    v4_cidr_blocks = [var.subnet_cidr, "10.96.0.0/16", "10.112.0.0/16"]
  }

  ingress {
    description       = "Yandex Load Balancer health checks"
    protocol          = "TCP"
    from_port         = 0
    to_port           = 65535
    predefined_target = "loadbalancer_healthchecks"
  }

  ingress {
    description    = "Kubernetes API access from restricted admin CIDRs"
    protocol       = "TCP"
    port           = 6443
    v4_cidr_blocks = var.allowed_admin_cidrs
  }

  ingress {
    description    = "HTTPS ingress traffic"
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description    = "HTTP ingress traffic for ACME / TLS redirect"
    protocol       = "TCP"
    port           = 80
    v4_cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description    = "Allow outbound traffic for image pulls and updates"
    protocol       = "ANY"
    from_port      = 0
    to_port        = 65535
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "yandex_kms_symmetric_key" "k8s_secrets" {
  name              = "${local.name_prefix}-k8s-kms"
  description       = "Envelope encryption key for Kubernetes Secrets at rest"
  default_algorithm = "AES_256"
  rotation_period   = "2160h"
  labels            = local.labels
}

resource "yandex_iam_service_account" "k8s_cluster" {
  name        = "${local.name_prefix}-k8s-cluster-sa"
  description = "Service account for Managed Kubernetes control plane"
}

resource "yandex_iam_service_account" "k8s_nodes" {
  name        = "${local.name_prefix}-k8s-nodes-sa"
  description = "Least-privilege service account for worker nodes (registry pull only)"
}

resource "yandex_resourcemanager_folder_iam_member" "cluster_agent" {
  folder_id = var.folder_id
  role      = "k8s.clusters.agent"
  member    = "serviceAccount:${yandex_iam_service_account.k8s_cluster.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "cluster_vpc_admin" {
  folder_id = var.folder_id
  role      = "vpc.publicAdmin"
  member    = "serviceAccount:${yandex_iam_service_account.k8s_cluster.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "cluster_kms" {
  folder_id = var.folder_id
  role      = "kms.keys.encrypterDecrypter"
  member    = "serviceAccount:${yandex_iam_service_account.k8s_cluster.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "nodes_registry_puller" {
  folder_id = var.folder_id
  role      = "container-registry.images.puller"
  member    = "serviceAccount:${yandex_iam_service_account.k8s_nodes.id}"
}

resource "yandex_container_registry" "images" {
  name      = "${local.name_prefix}-registry"
  folder_id = var.folder_id
  labels    = local.labels
}

resource "yandex_kubernetes_cluster" "main" {
  name                    = "${local.name_prefix}-k8s"
  description             = "Hardened Managed Kubernetes cluster for ShortLink"
  network_id              = yandex_vpc_network.main.id
  service_account_id      = yandex_iam_service_account.k8s_cluster.id
  node_service_account_id = yandex_iam_service_account.k8s_nodes.id
  release_channel         = "STABLE"
  network_policy_provider = "CALICO"
  labels                  = local.labels

  cluster_ipv4_range = "10.96.0.0/16"
  service_ipv4_range = "10.112.0.0/16"

  master {
    version   = var.k8s_version
    public_ip = var.cluster_public_endpoint

    zonal {
      zone      = var.default_zone
      subnet_id = yandex_vpc_subnet.k8s.id
    }

    security_group_ids = [yandex_vpc_security_group.k8s_nodes.id]

    maintenance_policy {
      auto_upgrade = true

      maintenance_window {
        day        = "sunday"
        start_time = "02:00"
        duration   = "3h"
      }
    }
  }

  kms_provider {
    key_id = yandex_kms_symmetric_key.k8s_secrets.id
  }

  depends_on = [
    yandex_resourcemanager_folder_iam_member.cluster_agent,
    yandex_resourcemanager_folder_iam_member.cluster_vpc_admin,
    yandex_resourcemanager_folder_iam_member.cluster_kms,
    yandex_resourcemanager_folder_iam_member.nodes_registry_puller,
  ]
}

resource "yandex_kubernetes_node_group" "workers" {
  cluster_id = yandex_kubernetes_cluster.main.id
  name       = "${local.name_prefix}-workers"
  version    = var.k8s_version
  labels     = local.labels

  instance_template {
    platform_id = var.node_platform_id

    resources {
      cores  = var.node_cores
      memory = var.node_memory_gb
    }

    boot_disk {
      type = "network-ssd"
      size = 50
    }

    network_interface {
      subnet_ids         = [yandex_vpc_subnet.k8s.id]
      nat                = false
      security_group_ids = [yandex_vpc_security_group.k8s_nodes.id]
    }

    scheduling_policy {
      preemptible = var.node_preemptible
    }

    container_runtime {
      type = "containerd"
    }
  }

  scale_policy {
    auto_scale {
      min     = var.node_min_count
      max     = var.node_max_count
      initial = var.node_min_count
    }
  }

  allocation_policy {
    location {
      zone = var.default_zone
    }
  }

  maintenance_policy {
    auto_upgrade = true
    auto_repair  = true
  }
}
