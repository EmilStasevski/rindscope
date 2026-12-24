# Snowflake objects for rindscope.
#
# Not applied. `terraform plan` needs credentials; see docs/snowflake.md for the cost footprint.
#
# The one setting that matters for cost is AUTO_SUSPEND on the warehouse. At 60 s an idle
# warehouse costs nothing; without it, a forgotten XS warehouse is about 24 credits a day.

terraform {
  required_version = ">= 1.9"
  required_providers {
    snowflake = {
      source  = "snowflakedb/snowflake"
      version = "~> 2.9"
    }
  }
}

provider "snowflake" {
  # Credentials come from SNOWFLAKE_* environment variables, never from this file.
  # SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD or SNOWFLAKE_PRIVATE_KEY_PATH.
  role = var.role
}

variable "role" {
  type        = string
  default     = "SYSADMIN"
  description = "Role Terraform operates as."
}

variable "database_name" {
  type        = string
  default     = "RINDSCOPE"
  description = "Database holding the rindscope schema."
}

variable "warehouse_name" {
  type        = string
  default     = "RINDSCOPE_WH"
  description = "Warehouse used for loading, scoring and dashboard queries."
}

variable "auto_suspend_seconds" {
  type        = number
  default     = 60
  description = "Seconds of idleness before the warehouse suspends. The cost control."

  validation {
    # A warehouse that never suspends is the one way this project can cost real money.
    condition     = var.auto_suspend_seconds > 0 && var.auto_suspend_seconds <= 300
    error_message = "auto_suspend_seconds must be between 1 and 300; never disable auto-suspend."
  }
}

resource "snowflake_database" "rindscope" {
  name                        = var.database_name
  comment                     = "Cheese microbiome analytics and model registry."
  data_retention_time_in_days = 1 # Trial default is 1; more retention costs more storage.
}

resource "snowflake_schema" "rindscope" {
  database = snowflake_database.rindscope.name
  name     = "RINDSCOPE"
  comment  = "Samples, k-mer profiles, model runs and predictions."
}

resource "snowflake_warehouse" "rindscope" {
  name                         = var.warehouse_name
  warehouse_size               = "XSMALL"
  auto_suspend                 = var.auto_suspend_seconds
  auto_resume                  = true
  initially_suspended          = true
  min_cluster_count            = 1
  max_cluster_count            = 1
  statement_timeout_in_seconds = 3600
  comment                      = "XS, auto-suspend ${var.auto_suspend_seconds}s. Do not resize."
}

# A stage for the Parquet profiles the Rust sketcher writes.
# snowflake_stage is deprecated in provider 2.x; snowflake_stage_internal is its replacement.
resource "snowflake_stage_internal" "profiles" {
  name     = "RINDSCOPE_STAGE"
  database = snowflake_database.rindscope.name
  schema   = snowflake_schema.rindscope.name
  comment  = "Landing stage for k-mer profiles."

  # No file_format block: the provider's only option there names a separate file-format object,
  # and the COPY INTO in py/scripts/snowflake_load.py already states FILE_FORMAT = (TYPE = PARQUET)
  # inline. One place defines the format, and it is next to the code that reads the file.
}

# A dedicated role for the service, separate from whatever a human uses.
resource "snowflake_account_role" "service" {
  name    = "RINDSCOPE_SERVICE"
  comment = "Read-write on the rindscope schema, nothing else."
}

resource "snowflake_grant_privileges_to_account_role" "service_warehouse" {
  account_role_name = snowflake_account_role.service.name
  privileges        = ["USAGE"]

  on_account_object {
    object_type = "WAREHOUSE"
    object_name = snowflake_warehouse.rindscope.name
  }
}

resource "snowflake_grant_privileges_to_account_role" "service_database" {
  account_role_name = snowflake_account_role.service.name
  privileges        = ["USAGE"]

  on_account_object {
    object_type = "DATABASE"
    object_name = snowflake_database.rindscope.name
  }
}

resource "snowflake_grant_privileges_to_account_role" "service_schema" {
  account_role_name = snowflake_account_role.service.name
  privileges        = ["USAGE", "CREATE TABLE", "CREATE VIEW", "CREATE STAGE"]

  on_schema {
    schema_name = "\"${snowflake_database.rindscope.name}\".\"${snowflake_schema.rindscope.name}\""
  }
}

output "warehouse" {
  value       = snowflake_warehouse.rindscope.name
  description = "Set SNOWFLAKE_WAREHOUSE to this."
}

output "database" {
  value       = snowflake_database.rindscope.name
  description = "Set SNOWFLAKE_DATABASE to this."
}

output "cost_note" {
  value = "XS warehouse, auto-suspend ${var.auto_suspend_seconds}s. Idle cost is zero; see docs/snowflake.md."
}
