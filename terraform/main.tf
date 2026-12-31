terraform {
  backend "s3" {
    key          = "shelfsense/dev.tfstate"
    region       = "ap-south-1"
    use_lockfile = true
  }
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 6.0" }
    archive = { source = "hashicorp/archive", version = "~> 2.0" }
  }
}

provider "aws" {
  region = "ap-south-1"
  default_tags {
    tags = { Project = "shelfsense", Environment = "dev" }
  }
}

variable "sender_email" {
  type      = string
  sensitive = true
}

variable "git_sha" {
  type    = string
  default = "local"
}

variable "web_origin" {
  type    = string
  default = "https://shelfsense-web-blue.vercel.app"
}

variable "model" {
  type    = string
  default = "openai/gpt-oss-20b"
}

data "aws_caller_identity" "me" {}
data "aws_region" "here" {}

resource "aws_dynamodb_table" "items" {
  name           = "shelfsense-items"
  billing_mode   = "PROVISIONED"
  read_capacity  = 5
  write_capacity = 5
  hash_key       = "user_id"
  range_key      = "item_id"
  attribute {
    name = "user_id"
    type = "S"
  }
  attribute {
    name = "item_id"
    type = "S"
  }
}

resource "aws_cognito_user_pool" "users" {
  name                     = "shelfsense-users"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  password_policy {
    minimum_length    = 10
    require_lowercase = true
    require_numbers   = true
  }
}

resource "aws_cognito_user_pool_client" "app" {
  name                          = "shelfsense-ui"
  user_pool_id                  = aws_cognito_user_pool.users.id
  explicit_auth_flows           = ["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
}

resource "aws_ses_email_identity" "sender" {
  email = var.sender_email
}

data "archive_file" "api" {
  type        = "zip"
  source_dir  = "${path.module}/../build/package"
  output_path = "${path.module}/build/api.zip"
  excludes    = ["__pycache__"]
}

locals {
  functions = {
    items = {
      env     = {}
      actions = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:UpdateItem", "dynamodb:DeleteItem"]
      extra   = []
    }
    expiry = {
      env     = { SENDER_EMAIL = var.sender_email }
      actions = ["dynamodb:Scan"]
      extra = [{
        Effect   = "Allow"
        Action   = ["ses:SendEmail"]
        Resource = "arn:aws:ses:${data.aws_region.here.region}:${data.aws_caller_identity.me.account_id}:identity/*"
      }]
    }
    recipes = {
      env     = { GROQ_KEY_PARAM = "/shelfsense/groq_api_key", MODEL = var.model }
      actions = ["dynamodb:GetItem", "dynamodb:Query"]
      extra = [{
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${data.aws_region.here.region}:${data.aws_caller_identity.me.account_id}:parameter/shelfsense/groq_api_key"
      }]
    }
  }
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/shelfsense-${each.key}"
  retention_in_days = 7
}

resource "aws_iam_role" "fn" {
  for_each             = local.functions
  name                 = "shelfsense-${each.key}"
  permissions_boundary = "arn:aws:iam::${data.aws_caller_identity.me.account_id}:policy/shelfsense-boundary"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.functions
  role     = aws_iam_role.fn[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Action = each.value.actions, Resource = aws_dynamodb_table.items.arn },
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.fn[each.key].arn}:*" },
    ], each.value.extra)
  })
}

resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "shelfsense-${each.key}"
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.12"
  handler          = "${each.key}.handler"
  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256
  timeout          = { items = 10, expiry = 60, recipes = 29 }[each.key]
  logging_config {
    log_format            = "JSON"
    application_log_level = "INFO"
    system_log_level      = "WARN"
  }
  environment {
    variables = merge({ TABLE_NAME = aws_dynamodb_table.items.name, VERSION = var.git_sha }, each.value.env)
  }
  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy.fn]
}

resource "aws_apigatewayv2_api" "api" {
  name          = "shelfsense"
  protocol_type = "HTTP"
  cors_configuration {
    allow_origins = compact(["http://localhost:8000", var.web_origin])
    allow_methods = ["GET", "POST", "PATCH", "DELETE"]
    allow_headers = ["authorization", "content-type"]
  }
}

resource "aws_apigatewayv2_authorizer" "jwt" {
  api_id           = aws_apigatewayv2_api.api.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    issuer   = "https://cognito-idp.${data.aws_region.here.region}.amazonaws.com/${aws_cognito_user_pool.users.id}"
    audience = [aws_cognito_user_pool_client.app.id]
  }
}

resource "aws_apigatewayv2_integration" "items" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["items"].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "items" {
  for_each = toset([
    "GET /items", "POST /items", "PATCH /items/{id}", "DELETE /items/{id}",
    "GET /report", "GET /shopping", "POST /shopping", "DELETE /shopping/{id}",
    "GET /household", "POST /household/invite", "POST /household/join", "POST /household/leave",
    "POST /client-errors", "POST /reports",
  ])
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = each.value
  target             = "integrations/${aws_apigatewayv2_integration.items.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.jwt.id
}

resource "aws_apigatewayv2_route" "health" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "GET /health"
  target    = "integrations/${aws_apigatewayv2_integration.items.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true
  route_settings {
    route_key              = "POST /recipes"
    throttling_burst_limit = 2
    throttling_rate_limit  = 1
  }
  depends_on = [aws_apigatewayv2_route.recipes]
  default_route_settings {
    throttling_burst_limit = 10
    throttling_rate_limit  = 5
  }
}

resource "aws_lambda_permission" "api" {
  statement_id  = "api"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["items"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

resource "aws_cloudwatch_event_rule" "daily" {
  name                = "shelfsense-daily-expiry"
  schedule_expression = "cron(0 3 * * ? *)" # 08:30 IST
}

resource "aws_cloudwatch_event_target" "daily" {
  rule = aws_cloudwatch_event_rule.daily.name
  arn  = aws_lambda_function.fn["expiry"].arn
}

resource "aws_lambda_permission" "daily" {
  statement_id  = "daily"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["expiry"].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.daily.arn
}

resource "aws_apigatewayv2_integration" "recipes" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["recipes"].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "recipes" {
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = "POST /recipes"
  target             = "integrations/${aws_apigatewayv2_integration.recipes.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.jwt.id
}

resource "aws_lambda_permission" "recipes" {
  statement_id  = "api"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["recipes"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}
