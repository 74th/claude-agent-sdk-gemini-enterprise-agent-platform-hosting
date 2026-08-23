output "agent_runtime_service_account" {
  value       = var.enable_agent_platform ? google_service_account.agent_runtime[0].email : null
  description = "Runtime service account passed to the Agent Platform API adapter."
}

output "agent_platform_config" {
  value = {
    agent_name           = var.agent_name
    identity_type        = var.agent_identity_type
    gateway_enabled      = var.agent_gateway_enabled
    gateway_resource     = var.agent_gateway_resource
    gateway_policy       = var.agent_gateway_policy
    service_account_name = var.enable_agent_platform ? google_service_account.agent_runtime[0].name : null
  }
  description = "Non-secret inputs for the post-Terraform Agent Platform deploy step."
}
