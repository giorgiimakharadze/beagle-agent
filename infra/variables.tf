variable "location" {
  type    = string
  default = "eastus2" # same region as the Foundry model, so model calls stay short
}

variable "resource_group" {
  type    = string
  default = "beagle-rg"
}

variable "registry" {
  type        = string
  default     = "beagleacr4092"
  description = "Globally unique, lowercase letters and digits only."
}

variable "app_name" {
  type    = string
  default = "beagle"
}

variable "image_tag" {
  type        = string
  description = "The image to run: the commit ID it was built from (git rev-parse --short HEAD)."
}

variable "github_repo" {
  type        = string
  default     = "giorgiimakharadze/beagle-agent"
  description = "owner/name of the repo whose deploy workflow may log in to Azure."
}

variable "llm_url" {
  type    = string
  default = "https://beagle-resource.services.ai.azure.com/openai/v1/"
}

variable "llm_model" {
  type    = string
  default = "gpt-5-mini"
}

# Secrets: pass them as TF_VAR_llm_api_key and TF_VAR_app_password environment variables, never in a file.
variable "llm_api_key" {
  type      = string
  sensitive = true
}

variable "app_password" {
  type      = string
  sensitive = true
  validation {
    condition     = length(var.app_password) >= 8
    error_message = "Use a password of at least 8 characters: it protects a paid model key."
  }
}
