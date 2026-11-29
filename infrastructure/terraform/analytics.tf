# Serverless S3 origin analytics. This configuration processes only S3 access
# logs written to the dedicated private logs bucket; it does not enable or
# alter CloudFront, WAF, or application logging.

locals {
  analytics_tags = {
    Project     = "Portfolio"
    Environment = "Production"
    ManagedBy   = "Terraform"
    Purpose     = "S3OriginAnalytics"
  }
}

data "aws_partition" "current" {}

data "archive_file" "portfolio_log_analyzer" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/log_analyzer"
  output_path = "${path.module}/.build/portfolio-log-analyzer.zip"

  excludes = ["__pycache__", "*.pyc"]
}

data "archive_file" "portfolio_daily_report" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/daily_report"
  output_path = "${path.module}/.build/portfolio-daily-report.zip"

  excludes = ["__pycache__", "*.pyc"]
}

resource "aws_cloudwatch_log_group" "portfolio_log_analyzer" {
  name              = "/aws/lambda/portfolio-log-analyzer"
  retention_in_days = 14

  tags = local.analytics_tags
}

resource "aws_cloudwatch_log_group" "portfolio_daily_report" {
  name              = "/aws/lambda/portfolio-daily-report"
  retention_in_days = 14

  tags = local.analytics_tags
}

resource "aws_iam_role" "portfolio_log_analyzer" {
  name = "portfolio-log-analyzer"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  tags = local.analytics_tags
}

resource "aws_iam_role_policy" "portfolio_log_analyzer" {
  name = "portfolio-log-analyzer-policy"
  role = aws_iam_role.portfolio_log_analyzer.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteFunctionLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.portfolio_log_analyzer.arn}:*"
      },
      {
        Sid      = "ReadRawAccessLogs"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.portfolio_logs.arn}/s3-access/*"
      },
      {
        Sid      = "WriteObjectAnalytics"
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${aws_s3_bucket.portfolio_logs.arn}/analytics/objects/*"
      }
    ]
  })
}

resource "aws_iam_role" "portfolio_daily_report" {
  name = "portfolio-daily-report"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  tags = local.analytics_tags
}

resource "aws_sns_topic" "portfolio_analytics_reports" {
  name = "portfolio-analytics-reports"
  tags = local.analytics_tags
}

resource "aws_iam_role_policy" "portfolio_daily_report" {
  name = "portfolio-daily-report-policy"
  role = aws_iam_role.portfolio_daily_report.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteFunctionLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.portfolio_daily_report.arn}:*"
      },
      {
        Sid      = "ListObjectAnalytics"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.portfolio_logs.arn
        Condition = {
          StringLike = {
            "s3:prefix" = [
              "analytics/objects/*",
              "analytics/daily/notifications/*",
            ]
          }
        }
      },
      {
        Sid      = "ReadObjectAnalytics"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.portfolio_logs.arn}/analytics/objects/*"
      },
      {
        Sid      = "WriteDailyAnalytics"
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${aws_s3_bucket.portfolio_logs.arn}/analytics/daily/*"
      },
      {
        Sid      = "ReadDailyReportsAndNotificationMarkers"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.portfolio_logs.arn}/analytics/daily/*"
      },
      {
        Sid      = "PublishAnalyticsSummary"
        Effect   = "Allow"
        Action   = ["sns:Publish"]
        Resource = aws_sns_topic.portfolio_analytics_reports.arn
      }
    ]
  })
}

resource "aws_lambda_function" "portfolio_log_analyzer" {
  function_name    = "portfolio-log-analyzer"
  description      = "Aggregates private S3 server access logs without retaining request details."
  role             = aws_iam_role.portfolio_log_analyzer.arn
  runtime          = "python3.13"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.portfolio_log_analyzer.output_path
  source_code_hash = data.archive_file.portfolio_log_analyzer.output_base64sha256
  memory_size      = 128
  timeout          = 30

  environment {
    variables = {
      LOGS_BUCKET          = aws_s3_bucket.portfolio_logs.id
      RAW_LOG_PREFIX       = "s3-access/"
      OBJECT_REPORT_PREFIX = "analytics/objects/"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.portfolio_log_analyzer,
    aws_iam_role_policy.portfolio_log_analyzer,
  ]
  tags = local.analytics_tags
}

resource "aws_lambda_function_event_invoke_config" "portfolio_log_analyzer" {
  function_name                = aws_lambda_function.portfolio_log_analyzer.function_name
  maximum_event_age_in_seconds = 3600
  maximum_retry_attempts       = 2

  depends_on = [aws_iam_role_policy.portfolio_log_analyzer]
}

resource "aws_lambda_function" "portfolio_daily_report" {
  function_name                  = "portfolio-daily-report"
  description                    = "Creates and emails a daily, privacy-preserving S3 origin analytics summary."
  role                           = aws_iam_role.portfolio_daily_report.arn
  runtime                        = "python3.13"
  handler                        = "handler.lambda_handler"
  filename                       = data.archive_file.portfolio_daily_report.output_path
  source_code_hash               = data.archive_file.portfolio_daily_report.output_base64sha256
  memory_size                    = 128
  timeout                        = 30
  reserved_concurrent_executions = -1

  environment {
    variables = {
      LOGS_BUCKET          = aws_s3_bucket.portfolio_logs.id
      OBJECT_REPORT_PREFIX = "analytics/objects/"
      DAILY_REPORT_PREFIX  = "analytics/daily/"
      ANALYTICS_TOPIC_ARN  = aws_sns_topic.portfolio_analytics_reports.arn
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.portfolio_daily_report,
    aws_iam_role_policy.portfolio_daily_report,
  ]
  tags = local.analytics_tags
}

resource "aws_lambda_function_event_invoke_config" "portfolio_daily_report" {
  function_name                = aws_lambda_function.portfolio_daily_report.function_name
  maximum_event_age_in_seconds = 3600
  maximum_retry_attempts       = 2

  depends_on = [aws_iam_role_policy.portfolio_daily_report]
}

resource "aws_lambda_permission" "portfolio_log_analyzer_from_s3" {
  statement_id   = "AllowLogsBucketObjectCreated"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.portfolio_log_analyzer.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.portfolio_logs.arn
  source_account = data.aws_caller_identity.current.account_id

  depends_on = [aws_iam_role_policy.portfolio_log_analyzer]
}

# This is the only bucket-notification resource for the logs bucket. Keep any
# future destinations in this resource so Terraform does not replace them.
resource "aws_s3_bucket_notification" "portfolio_logs" {
  bucket = aws_s3_bucket.portfolio_logs.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.portfolio_log_analyzer.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "s3-access/"
  }

  depends_on = [
    aws_iam_role_policy.portfolio_log_analyzer,
    aws_lambda_function_event_invoke_config.portfolio_log_analyzer,
    aws_lambda_permission.portfolio_log_analyzer_from_s3,
  ]
}

resource "aws_iam_role" "portfolio_daily_scheduler" {
  name = "portfolio-daily-report-scheduler"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = {
          "aws:SourceAccount" = data.aws_caller_identity.current.account_id
        }
        ArnEquals = {
          "aws:SourceArn" = "arn:${data.aws_partition.current.partition}:scheduler:us-east-1:${data.aws_caller_identity.current.account_id}:schedule-group/default"
        }
      }
    }]
  })

  tags = local.analytics_tags
}

resource "aws_iam_role_policy" "portfolio_daily_scheduler" {
  name = "portfolio-daily-report-scheduler-policy"
  role = aws_iam_role.portfolio_daily_scheduler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "InvokeDailyReportOnly"
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = aws_lambda_function.portfolio_daily_report.arn
    }]
  })
}

resource "aws_scheduler_schedule" "portfolio_daily_report" {
  name                         = "portfolio-daily-s3-origin-analytics"
  description                  = "Daily private S3 origin analytics report."
  schedule_expression          = "cron(0 8 * * ? *)"
  schedule_expression_timezone = "Europe/Berlin"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.portfolio_daily_report.arn
    role_arn = aws_iam_role.portfolio_daily_scheduler.arn
    input = jsonencode({
      scheduled_time = "<aws.scheduler.scheduled-time>"
    })

    retry_policy {
      maximum_event_age_in_seconds = 3600
      maximum_retry_attempts       = 2
    }
  }

  depends_on = [
    aws_iam_role_policy.portfolio_daily_scheduler,
    aws_lambda_function_event_invoke_config.portfolio_daily_report,
  ]
}

output "portfolio_analytics_sns_topic_arn" {
  description = "Subscribe an owner-managed, confirmed email address outside Terraform."
  value       = aws_sns_topic.portfolio_analytics_reports.arn
}
