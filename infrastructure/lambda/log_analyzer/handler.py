"""Privacy-preserving processor for Amazon S3 Server Access Logging objects.

The handler intentionally emits only aggregate, categorised information. Raw
S3 access records can contain requester identifiers, addresses and URLs, so
they are never written to reports or application logs.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote_plus

RAW_LOG_PREFIX = os.environ.get("RAW_LOG_PREFIX", "s3-access/")
OBJECT_REPORT_PREFIX = os.environ.get("OBJECT_REPORT_PREFIX", "analytics/objects/")
LOGS_BUCKET = os.environ.get("LOGS_BUCKET", "")
MAX_CONDITIONAL_WRITE_ATTEMPTS = 3

# Request-URI, Referer, and User-Agent can contain unescaped user quotes. The
# documented leading fields and the status-shaped tail are therefore parsed
# separately instead of treating the complete record as a shell command.
LEADING_FIELDS = re.compile(
    r"^(?P<owner>\S+)\s+(?P<bucket>\S+)\s+\[(?P<timestamp>[^\]]+)\]\s+"
    r"(?P<remote_ip>\S+)\s+(?P<requester>\S+)\s+(?P<request_id>\S+)\s+"
    r"(?P<operation>\S+)\s+(?P<key>\S+)\s+(?P<remainder>.*)$"
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _integer(value: str) -> int | None:
    if value in ("", "-"):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _error_code(error: Exception) -> str:
    response = getattr(error, "response", {})
    return str(response.get("Error", {}).get("Code", ""))


def _conditional_write(
    s3_client: Any,
    *,
    bucket: str,
    key: str,
    body: bytes,
    sleep_fn: Any = time.sleep,
) -> str:
    """Create an object once; retry only the transient S3 conditional conflict."""
    for attempt in range(MAX_CONDITIONAL_WRITE_ATTEMPTS):
        try:
            s3_client.put_object(
                Bucket=bucket,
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


def asset_category(key: str) -> str:
    """Return a bounded category without retaining the requested object path."""
    key = key.split("?", 1)[0].lower()
    filename = key.rsplit("/", 1)[-1]
    if filename in {"", "index.html"} or filename.endswith((".html", ".htm")):
        return "document"
    if filename.endswith((".js", ".mjs")):
        return "script"
    if filename.endswith(".css"):
        return "stylesheet"
    if filename.endswith((".webp", ".png", ".jpg", ".jpeg", ".gif", ".avif", ".svg", ".ico")):
        return "image-or-icon"
    if filename.endswith((".woff", ".woff2", ".ttf", ".otf")):
        return "font"
    if filename in {"manifest.webmanifest", "site.webmanifest", "robots.txt", "sitemap.xml"}:
        return "metadata"
    return "other"


def operation_category(operation: str) -> str:
    """Map documented operations to a fixed, non-sensitive vocabulary."""
    if operation in {"REST.GET.OBJECT", "WEBSITE.GET.OBJECT", "REST.COPY.OBJECT_GET"}:
        return "object_read_requests"
    if operation in {
        "REST.HEAD.OBJECT",
        "REST.GET.OBJECT_ACL",
        "REST.GET.OBJECT_ATTRIBUTES",
        "REST.GET.OBJECT_TAGGING",
        "REST.GET.OBJECT_TORRENT",
        "REST.GET.OBJECT_RETENTION",
        "REST.GET.OBJECT_LEGAL_HOLD",
    }:
        return "object_metadata_requests"
    if operation.startswith(("REST.PUT.OBJECT", "REST.POST.OBJECT", "REST.DELETE.OBJECT", "REST.COPY.OBJECT")):
        return "object_modification_operations"
    if operation in {"REST.RESTORE.OBJECT", "REST.ABORT.MULTIPART_UPLOAD", "BATCH.DELETE.OBJECT"}:
        return "object_modification_operations"
    return "other_s3_operations"


def error_category(error_code: str | None) -> str | None:
    """Avoid copying arbitrary S3 error values into analytics."""
    if not error_code:
        return None
    if error_code in {"NoSuchKey", "NoSuchBucket", "NoSuchVersion", "NoSuchUpload"}:
        return "not_found"
    if error_code in {"AccessDenied", "AllAccessDisabled", "AccountProblem"}:
        return "access_denied"
    if error_code in {"SignatureDoesNotMatch", "InvalidAccessKeyId", "ExpiredToken"}:
        return "authentication_error"
    if error_code in {"SlowDown", "RequestTimeout", "Throttling"}:
        return "throttled_or_timeout"
    if error_code in {"InternalError", "ServiceUnavailable"}:
        return "s3_server_error"
    if error_code in {"InvalidRequest", "InvalidArgument", "MalformedXML", "BadDigest"}:
        return "invalid_request"
    return "other_s3_error"


def parse_s3_access_log(line: str) -> dict[str, Any] | None:
    """Parse stable official fields while ignoring untrusted quoted portions."""
    leading = LEADING_FIELDS.match(line)
    if not leading:
        return None
    try:
        datetime.strptime(leading.group("timestamp"), "%d/%b/%Y:%H:%M:%S %z")
    except ValueError:
        return None

    # Scan every quote rather than using a greedy quoted-field regex. The
    # first quote followed by a valid status and five official fields is the
    # real Request-URI closing quote; earlier unescaped quotes do not qualify.
    remainder = leading.group("remainder")
    for position, character in enumerate(remainder):
        if character != '"':
            continue
        tail = remainder[position + 1 :].lstrip().split()
        if len(tail) < 6:
            continue
        status = _integer(tail[0])
        if status is None or not 100 <= status <= 599:
            continue
        return {
            "operation": leading.group("operation") if leading.group("operation") != "-" else "",
            "key": leading.group("key") if leading.group("key") != "-" else "",
            "status": status,
            "error_code": tail[1] if tail[1] != "-" else None,
            "bytes_sent": _integer(tail[2]),
            "total_time_ms": _integer(tail[4]),
        }
    return None


def empty_aggregate() -> dict[str, Any]:
    return {
        "recorded_s3_origin_requests": 0,
        "operation_categories": {
            "object_read_requests": 0,
            "object_metadata_requests": 0,
            "object_modification_operations": 0,
            "other_s3_operations": 0,
        },
        "http_status_distribution": {},
        "http_status_classes": {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0},
        "s3_error_categories": {},
        "bytes_sent": 0,
        "total_s3_processing_time_ms": 0,
        "processing_time_samples": 0,
        "top_sanitized_asset_categories": {},
        "parsed_records": 0,
        "unparsed_records": 0,
    }


def aggregate_lines(lines: list[str]) -> dict[str, Any]:
    aggregate = empty_aggregate()
    status_counts: Counter[str] = Counter()
    error_counts: Counter[str] = Counter()
    categories: Counter[str] = Counter()

    for line in lines:
        if not line.strip():
            continue
        record = parse_s3_access_log(line)
        if record is None:
            aggregate["unparsed_records"] += 1
            continue

        aggregate["parsed_records"] += 1
        aggregate["recorded_s3_origin_requests"] += 1
        category = operation_category(record["operation"])
        aggregate["operation_categories"][category] += 1

        status = record["status"]
        status_counts[str(status)] += 1
        status_class = f"{status // 100}xx" if 200 <= status <= 599 else "other"
        aggregate["http_status_classes"][status_class] += 1

        categorized_error = error_category(record["error_code"])
        if categorized_error:
            error_counts[categorized_error] += 1
        if record["bytes_sent"] is not None:
            aggregate["bytes_sent"] += max(record["bytes_sent"], 0)
        if record["total_time_ms"] is not None:
            aggregate["total_s3_processing_time_ms"] += max(record["total_time_ms"], 0)
            aggregate["processing_time_samples"] += 1

        if category == "object_read_requests":
            categories[asset_category(record["key"])] += 1

    aggregate["http_status_distribution"] = dict(sorted(status_counts.items()))
    aggregate["s3_error_categories"] = dict(sorted(error_counts.items()))
    aggregate["top_sanitized_asset_categories"] = dict(categories.most_common())
    samples = aggregate["processing_time_samples"]
    aggregate["average_s3_processing_time_ms"] = (
        round(aggregate["total_s3_processing_time_ms"] / samples, 2) if samples else 0
    )
    return aggregate


def report_key(bucket: str, key: str, version: str, etag: str) -> str:
    identity = "\n".join((bucket, key, version, etag)).encode("utf-8")
    return f"{OBJECT_REPORT_PREFIX}{hashlib.sha256(identity).hexdigest()}.json"


def process_event(
    event: dict[str, Any], s3_client: Any, now: datetime | None = None, sleep_fn: Any = time.sleep
) -> dict[str, int]:
    """Process every eligible event record and return only safe counters."""
    current_time = now or utc_now()
    result = {"processed": 0, "duplicate": 0, "ignored": 0}
    for entry in event.get("Records", []):
        s3 = entry.get("s3", {})
        bucket = s3.get("bucket", {}).get("name", "")
        object_data = s3.get("object", {})
        key = unquote_plus(object_data.get("key", ""))
        if bucket != LOGS_BUCKET or not key.startswith(RAW_LOG_PREFIX):
            result["ignored"] += 1
            continue

        version = str(object_data.get("versionId", ""))
        etag = str(object_data.get("eTag", ""))
        output_key = report_key(bucket, key, version, etag)
        body = s3_client.get_object(Bucket=bucket, Key=key)["Body"].read()
        text = body.decode("utf-8", errors="replace")
        aggregate = aggregate_lines(text.splitlines())
        report = {
            "schema_version": 1,
            "report_type": "s3_origin_log_object",
            "analytics_processing_time": current_time.isoformat(),
            "source_log_identity_sha256": hashlib.sha256(
                "\n".join((bucket, key, version, etag)).encode("utf-8")
            ).hexdigest(),
            "summary": aggregate,
        }
        state = _conditional_write(
            s3_client,
            bucket=bucket,
            key=output_key,
            body=json.dumps(report, separators=(",", ":"), sort_keys=True).encode("utf-8"),
            sleep_fn=sleep_fn,
        )
        result["processed" if state == "created" else "duplicate"] += 1
    return result


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, int]:
    import boto3

    result = process_event(event, boto3.client("s3"))
    # Deliberately safe operational telemetry: no object key or request data.
    print(json.dumps({"event": "s3_access_logs_processed", **result}, sort_keys=True))
    return result
