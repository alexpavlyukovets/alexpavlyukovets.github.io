# ==========================================
# S3 Access Logging
# ==========================================

# Dedicated logging bucket
resource "aws_s3_bucket" "portfolio_logs" {
  bucket        = "aws-waf-logs-alexpav-417886991538"
  force_destroy = false

  tags = {
    Name        = "portfolio-production-logs"
    Project     = "Portfolio"
    Environment = "Production"
    ManagedBy   = "Terraform"
    Purpose     = "AccessLogging"
  }

  lifecycle {
    prevent_destroy = true
  }
}

# Block all public access
resource "aws_s3_bucket_public_access_block" "portfolio_logs" {
  bucket = aws_s3_bucket.portfolio_logs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Disable ACLs
resource "aws_s3_bucket_ownership_controls" "portfolio_logs" {
  bucket = aws_s3_bucket.portfolio_logs.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Server-side encryption
resource "aws_s3_bucket_server_side_encryption_configuration" "portfolio_logs" {
  bucket = aws_s3_bucket.portfolio_logs.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Restrict log delivery to the portfolio source bucket
resource "aws_s3_bucket_policy" "portfolio_logs" {
  bucket = aws_s3_bucket.portfolio_logs.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Sid    = "AllowS3ServerAccessLogDelivery"
        Effect = "Allow"

        Principal = {
          Service = "logging.s3.amazonaws.com"
        }

        Action   = "s3:PutObject"
        Resource = "${aws_s3_bucket.portfolio_logs.arn}/s3-access/*"

        Condition = {
          ArnLike = {
            "aws:SourceArn" = aws_s3_bucket.portfolio.arn
          }

          StringEquals = {
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }
        }
      }
    ]
  })

  depends_on = [
    aws_s3_bucket_public_access_block.portfolio_logs,
    aws_s3_bucket_ownership_controls.portfolio_logs
  ]
}

# Automatically expire access logs after 30 days
resource "aws_s3_bucket_lifecycle_configuration" "portfolio_logs" {
  bucket = aws_s3_bucket.portfolio_logs.id

  rule {
    id     = "expire-access-logs"
    status = "Enabled"

    filter {
      prefix = "s3-access/"
    }

    expiration {
      days = 30
    }
  }

  # Keep derived analytics for the same bounded period as raw access logs.
  # A bucket may have only one lifecycle configuration resource, so rules are
  # maintained together here.
  rule {
    id     = "expire-analytics-reports"
    status = "Enabled"

    filter {
      prefix = "analytics/"
    }

    expiration {
      days = 30
    }
  }
}

# Enable logging on the production website bucket
resource "aws_s3_bucket_logging" "portfolio" {
  bucket        = aws_s3_bucket.portfolio.id
  target_bucket = aws_s3_bucket.portfolio_logs.id
  target_prefix = "s3-access/"

  depends_on = [
    aws_s3_bucket_policy.portfolio_logs,
    aws_s3_bucket_server_side_encryption_configuration.portfolio_logs,
    aws_s3_bucket_lifecycle_configuration.portfolio_logs
  ]
}

output "portfolio_logs_bucket_name" {
  description = "S3 bucket for portfolio access logs"
  value       = aws_s3_bucket.portfolio_logs.id
}
