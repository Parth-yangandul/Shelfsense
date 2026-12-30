terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

provider "aws" {
  region = "ap-south-1"
  default_tags {
    tags = { Project = "shelfsense" }
  }
}

variable "repo" {
  type    = string
  default = "Parth-yangandul/Shelfsense"
}

data "aws_caller_identity" "me" {}

locals {
  account = data.aws_caller_identity.me.account_id
  region  = "ap-south-1"
  table   = "arn:aws:dynamodb:${local.region}:${local.account}:table/shelfsense-*"
  logs    = "arn:aws:logs:${local.region}:${local.account}:log-group:/aws/lambda/shelfsense-*"
  roles   = "arn:aws:iam::${local.account}:role/shelfsense-*"
}

resource "aws_s3_bucket" "b" {
  for_each = toset(["tfstate", "releases"])
  bucket   = "shelfsense-${each.key}-${local.account}"
}

resource "aws_s3_bucket_public_access_block" "b" {
  for_each                = aws_s3_bucket.b
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "b" {
  for_each = aws_s3_bucket.b
  bucket   = each.value.id
  versioning_configuration {
    status = "Enabled"
  }
}

# Ceiling for every role the deploy role creates
resource "aws_iam_policy" "boundary" {
  name = "shelfsense-boundary"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:Scan", "dynamodb:UpdateItem", "dynamodb:DeleteItem"], Resource = local.table },
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${local.logs}:*" },
      { Effect = "Allow", Action = "ssm:GetParameter", Resource = "arn:aws:ssm:${local.region}:${local.account}:parameter/shelfsense/*" },
      { Effect = "Allow", Action = "ses:SendEmail", Resource = "arn:aws:ses:${local.region}:${local.account}:identity/*" },
    ]
  })
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "deploy" {
  name = "gha-deploy-shelfsense"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.repo}:ref:refs/heads/main"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  role = aws_iam_role.deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "lambda:*", Resource = "arn:aws:lambda:${local.region}:${local.account}:function:shelfsense-*" },
      { Effect = "Allow", Action = "dynamodb:*", Resource = local.table },
      { Effect = "Allow", Action = "logs:*", Resource = [local.logs, "${local.logs}:*"] },
      { Effect = "Allow", Action = "logs:DescribeLogGroups", Resource = "*" },
      { Effect = "Allow", Action = "events:*", Resource = "arn:aws:events:${local.region}:${local.account}:rule/shelfsense-*" },
      { Effect = "Allow", Action = "apigateway:*", Resource = ["arn:aws:apigateway:${local.region}::/apis*", "arn:aws:apigateway:${local.region}::/tags/*"] },
      # Cognito pools cannot be scoped by name; this account holds only the POC
      { Effect = "Allow", Action = "cognito-idp:*", Resource = "arn:aws:cognito-idp:${local.region}:${local.account}:userpool/*" },
      { Effect = "Allow", Action = ["ses:VerifyEmailIdentity", "ses:GetIdentityVerificationAttributes", "ses:DeleteIdentity"], Resource = "*" },
      { Effect = "Allow", Action = ["iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole", "iam:UpdateAssumeRolePolicy", "iam:TagRole", "iam:UntagRole", "iam:DeleteRole", "iam:DeleteRolePolicy"], Resource = local.roles },
      {
        Effect    = "Allow", Action = ["iam:CreateRole", "iam:PutRolePolicy"], Resource = local.roles
        Condition = { StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.boundary.arn } }
      },
      {
        Effect    = "Allow", Action = "iam:PassRole", Resource = local.roles
        Condition = { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }
      },
      { Effect = "Allow", Action = "s3:ListBucket", Resource = [for b in aws_s3_bucket.b : b.arn] },
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], Resource = "${aws_s3_bucket.b["tfstate"].arn}/shelfsense/*" },
      { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.b["releases"].arn}/*" },
    ]
  })
}

output "deploy_role_arn" { value = aws_iam_role.deploy.arn }
output "state_bucket" { value = aws_s3_bucket.b["tfstate"].id }
output "releases_bucket" { value = aws_s3_bucket.b["releases"].id }
