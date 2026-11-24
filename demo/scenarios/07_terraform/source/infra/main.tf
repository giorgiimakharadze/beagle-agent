terraform {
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

resource "azurerm_resource_group" "checkout" {
  name     = "rg-checkout-prod"
  location = "westeurope"
}

resource "azurerm_storage_account" "logs" {
  name                     = "Checkout-Logs"
  resource_group_name      = azurerm_resource_group.checkout.name
  location                 = azurerm_resource_group.checkout.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
}
