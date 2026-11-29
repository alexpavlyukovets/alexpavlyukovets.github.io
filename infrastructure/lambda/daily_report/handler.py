"""Daily aggregation for privacy-preserving S3 origin analytics reports."""

from __future__ import annotations

import json
import os
import time as time_module
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
LOGS_BUCKET = os.environ.get("LOGS_BUCKET", "")
OBJECT_REPORT_PREFIX = os.environ.get("OBJECT_REPORT_PREFIX", "analytics/objects/")
DAILY_REPORT_PREFIX = os.environ.get("DAILY_REPORT_PREFIX", "analytics/daily/")
ANALYTICS_TOPIC_ARN = os.environ.get("ANALYTICS_TOPIC_ARN", "")
EMAIL_SUBJECT = "Portfolio Daily Report | S3 Origin Analytics"
MAX_CONDITIONAL_WRITE_ATTEMPTS = 3
DISCLAIMER = (
    "This report counts requests to the Amazon S3 origin bucket, not total website requests or unique visitors.\n\n"
    "Requests served directly from CloudFront cache are not included. S3 server access logs are delivered on a "
    "best-effort basis and may be delayed, incomplete or duplicated."
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def scheduled_invocation_time(event: dict[str, Any], fallback: datetime | None = None) -> datetime:
    """Use the Scheduler event time so retries retain the same report date."""
    value = event.get("time") or event.get("scheduled_time")
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            pass
    return fallback or utc_now()


def _error_code(error: Exception) -> str:
    response = getattr(error, "response", {})
    return str(response.get("Error", {}).get("Code", ""))


def _conditional_write(
    s3_client: Any,
    *,
    key: str,
    body: bytes,
    sleep_fn: Any = time_module.sleep,
) -> str:
    """Create once, return existing for HTTP 412, retry HTTP 409 with backoff."""
    for attempt in range(MAX_CONDITIONAL_WRITE_ATTEMPTS):
        try:
            s3_client.put_object(
                Bucket=LOGS_BUCKET,
                Key=key,
                Body=body,
                ContentType="application/json",
                IfNoneMatch="*",
            )
            return "created"
        except Exception as error:
            code = _error_code(error)
            if code in {"PreconditionFailed", "412"}:
                return "exists"
            if code in {"ConditionalRequestConflict", "409"} and attempt + 1 < MAX_CONDITIONAL_WRITE_ATTEMPTS:
                sleep_fn(0.05 * (2**attempt))
                continue
            raise
    raise RuntimeError("unreachable conditional write state")


def previous_berlin_day_window(now: datetime) -> tuple[datetime, datetime, str]:
    """Return the previous Berlin calendar day as UTC bounds, including DST."""
    local_now = now.astimezone(BERLIN)
    report_date = local_now.date() - timedelta(days=1)
    start = datetime.combine(report_date, time.min, tzinfo=BERLIN)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc), report_date.isoformat()


def empty_summary(report_date: str, start: datetime, end: datetime) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "s3_origin_daily_analytics",
        "reporting_period": {
            "label": "Analytics processing period (not original request date)",
            "timezone": "Europe/Berlin",
            "date": report_date,
            "start_utc": start.isoformat(),
            "end_utc": end.isoformat(),
        },
        "processed_log_files": 0,
        "recorded_s3_origin_requests": 0,
        "operation_categories": {
            "object_read_requests": 0,
            "object_metadata_requests": 0,
            "object_modification_operations": 0,
            "other_s3_operations": 0,
        },
        "http_status_classes": {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0},
        "http_status_distribution": {},
        "bytes_sent": 0,
        "total_s3_processing_time_ms": 0,
        "processing_time_samples": 0,
        "average_s3_processing_time_ms": 0,
        "top_sanitized_asset_categories": {},
        "parsed_records": 0,
        "unparsed_or_skipped_records": 0,
        "data_completeness_limitations": [
            "Counts S3 origin requests, not total website requests or unique visitors.",
            "CloudFront cache hits are not present in S3 server access logs.",
            "S3 server access log delivery is best-effort and records may be delayed, incomplete, or duplicated.",
        ],
    }


def list_reports_for_window(s3_client: Any, start: datetime, end: datetime) -> list[str]:
    keys: list[str] = []
    token: str | None = None
    while True:
        request: dict[str, Any] = {"Bucket": LOGS_BUCKET, "Prefix": OBJECT_REPORT_PREFIX}
        if token:
            request["ContinuationToken"] = token
        page = s3_client.list_objects_v2(**request)
        for item in page.get("Contents", []):
            modified = item["LastModified"].astimezone(timezone.utc)
            if start <= modified < end:
                keys.append(item["Key"])
        if not page.get("IsTruncated"):
            return keys
        token = page.get("NextContinuationToken")
        if not token:
            return keys


def _merge_counter(summary: dict[str, Any], name: str, values: dict[str, int]) -> None:
    combined = Counter(summary.get(name, {}))
    combined.update(values)
    summary[name] = dict(sorted(combined.items()))


def aggregate_reports(reports: list[dict[str, Any]], report_date: str, start: datetime, end: datetime) -> dict[str, Any]:
    summary = empty_summary(report_date, start, end)
    categories: Counter[str] = Counter()
    for report in reports:
        source = report.get("summary", {})
        summary["processed_log_files"] += 1
        for key in (
            "recorded_s3_origin_requests",
            "bytes_sent",
            "total_s3_processing_time_ms",
            "processing_time_samples",
            "parsed_records",
        ):
            summary[key] += int(source.get(key, 0) or 0)
        for category, amount in source.get("operation_categories", {}).items():
            if category in summary["operation_categories"]:
                summary["operation_categories"][category] += int(amount or 0)
        summary["unparsed_or_skipped_records"] += int(source.get("unparsed_records", 0) or 0)
        for status_class, amount in source.get("http_status_classes", {}).items():
            if status_class in summary["http_status_classes"]:
                summary["http_status_classes"][status_class] += int(amount or 0)
        _merge_counter(summary, "http_status_distribution", source.get("http_status_distribution", {}))
        categories.update(source.get("top_sanitized_asset_categories", {}))

    samples = summary["processing_time_samples"]
    summary["average_s3_processing_time_ms"] = round(summary["total_s3_processing_time_ms"] / samples, 2) if samples else 0
    summary["top_sanitized_asset_categories"] = dict(categories.most_common())
    requests = summary["recorded_s3_origin_requests"]
    errors = summary["http_status_classes"]["4xx"] + summary["http_status_classes"]["5xx"]
    summary["s3_origin_error_rate_percent"] = round(errors * 100 / requests, 2) if requests else 0
    return summary


def email_body(summary: dict[str, Any]) -> str:
    classes = summary["http_status_classes"]
    return "\n".join(
        [
            "Portfolio S3 Origin Analytics",
            f"Reporting period: {summary['reporting_period']['date']} ({summary['reporting_period']['timezone']})",
            summary["reporting_period"]["label"],
            "",
            f"Processed log files: {summary['processed_log_files']}",
            f"Recorded S3 origin requests: {summary['recorded_s3_origin_requests']}",
            f"Object read requests: {summary['operation_categories']['object_read_requests']}",
            f"Object metadata requests: {summary['operation_categories']['object_metadata_requests']}",
            f"Object modification operations: {summary['operation_categories']['object_modification_operations']}",
            f"Other S3 operations: {summary['operation_categories']['other_s3_operations']}",
            f"HTTP 2xx responses: {classes['2xx']}",
            f"HTTP 3xx responses: {classes['3xx']}",
            f"HTTP 4xx responses: {classes['4xx']}",
            f"HTTP 5xx responses: {classes['5xx']}",
            f"S3 origin error rate: {summary['s3_origin_error_rate_percent']}%",
            f"Bytes sent by S3: {summary['bytes_sent']}",
            f"Average S3 processing time: {summary['average_s3_processing_time_ms']} ms",
            f"HTTP status distribution: {json.dumps(summary['http_status_distribution'], sort_keys=True)}",
            f"Top sanitized asset categories: {json.dumps(summary['top_sanitized_asset_categories'], sort_keys=True)}",
            f"Malformed or skipped log records: {summary['unparsed_or_skipped_records']}",
            "",
            "Data completeness limitations:",
            *[f"- {item}" for item in summary["data_completeness_limitations"]],
            "",
            DISCLAIMER,
        ]
    )


def _read_json_object(s3_client: Any, key: str) -> dict[str, Any]:
    return json.loads(s3_client.get_object(Bucket=LOGS_BUCKET, Key=key)["Body"].read().decode("utf-8"))


def _notification_marker_exists(s3_client: Any, key: str) -> bool:
    """Find only an exact marker using the IAM-authorised marker prefix.

    HeadObject can return 403 for an absent object when ListBucket is not
    permitted. Listing the narrowly authorised prefix avoids treating denied
    access as a missing marker; all service errors intentionally propagate.
    """
    token: str | None = None
    while True:
        request: dict[str, Any] = {"Bucket": LOGS_BUCKET, "Prefix": key}
        if token:
            request["ContinuationToken"] = token
        page = s3_client.list_objects_v2(**request)
        if any(item.get("Key") == key for item in page.get("Contents", [])):
            return True
        if not page.get("IsTruncated"):
            return False
        token = page.get("NextContinuationToken")
        if not token:
            return False


def create_daily_report(
    s3_client: Any,
    sns_client: Any,
    now: datetime | None = None,
    sleep_fn: Any = time_module.sleep,
) -> dict[str, Any]:
    current_time = now or utc_now()
    start, end, report_date = previous_berlin_day_window(current_time)
    reports = [_read_json_object(s3_client, key) for key in list_reports_for_window(s3_client, start, end)]
    summary = aggregate_reports(reports, report_date, start, end)
    summary["generated_at"] = current_time.isoformat()
    report_key = f"{DAILY_REPORT_PREFIX}{report_date}.json"
    report_state = _conditional_write(
        s3_client,
        key=report_key,
        body=json.dumps(summary, separators=(",", ":"), sort_keys=True).encode("utf-8"),
        sleep_fn=sleep_fn,
    )
    if report_state == "exists":
        summary = _read_json_object(s3_client, report_key)

    marker_key = f"{DAILY_REPORT_PREFIX}notifications/{report_date}.sent.json"
    if _notification_marker_exists(s3_client, marker_key):
        return {"status": "already_notified", "report_date": report_date, "processed_log_files": len(reports)}

    # SNS success is recorded only after SNS accepts the publish request. A
    # marker failure after publish can still cause a duplicate on a retry.
    sns_client.publish(TopicArn=ANALYTICS_TOPIC_ARN, Subject=EMAIL_SUBJECT, Message=email_body(summary))
    marker = {
        "schema_version": 1,
        "report_date": report_date,
        "sns_publish_accepted_at": current_time.isoformat(),
    }
    marker_state = _conditional_write(
        s3_client,
        key=marker_key,
        body=json.dumps(marker, separators=(",", ":"), sort_keys=True).encode("utf-8"),
        sleep_fn=sleep_fn,
    )
    status = "created_and_notified" if report_state == "created" else "notified_existing_report"
    if marker_state == "exists":
        status = "notification_marker_already_exists"
    return {"status": status, "report_date": report_date, "processed_log_files": len(reports)}


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    import boto3

    result = create_daily_report(
        boto3.client("s3"), boto3.client("sns"), now=scheduled_invocation_time(event)
    )
    print(json.dumps({"event": "daily_s3_origin_report", **result}, sort_keys=True))
    return result
