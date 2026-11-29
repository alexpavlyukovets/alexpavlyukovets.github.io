resource "aws_sns_topic" "portfolio_alerts" {
  name = "portfolio-production-alerts"

  tags = {
    Project     = "Portfolio"
    Environment = "Production"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_metric_alarm" "cloudfront_5xx" {
  alarm_name          = "portfolio-cloudfront-5xx-errors"
  alarm_description   = "CloudFront server error rate exceeds 5 percent"
  namespace           = "AWS/CloudFront"
  metric_name         = "5xxErrorRate"
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 2
  datapoints_to_alarm = 2

  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    DistributionId = aws_cloudfront_distribution.portfolio.id
    Region         = "Global"
  }

  alarm_actions = [aws_sns_topic.portfolio_alerts.arn]
  ok_actions    = [aws_sns_topic.portfolio_alerts.arn]

  tags = {
    Project   = "Portfolio"
    ManagedBy = "Terraform"
  }
}

resource "aws_cloudwatch_metric_alarm" "cloudfront_4xx" {
  alarm_name          = "portfolio-cloudfront-4xx-errors"
  alarm_description   = "CloudFront 4xx error rate is at least 30 percent with 10 or more requests in 15 minutes"
  evaluation_periods  = 1
  datapoints_to_alarm = 1

  threshold           = 30
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "requests"
    return_data = false

    metric {
      namespace   = "AWS/CloudFront"
      metric_name = "Requests"
      stat        = "Sum"
      period      = 900

      dimensions = {
        DistributionId = aws_cloudfront_distribution.portfolio.id
        Region         = "Global"
      }
    }
  }

  metric_query {
    id          = "error_rate"
    return_data = false

    metric {
      namespace   = "AWS/CloudFront"
      metric_name = "4xxErrorRate"
      stat        = "Average"
      period      = 900

      dimensions = {
        DistributionId = aws_cloudfront_distribution.portfolio.id
        Region         = "Global"
      }
    }
  }

  metric_query {
    id          = "filtered_error_rate"
    expression  = "IF(requests >= 10, error_rate, 0)"
    label       = "4xx error rate with at least 10 requests"
    return_data = true
  }

  alarm_actions = [aws_sns_topic.portfolio_alerts.arn]

  tags = {
    Project   = "Portfolio"
    ManagedBy = "Terraform"
  }
}

output "monitoring_sns_topic_arn" {
  value = aws_sns_topic.portfolio_alerts.arn
}
