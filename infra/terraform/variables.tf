variable "cloud_id" {
  type        = string
  description = "Yandex Cloud ID"
}

variable "folder_id" {
  type        = string
  description = "Yandex Cloud Folder ID"
}

variable "default_zone" {
  type        = string
  description = "Default availability zone"
  default     = "ru-central1-a"
}

variable "environment" {
  type        = string
  description = "Environment name (dev, staging, prod)"
  default     = "prod"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "project_name" {
  type        = string
  description = "Resource name prefix"
  default     = "shortlink"
}

variable "k8s_version" {
  type        = string
  description = "Managed Kubernetes control-plane version"
  default     = "1.30"
}

variable "subnet_cidr" {
  type        = string
  description = "CIDR block for the private Kubernetes node subnet"
  default     = "10.20.0.0/24"
}

variable "cluster_public_endpoint" {
  type        = bool
  description = "Expose Kubernetes API publicly (set false in production behind VPN/bastion)"
  default     = false
}

variable "node_platform_id" {
  type        = string
  description = "Yandex Compute platform ID for worker nodes"
  default     = "standard-v3"
}

variable "node_cores" {
  type        = number
  description = "vCPU cores per worker node"
  default     = 2
}

variable "node_memory_gb" {
  type        = number
  description = "RAM in GB per worker node"
  default     = 4
}

variable "node_min_count" {
  type        = number
  description = "Minimum worker nodes in autoscaled node group"
  default     = 2
}

variable "node_max_count" {
  type        = number
  description = "Maximum worker nodes in autoscaled node group"
  default     = 5
}

variable "node_preemptible" {
  type        = bool
  description = "Use preemptible VMs for cost savings (disable for critical prod workloads)"
  default     = false
}

variable "allowed_admin_cidrs" {
  type        = list(string)
  description = "CIDR blocks permitted to access the Kubernetes API endpoint (no 0.0.0.0/0)"
  default     = ["10.0.0.0/8"]
}
