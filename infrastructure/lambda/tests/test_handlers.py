from __future__ import annotations

import importlib.util
import io
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analyzer = load_module("log_analyzer_handler", ROOT / "log_analyzer" / "handler.py")
daily = load_module("daily_report_handler", ROOT / "daily_report" / "handler.py")

BUCKET = "analytics-test-bucket"
RAW_KEY = "s3-access/a+log"
VALID_LINE = (
    "79a59df900b949e55d96a1e698f0ee7f example-bucket "
    "[27/Nov/2026:12:00:00 +0000] 192.0.2.44 requester request-id "
    "REST.GET.OBJECT assets/app.js \"GET /assets/app.js?secret=value HTTP/1.1\" "
    "200 - 123 456 12 10 \"-\" \"ExampleAgent/1.0\" -"
)


class ClientError(Exception):
    def __init__(self, code: str):
        self.response = {"Error": {"Code": code}}
        super().__init__(code)


class FakeS3:
    def __init__(self, objects=None, pages=None, put_failures=None, pages_by_prefix=None, list_errors=None):
        self.objects = objects or {}
        self.pages = pages or []
        self.put_failures = put_failures or {}
        self.pages_by_prefix = pages_by_prefix or {}
        self.list_errors = list_errors or {}
        self.puts = []

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body, **kwargs):
        failures = self.put_failures.get(Key, [])
        if failures:
            raise ClientError(failures.pop(0))
        if kwargs.get("IfNoneMatch") == "*" and Key in self.objects:
            raise ClientError("PreconditionFailed")
        self.objects[Key] = Body
        self.puts.append((Bucket, Key, Body, kwargs))

    def list_objects_v2(self, **kwargs):
        prefix = kwargs.get("Prefix")
        if prefix in self.list_errors:
            raise ClientError(self.list_errors[prefix])
        if prefix in self.pages_by_prefix:
            pages = self.pages_by_prefix[prefix]
            index = 1 if kwargs.get("ContinuationToken") else 0
            return pages[index]
        if prefix.startswith("analytics/daily/notifications/"):
            return {
                "Contents": [{"Key": key} for key in sorted(self.objects) if key.startswith(prefix)],
                "IsTruncated": False,
            }
        index = 1 if kwargs.get("ContinuationToken") else 0
        return self.pages[index]


class FakeSNS:
    def __init__(self, failures=0):
        self.messages = []
        self.failures = failures

    def publish(self, **kwargs):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("SNS unavailable")
        self.messages.append(kwargs)
        return {"MessageId": "test"}


class LogAnalyzerTests(unittest.TestCase):
    def setUp(self):
        analyzer.LOGS_BUCKET = BUCKET
        analyzer.RAW_LOG_PREFIX = "s3-access/"
        analyzer.OBJECT_REPORT_PREFIX = "analytics/objects/"

    def test_valid_log_parsing_and_http_aggregation(self):
        aggregate = analyzer.aggregate_lines([VALID_LINE])
        self.assertEqual(aggregate["parsed_records"], 1)
        self.assertEqual(aggregate["http_status_distribution"], {"200": 1})
        self.assertEqual(aggregate["operation_categories"]["object_read_requests"], 1)
        self.assertEqual(aggregate["top_sanitized_asset_categories"], {"script": 1})
        self.assertEqual(aggregate["bytes_sent"], 123)
        self.assertEqual(aggregate["average_s3_processing_time_ms"], 12.0)

    def test_missing_and_malformed_records_are_handled_without_sensitive_output(self):
        missing = VALID_LINE.replace("assets/app.js", "-", 1).replace("200 - 123 456 12", "404 NoSuchKey - - -")
        aggregate = analyzer.aggregate_lines([missing, "not a valid access log"])
        self.assertEqual(aggregate["parsed_records"], 1)
        self.assertEqual(aggregate["unparsed_records"], 1)
        self.assertEqual(aggregate["http_status_classes"]["4xx"], 1)
        self.assertEqual(aggregate["s3_error_categories"], {"not_found": 1})
        self.assertNotIn("assets/app.js", json.dumps(aggregate))
        self.assertNotIn("192.0.2.44", json.dumps(aggregate))
        self.assertNotIn("secret=value", json.dumps(aggregate))

    def test_get_head_put_and_other_operations_are_accurately_classified(self):
        redirect = VALID_LINE.replace("REST.GET.OBJECT", "REST.HEAD.OBJECT").replace("200", "301", 1)
        failure = VALID_LINE.replace("REST.GET.OBJECT", "REST.PUT.OBJECT").replace("200 -", "503 SlowDown", 1)
        other = VALID_LINE.replace("REST.GET.OBJECT", "REST.GET.BUCKET").replace("200", "204", 1)
        aggregate = analyzer.aggregate_lines([VALID_LINE, redirect, failure, other])
        self.assertEqual(aggregate["http_status_classes"], {"2xx": 2, "3xx": 1, "4xx": 0, "5xx": 1, "other": 0})
        self.assertEqual(
            aggregate["operation_categories"],
            {
                "object_read_requests": 1,
                "object_metadata_requests": 1,
                "object_modification_operations": 1,
                "other_s3_operations": 1,
            },
        )

    def test_unescaped_quotes_and_invalid_status_are_handled(self):
        quoted = VALID_LINE.replace("?secret=value HTTP", '?note="untrusted" HTTP')
        invalid_status = VALID_LINE.replace("200 -", "700 -", 1)
        aggregate = analyzer.aggregate_lines([quoted, invalid_status])
        self.assertEqual(aggregate["parsed_records"], 1)
        self.assertEqual(aggregate["unparsed_records"], 1)
        self.assertNotIn("untrusted", json.dumps(aggregate))

    def test_all_event_records_url_decode_and_duplicate_delivery_are_idempotent(self):
        raw_key = "s3-access/a log"
        s3 = FakeS3({raw_key: VALID_LINE.encode("utf-8")})
        event = {
            "Records": [
                {"s3": {"bucket": {"name": BUCKET}, "object": {"key": RAW_KEY, "eTag": "abc"}}},
                {"s3": {"bucket": {"name": BUCKET}, "object": {"key": "analytics/objects/x", "eTag": "no"}}},
            ]
        }
        now = datetime(2026, 11, 28, tzinfo=timezone.utc)
        first = analyzer.process_event(event, s3, now)
        second = analyzer.process_event(event, s3, now)
        self.assertEqual(first, {"processed": 1, "duplicate": 0, "ignored": 1})
        self.assertEqual(second, {"processed": 0, "duplicate": 1, "ignored": 1})
        report_key = next(key for key in s3.objects if key.startswith("analytics/objects/"))
        report = json.loads(s3.objects[report_key])
        serialised = json.dumps(report)
        self.assertNotIn("a log", serialised)
        self.assertNotIn("192.0.2.44", serialised)
        self.assertNotIn("secret=value", serialised)

    def test_prefix_and_bucket_filtering_do_not_read_unrelated_objects(self):
        s3 = FakeS3()
        event = {"Records": [{"s3": {"bucket": {"name": "other"}, "object": {"key": "s3-access/a"}}}]}
        self.assertEqual(analyzer.process_event(event, s3), {"processed": 0, "duplicate": 0, "ignored": 1})

    def test_conditional_write_retries_409_and_treats_412_as_duplicate(self):
        raw_key = "s3-access/a log"
        event = {"Records": [{"s3": {"bucket": {"name": BUCKET}, "object": {"key": RAW_KEY, "eTag": "abc"}}}]}
        output_key = analyzer.report_key(BUCKET, raw_key, "", "abc")
        retried = FakeS3({raw_key: VALID_LINE.encode("utf-8")}, put_failures={output_key: ["409"]})
        self.assertEqual(analyzer.process_event(event, retried, sleep_fn=lambda _delay: None)["processed"], 1)
        duplicate = FakeS3({raw_key: VALID_LINE.encode("utf-8"), output_key: b"{}"})
        self.assertEqual(analyzer.process_event(event, duplicate, sleep_fn=lambda _delay: None)["duplicate"], 1)


class DailyReportTests(unittest.TestCase):
    def setUp(self):
        daily.LOGS_BUCKET = BUCKET
        daily.OBJECT_REPORT_PREFIX = "analytics/objects/"
        daily.DAILY_REPORT_PREFIX = "analytics/daily/"
        daily.ANALYTICS_TOPIC_ARN = "arn:aws:sns:us-east-1:417886991538:portfolio-analytics-reports"

    def test_previous_berlin_day_respects_dst_transitions(self):
        spring = datetime(2026, 3, 30, 6, tzinfo=timezone.utc)
        start, end, report_date = daily.previous_berlin_day_window(spring)
        self.assertEqual(report_date, "2026-03-29")
        self.assertEqual((end - start).total_seconds(), 23 * 3600)
        autumn = datetime(2026, 10, 26, 6, tzinfo=timezone.utc)
        start, end, report_date = daily.previous_berlin_day_window(autumn)
        self.assertEqual(report_date, "2026-10-25")
        self.assertEqual((end - start).total_seconds(), 25 * 3600)

    def test_daily_aggregation_pagination_empty_report_and_sns_format(self):
        now = datetime(2026, 11, 28, 7, tzinfo=timezone.utc)
        start, _end, _date = daily.previous_berlin_day_window(now)
        object_report = {
            "summary": {
                "recorded_s3_origin_requests": 3,
                "operation_categories": {
                    "object_read_requests": 2,
                    "object_modification_operations": 1,
                },
                "http_status_classes": {"2xx": 2, "4xx": 1},
                "http_status_distribution": {"200": 2, "404": 1},
                "bytes_sent": 50,
                "total_s3_processing_time_ms": 10,
                "processing_time_samples": 2,
                "top_sanitized_asset_categories": {"script": 2},
                "parsed_records": 3,
                "unparsed_records": 1,
            }
        }
        key = "analytics/objects/one.json"
        pages = [
            {"Contents": [{"Key": key, "LastModified": start}], "IsTruncated": True, "NextContinuationToken": "next"},
            {"Contents": [], "IsTruncated": False},
        ]
        s3 = FakeS3({key: json.dumps(object_report).encode()}, pages)
        sns = FakeSNS()
        result = daily.create_daily_report(s3, sns, now)
        self.assertEqual(result["status"], "created_and_notified")
        self.assertEqual(len(sns.messages), 1)
        message = sns.messages[0]
        self.assertEqual(message["Subject"], daily.EMAIL_SUBJECT)
        self.assertIn(daily.DISCLAIMER, message["Message"])
        self.assertIn("Recorded S3 origin requests: 3", message["Message"])
        self.assertIn("Object read requests: 2", message["Message"])
        stored = json.loads(s3.objects["analytics/daily/2026-11-27.json"])
        self.assertEqual(stored["s3_origin_error_rate_percent"], 33.33)
        duplicate = daily.create_daily_report(s3, sns, now)
        self.assertEqual(duplicate["status"], "already_notified")
        self.assertEqual(len(sns.messages), 1)

    def test_empty_daily_report_is_valid(self):
        now = datetime(2026, 11, 28, 7, tzinfo=timezone.utc)
        s3 = FakeS3(pages=[{"Contents": [], "IsTruncated": False}])
        sns = FakeSNS()
        result = daily.create_daily_report(s3, sns, now)
        self.assertEqual(result["status"], "created_and_notified")
        report = json.loads(s3.objects["analytics/daily/2026-11-27.json"])
        self.assertEqual(report["processed_log_files"], 0)
        self.assertEqual(report["recorded_s3_origin_requests"], 0)
        self.assertEqual(report["s3_origin_error_rate_percent"], 0)

    def test_sns_failure_reuses_daily_json_and_succeeds_on_retry(self):
        scheduled = datetime(2026, 11, 28, 7, tzinfo=timezone.utc)
        s3 = FakeS3(pages=[{"Contents": [], "IsTruncated": False}])
        failing_sns = FakeSNS(failures=1)
        with self.assertRaises(RuntimeError):
            daily.create_daily_report(s3, failing_sns, scheduled, sleep_fn=lambda _delay: None)
        self.assertIn("analytics/daily/2026-11-27.json", s3.objects)
        self.assertNotIn("analytics/daily/notifications/2026-11-27.sent.json", s3.objects)

        recovered_sns = FakeSNS()
        retry = daily.create_daily_report(s3, recovered_sns, scheduled, sleep_fn=lambda _delay: None)
        self.assertEqual(retry["status"], "notified_existing_report")
        self.assertEqual(len(recovered_sns.messages), 1)
        duplicate = daily.create_daily_report(s3, recovered_sns, scheduled, sleep_fn=lambda _delay: None)
        self.assertEqual(duplicate["status"], "already_notified")
        self.assertEqual(len(recovered_sns.messages), 1)

    def test_daily_conditional_write_retries_409(self):
        now = datetime(2026, 11, 28, 7, tzinfo=timezone.utc)
        daily_key = "analytics/daily/2026-11-27.json"
        s3 = FakeS3(
            pages=[{"Contents": [], "IsTruncated": False}],
            put_failures={daily_key: ["ConditionalRequestConflict"]},
        )
        result = daily.create_daily_report(s3, FakeSNS(), now, sleep_fn=lambda _delay: None)
        self.assertEqual(result["status"], "created_and_notified")
        self.assertIn(daily_key, s3.objects)

    def test_original_schedule_time_keeps_report_date_across_calendar_boundary(self):
        event_time = daily.scheduled_invocation_time({"time": "2026-11-28T07:00:00Z"})
        retry_wall_clock = datetime(2026, 11, 29, 0, 5, tzinfo=timezone.utc)
        self.assertNotEqual(daily.previous_berlin_day_window(event_time)[2], daily.previous_berlin_day_window(retry_wall_clock)[2])
        s3 = FakeS3(pages=[{"Contents": [], "IsTruncated": False}])
        result = daily.create_daily_report(s3, FakeSNS(), now=event_time, sleep_fn=lambda _delay: None)
        self.assertEqual(result["report_date"], "2026-11-27")

    def test_notification_marker_missing_and_existing_are_checked_by_exact_key(self):
        marker = "analytics/daily/notifications/2026-11-27.sent.json"
        missing = FakeS3(pages_by_prefix={marker: [{"Contents": [], "IsTruncated": False}]})
        self.assertFalse(daily._notification_marker_exists(missing, marker))

        existing = FakeS3(
            pages_by_prefix={
                marker: [
                    {
                        "Contents": [{"Key": f"{marker}.old"}],
                        "IsTruncated": True,
                        "NextContinuationToken": "next",
                    },
                    {"Contents": [{"Key": marker}], "IsTruncated": False},
                ]
            }
        )
        self.assertTrue(daily._notification_marker_exists(existing, marker))

    def test_notification_marker_prefix_collision_is_not_a_success_marker(self):
        marker = "analytics/daily/notifications/2026-11-27.sent.json"
        collision = FakeS3(
            pages_by_prefix={
                marker: [{"Contents": [{"Key": f"{marker}.backup"}], "IsTruncated": False}]
            }
        )
        self.assertFalse(daily._notification_marker_exists(collision, marker))

    def test_notification_marker_access_denied_is_not_interpreted_as_missing(self):
        marker = "analytics/daily/notifications/2026-11-27.sent.json"
        denied = FakeS3(list_errors={marker: "AccessDenied"})
        with self.assertRaises(ClientError):
            daily._notification_marker_exists(denied, marker)


if __name__ == "__main__":
    unittest.main()
