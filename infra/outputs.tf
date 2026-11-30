output "url" {
  value = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "registry_login_server" {
  value = azurerm_container_registry.acr.login_server
}

data "azurerm_client_config" "current" {}

# Paste these into GitHub (Settings > Environments > production): the first three as secrets, the rest as variables.
output "github_settings" {
  value = {
    AZURE_CLIENT_ID       = azurerm_user_assigned_identity.deploy.client_id
    AZURE_TENANT_ID       = data.azurerm_client_config.current.tenant_id
    AZURE_SUBSCRIPTION_ID = data.azurerm_client_config.current.subscription_id
    ACR_NAME              = azurerm_container_registry.acr.name
    RESOURCE_GROUP        = azurerm_resource_group.rg.name
    CONTAINER_APP         = azurerm_container_app.app.name
    APP_URL               = "https://${azurerm_container_app.app.ingress[0].fqdn}"
  }
}
