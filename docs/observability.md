# Serverless S3 Origin Analytics

## Status and scope

The portfolio origin bucket already uses Amazon S3 Server Access Logging. The raw logs are written to the private `aws-waf-logs-alexpav-417886991538` bucket under `s3-access/` and expire after 30 days.

The privacy-preserving analytics pipeline is deployed and verified in production. Terraform manages 43 resources and the latest production plan reported no changes. Both Lambda functions are Active on Python 3.13 with 128 MB memory and a 30-second timeout. The 16 local Python unit tests passed before deployment.

This system measures requests that reach the S3 origin. It is not an analytics platform for total website traffic or unique visitors: CloudFront cache hits do not reach S3 and therefore do not appear here.

## Event flow

```mermaid
flowchart LR
    S3[S3 origin: alexpav.click] -->|Server access logs| Logs[Private logs bucket\ns3-access/]
    Logs -->|ObjectCreated prefix filter| Analyzer[portfolio-log-analyzer]
    Analyzer -->|aggregated JSON only| Objects[analytics/objects/]
    Scheduler[EventBridge Scheduler\n08:00 Europe/Berlin] --> Daily[portfolio-daily-report]
    Objects --> Daily
    Daily --> DailyReports[analytics/daily/]
    Daily --> Topic[SNS: portfolio-analytics-reports]
    Topic --> Subscriber[Owner-managed confirmed subscription]
```

The source event filter is `s3-access/`. The analyzer writes only to `analytics/objects/`, so its own report objects cannot trigger it. The daily function is invoked by EventBridge Scheduler with `cron(0 8 * * ? *)` and the `Europe/Berlin` time zone.

## Production validation

| Check | Verified result |
| --- | --- |
| Terraform | 43 managed resources; production plan reported no changes. |
| Existing-log backfill | 51 source files processed into 51 individual JSON reports. |
| Automatic processing | S3 ObjectCreated notification processing verified. |
| Initial data quality | 103 parsed records and zero malformed records. |
| Daily reporting | Manual daily Lambda invocation saved a daily JSON report and SNS notification marker. |
| Email | Owner confirmed the SNS subscription and verified receipt of an analytics email. |
| Website health | `HTTP/2 200` verified. |
| Delivery plan | Existing CloudFront Free Flat-Rate Plan preserved. |

The first scheduled daily invocation has not yet been independently verified. The manual invocation verifies the report, marker, SNS, and subscription flow but does not replace scheduled-run verification.

## Log analyzer

`portfolio-log-analyzer` is a Python 3.13 Lambda function with 128 MB memory and a 30-second timeout. It reads every S3 event record, URL-decodes the object key, and reads the delivered log object in full.

The parser follows the documented [S3 Server Access Log field ordering](https://docs.aws.amazon.com/AmazonS3/latest/userguide/LogFormat.html). It separates the fixed leading fields from the request-URI tail because AWS documents that request URIs, referers, and user agents may contain unescaped user-provided quotes. It accepts missing fields and unknown trailing fields that AWS may add; malformed records and invalid HTTP statuses are counted rather than causing a whole delivered log object to be discarded. It aggregates:

- parsed and unparsed record counts;
- S3 origin request totals, HTTP statuses, bounded S3 error categories, bytes sent, and S3 processing latency;
- fixed operation categories: object read requests, object metadata requests, object modification operations, and other S3 operations;
- bounded asset categories such as `document`, `script`, `stylesheet`, `image-or-icon`, and `font`.

Raw addresses, requester identifiers, request IDs, cookies, headers, query strings, credentials, object paths, and raw log lines are neither included in a report nor written to the Lambda logs. A raw source identity is represented by a SHA-256 digest only.

Each source object maps to a deterministic `analytics/objects/<sha256>.json` key. The function uses an S3 conditional write (`If-None-Match: *`): HTTP 412 means the completed report already exists; HTTP 409 is retried with bounded exponential backoff and is not discarded as a duplicate. Duplicate S3 deliveries leave an existing completed report intact.

## Daily report and notification

`portfolio-daily-report` is also Python 3.13, 128 MB, and 30 seconds. It paginates through `analytics/objects/` and selects reports whose S3 creation time falls within the previous Berlin calendar day. The Scheduler target passes its original `<aws.scheduler.scheduled-time>` as `scheduled_time`; a retry crossing midnight therefore continues to target the original scheduled day. The report calls this the **analytics processing period**, not the original request date. Consequently, a delayed raw log appears in the later daily report in which its object analytics report was created.

The account's regional Lambda concurrency quota is 10. AWS rejected an attempted reserved-concurrency allocation for the daily function, so reserved concurrency was removed and both functions use the shared unreserved concurrency pool.

The daily report is written to `analytics/daily/YYYY-MM-DD.json`, including when no log records were received. It contains processed log files, origin requests, object-read, metadata, modification, and other S3 operation categories, status groups and distribution, error rate, bytes, average processing time, top bounded asset categories, malformed/skipped records, and data-completeness limitations.

The daily JSON report and notification are separate states. The function conditionally creates `analytics/daily/YYYY-MM-DD.json`; if it already exists, a retry reads and reuses that exact JSON. It checks `analytics/daily/notifications/YYYY-MM-DD.sent.json` with a paginated `ListObjectsV2` request using that exact key as the prefix, and requires exact key equality. This uses only the narrowly authorised notification-marker list prefix; an S3 `AccessDenied` error is propagated and is never interpreted as a missing marker. A marker is written only after SNS accepts the publish request. Therefore an SNS failure leaves no marker and a retry publishes the existing daily report; an existing marker skips publication.

HTTP 412 on either conditional object write is treated as an existing object. HTTP 409 is retried with bounded exponential backoff. This design minimizes duplicate notifications, but it is not exactly-once: concurrent invocations, or SNS acceptance followed by notification-marker persistence failure, can result in a duplicate email.

The successful notification uses this subject:

```text
Portfolio Daily Report | S3 Origin Analytics
```

The email includes the mandatory disclaimer:

> This report counts requests to the Amazon S3 origin bucket, not total website requests or unique visitors.
>
> Requests served directly from CloudFront cache are not included. S3 server access logs are delivered on a best-effort basis and may be delayed, incomplete or duplicated.

No subscription is defined in Terraform. The owner created and confirmed the production subscription separately; its address is intentionally not documented in this repository, Terraform variables, or Terraform state.

## Permission boundaries

The Lambda functions have separate execution roles.

| Principal | Permitted scope | Deliberately excluded |
| --- | --- | --- |
| Analyzer | Read `s3-access/*`; write `analytics/objects/*`; write only its CloudWatch log stream | S3 listing, deletion, Terraform state, SNS, infrastructure administration |
| Daily report | List/read object reports; list only `analytics/daily/notifications/*`; read and write only daily reports and notification markers; publish only to the analytics topic; write only its log stream | Raw-log access, unrestricted bucket listing, deletion, Terraform state, other SNS topics |
| Scheduler role | Invoke only `portfolio-daily-report`; trust only Scheduler from this account's default schedule group | All other AWS actions |
| S3 service | Invoke only the analyzer from the logs bucket in account `417886991538` | Invocation from other buckets or accounts |

The S3 notification is a single `aws_s3_bucket_notification` resource for the logs bucket and has one `s3:ObjectCreated:*` Lambda destination filtered to `s3-access/`. If another destination is ever required, it must be added to that same Terraform resource; separate notification resources would compete to manage the bucket notification document.

CloudWatch log groups are explicitly retained for 14 days. Both Lambda functions have bounded asynchronous retries (two retries, one-hour maximum event age); the scheduler has the same bounded retry policy. The analyzer's retry configuration and IAM policy are explicit Terraform dependencies of the S3 notification, and the scheduler depends on its invocation policy and daily retry configuration. The existing logs-bucket lifecycle configuration is extended with one `analytics/` rule expiring derived reports after 30 days; no second lifecycle configuration is created.

## Completed backfill and safe future backfill

S3 event notifications do not retroactively replay objects that existed before notification configuration. The production backfill completed successfully: 51 existing access-log files produced 51 individual analytics reports. Do not repeat that backfill without an approved operational reason.

For a future approved backfill, a permitted operator can process each existing object one at a time by invoking the analyzer asynchronously with a synthetic, S3-compatible event. Do this from a local, ignored working directory; do not save raw object keys, event payloads, or downloaded log files in the repository.

1. List only object metadata and choose an existing object locally. Do not copy its contents:

   ```bash
   aws --profile portfolio --region us-east-1 s3api list-objects-v2 \
     --bucket aws-waf-logs-alexpav-417886991538 \
     --prefix s3-access/ \
     --query 'Contents[].{Key:Key,ETag:ETag,LastModified:LastModified,Size:Size}'
   ```

2. URL-encode the selected key exactly as S3 event notifications do, retain the object's ETag (without surrounding quotes), and create a temporary local payload containing that key and ETag. The payload should contain no log content. Use the account's real bucket name and a normal `ObjectCreated:Put` event name. This placeholder-only shape is sufficient for the handler:

   ```json
   {
     "Records": [
       {
         "eventName": "ObjectCreated:Put",
         "s3": {
           "bucket": { "name": "aws-waf-logs-alexpav-417886991538" },
           "object": {
             "key": "<URL-encoded s3-access key>",
             "eTag": "<object ETag without quotes>"
           }
         }
       }
     ]
   }
   ```

3. Invoke the deployed function asynchronously, then remove the temporary payload:

   ```bash
   aws --profile portfolio --region us-east-1 lambda invoke \
     --function-name portfolio-log-analyzer \
     --invocation-type Event \
     --cli-binary-format raw-in-base64-out \
     --payload fileb://local-backfill-event.json \
     /tmp/portfolio-backfill-response.json
   ```

4. Verify only the count of `analytics/objects/` reports and CloudWatch aggregate counters. Do not retrieve or commit raw source logs. Repeat for the other pre-existing objects.

The event must preserve the raw object's ETag so the analyzer derives the same deterministic identity it would use for a normal S3 notification. Replaying the same event is safe: the conditional report write recognizes the existing report and does not overwrite it.

## Troubleshooting

- **No object report appears:** Check the logs bucket notification configuration, the prefix filter, the analyzer CloudWatch log group, and that the S3 invocation permission still names the exact bucket and account. Do not broaden permissions to troubleshoot.
- **Analyzer retry or timeout:** Inspect only aggregate-safe Lambda logs. Confirm the delivered access-log object is within expected size; the function has a 30-second limit and two asynchronous retries with a one-hour maximum event age.
- **No daily email:** Check EventBridge Scheduler execution history, the daily Lambda log group, and the confirmed subscription on `portfolio-analytics-reports`. A retry with a daily JSON but no notification marker intentionally retries SNS; an existing marker intentionally skips publication. The first scheduled invocation remains a pending verification point.
- **Unexpected low counts:** This is expected when CloudFront serves cached objects. Also account for best-effort, delayed, incomplete, and potentially duplicate S3 access logs.
- **Lifecycle concern:** Derived reports and raw logs expire after 30 days. Export only approved aggregates elsewhere before that limit if a longer retention period is needed; do not relax the policy without a reviewed retention and privacy decision.

## Cost and limitations

The design uses Lambda invocation/duration, S3 reads/writes/list requests and storage, EventBridge Scheduler invocations, CloudWatch Logs ingestion/storage, and SNS publish/delivery. Usage is expected to be small for a static portfolio but pricing, free-tier status, and email delivery charges must be reviewed in the AWS account; this document makes no cost guarantee.

S3 Server Access Logging is best effort. It is not a real-time feed, can be delayed, incomplete, or duplicated, and does not represent CloudFront cache hits, browser users, unique visitors, sessions, or application-level behavior. The reports are origin-level operational indicators only.
