output "url" {
  value = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "registry_login_server" {
  value = azurerm_container_registry.acr.login_server
}
