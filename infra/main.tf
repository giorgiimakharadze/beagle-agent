terraform {
  required_version = ">= 1.5"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
}

resource "azurerm_resource_group" "rg" {
  name     = var.resource_group
  location = var.location
}

resource "azurerm_container_registry" "acr" {
  name                = var.registry
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  sku                 = "Basic"
  admin_enabled       = false # the app pulls with its own identity, so no registry password exists
}

# The app's identity exists before the app, so it can already pull the image on its first start.
resource "azurerm_user_assigned_identity" "app" {
  name                = "${var.app_name}-identity"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
}

resource "azurerm_role_assignment" "acr_pull" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPull" # pull only: it can't push or change the registry
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}

resource "azurerm_log_analytics_workspace" "logs" {
  name                = "${var.app_name}-logs"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  sku                 = "PerGB2018"
  retention_in_days   = 30 # keeps the audit log (written to stdout) for a month
}

resource "azurerm_container_app_environment" "env" {
  name                       = "${var.app_name}-env"
  resource_group_name        = azurerm_resource_group.rg.name
  location                   = azurerm_resource_group.rg.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.logs.id
}

resource "azurerm_container_app" "app" {
  name                         = var.app_name
  resource_group_name          = azurerm_resource_group.rg.name
  container_app_environment_id = azurerm_container_app_environment.env.id
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }

  registry {
    server   = azurerm_container_registry.acr.login_server
    identity = azurerm_user_assigned_identity.app.id
  }

  # Stored as Container App secrets; the environment variables below only reference them.
  secret {
    name  = "llm-api-key"
    value = var.llm_api_key
  }
  secret {
    name  = "app-password"
    value = var.app_password
  }

  ingress {
    external_enabled = true
    target_port      = 7860
    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  template {
    min_replicas = 0 # scales to zero when nobody uses it
    max_replicas = 1 # approvals and live steps are held in the process's memory

    container {
      name   = "beagle"
      image  = "${azurerm_container_registry.acr.login_server}/beagle:${var.image_tag}"
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "LLM_URL"
        value = var.llm_url
      }
      env {
        name  = "LLM_MODEL"
        value = var.llm_model
      }
      env {
        name  = "LLM_REASONING_EFFORT"
        value = "low"
      }
      env {
        name        = "LLM_API_KEY"
        secret_name = "llm-api-key"
      }
      env {
        name        = "APP_PASSWORD"
        secret_name = "app-password"
      }
    }
  }

  depends_on = [azurerm_role_assignment.acr_pull] # the pull right must exist before the first pull

  lifecycle {
    ignore_changes = [template[0].container[0].image] # the deploy workflow sets the image; apply must not undo it
  }
}

# Continuous deployment: GitHub Actions logs in as this identity with OIDC, so no Azure password is stored in GitHub.
resource "azurerm_user_assigned_identity" "deploy" {
  name                = "${var.app_name}-deploy"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
}

# Only jobs of this repo that run in the "production" environment (the one with your approval) get a token.
resource "azurerm_federated_identity_credential" "github" {
  name                      = "github-production"
  user_assigned_identity_id = azurerm_user_assigned_identity.deploy.id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = "https://token.actions.githubusercontent.com"
  subject                   = "repo:${var.github_repo}:environment:production"
}

resource "azurerm_role_assignment" "deploy_push" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPush" # push images; Contributor alone can't
  principal_id         = azurerm_user_assigned_identity.deploy.principal_id
}

# The resource group, not the subscription: an app update also touches its environment and identity, which live here.
resource "azurerm_role_assignment" "deploy_update" {
  scope                = azurerm_resource_group.rg.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.deploy.principal_id
}
