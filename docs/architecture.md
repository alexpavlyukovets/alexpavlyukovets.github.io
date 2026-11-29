# Production AWS architecture

## Purpose

The portfolio is a client-side React single-page application. It is built into static assets and does not require a backend, database, server-side rendering, or a permanently running Node.js process.

## Visitor request flow

```mermaid
flowchart LR
    U[Visitor browser] --> DNS[Amazon Route 53<br/>A and AAAA aliases]
    DNS --> CF[CloudFront distribution<br/>HTTPS redirect · HTTP/2 · HTTP/3 · IPv6]
    WAF[AWS WAF managed rule groups] -. attaches to .-> CF
    ACM[ACM DNS-validated certificate<br/>alexpav.click + wildcard] -. TLS .-> CF
    CF -->|OAC, SigV4| S3[Private Amazon S3 bucket]
    S3 -->|Static assets| CF
```

CloudFront is configured with `redirect-to-https`, the `TLSv1.2_2021` minimum protocol policy, HTTP/2 and HTTP/3, IPv6, compression, and a managed security response headers policy. Route 53 resolves the public domain; ACM provides the DNS-validated certificate. OAC signs CloudFront requests to the private S3 origin with SigV4.

## Deployment flow

```mermaid
flowchart TD
    D[Developer push or pull request] --> GH[GitHub Actions CI<br/>npm ci · lint · typecheck · tests · build · audit]
    GH --> A[Build artifact<br/>frontend/dist, retained 7 days]
    A -->|main push only| OIDC[GitHub OIDC token]
    OIDC --> STS[AWS STS]
    STS --> IAM[Least-privilege deployment role]
    IAM --> S3[Sync static assets<br/>then upload index.html]
    IAM --> CF[CloudFront invalidation]
    CF --> Smoke[HTTPS production smoke test]
```

The deployment role trust policy is restricted to the repository's `main` branch. Feature branches and pull requests execute CI but do not receive deployment credentials.

## Origin analytics flow

```mermaid
flowchart LR
    Origin[Private S3 origin] -->|Server access logs| Logs[Private logs bucket\ns3-access/]
    Logs -->|ObjectCreated prefix filter| Analyzer[portfolio-log-analyzer\nPython 3.13]
    Analyzer -->|sanitised aggregates| ObjectReports[analytics/objects/]
    Scheduler[EventBridge Scheduler\n08:00 Europe/Berlin] --> Daily[portfolio-daily-report\nPython 3.13]
    ObjectReports --> Daily
    Daily --> DailyReports[analytics/daily/]
    Daily --> Topic[SNS analytics topic]
    Topic --> Owner[Confirmed owner subscription]
```

The analytics pipeline is deployed and tested. S3 notifications invoke the analyzer only for `s3-access/` objects, preventing report recursion. The Scheduler provides its original scheduled time to the daily Lambda so retries preserve the same Berlin reporting period. Both functions use the shared unreserved Lambda concurrency pool because the account's regional concurrency quota is 10; an attempted daily reserved-concurrency allocation was rejected by AWS.

## Security and operations

- GitHub Actions uses GitHub OIDC and AWS STS to assume a least-privilege IAM role instead of storing long-lived AWS access keys.
- S3 Block Public Access is enabled; CloudFront is the public delivery path.
- CloudWatch alarms monitor CloudFront error rates. The 4xx alarm uses metric math: it notifies on a 30% or higher rate only when at least 10 requests occur in a 15-minute period; low-volume 4xx activity remains visible in CloudWatch without SNS noise. The existing 5xx alarm is unchanged.
- Terraform manages 43 AWS resources, including encrypted and versioned S3 remote state with native S3 state locking. The most recent production plan reported no changes.
- AWS WAF is associated with the CloudFront distribution; CloudFront uses managed security response headers.
- GitHub Actions are SHA-pinned and Dependabot maintains npm and Actions updates.
- Secrets, tokens, private keys, and production credentials must not be stored in this repository.

## Platform components

| Area | Implemented control |
| --- | --- |
| Origin | Private Amazon S3 bucket with Block Public Access, BucketOwnerEnforced ownership, SSE-S3 encryption, and OAC-only reads. |
| Edge | CloudFront with OAC, HTTPS redirect, HTTP/2, HTTP/3, IPv6, compression, managed cache policy, and security response headers. |
| DNS and TLS | Route 53 hosted zone, A and AAAA aliases, ACM RSA-2048 certificate, and DNS validation record. |
| Edge protection | AWS WAF web ACL with Amazon IP reputation, common rule set, and known bad inputs managed groups. |
| Deployment identity | GitHub OIDC provider, AWS STS `AssumeRoleWithWebIdentity`, and a least-privilege IAM role. |
| Observability | CloudWatch 4xx metric-math and 5xx error-rate alarms, S3 Server Access Logging, two Python 3.13 Lambda functions, EventBridge Scheduler, bounded report storage, and dedicated SNS topics. The 4xx alarm has an ALARM action only; the unchanged 5xx alarm retains ALARM and OK actions. |
| Origin analytics | S3 Server Access Logging, two Python 3.13 Lambda functions, EventBridge Scheduler, bounded report storage, and a dedicated SNS report topic. |
| Cost plan | CloudFront Free Flat-Rate Plan subscription associated with the distribution, WAF ACL, and hosted zone. |

## Responsibility boundaries

| Area | Responsibility |
| --- | --- |
| Frontend | React source, static build, accessibility, SEO metadata, and client-side section navigation. |
| Infrastructure | S3, CloudFront, OAC, Route 53, ACM, IAM/OIDC, monitoring, serverless origin analytics, and infrastructure-as-code state. |
| CI/CD | Quality checks, production build, OIDC authentication, static asset upload, and cache invalidation policy. |

## Static hosting considerations

The current application navigates with fragment links, so it does not require SPA route fallback rules. If client-side path routing is added later, configure a CloudFront custom error response or rewrite so application routes serve `index.html`, while missing static assets continue to return their actual error status.

## Security response headers

The CloudFront distribution references a managed security response headers policy. Production header checks have observed HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and XSS protection headers. A Content Security Policy is documented as a frontend recommendation only; it is not currently enforced. See [Frontend security](frontend-security.md).

## Frontend boundary

The frontend remains a static artifact. It does not create, mutate, or require AWS resources at runtime; infrastructure and deployment changes belong to their respective Terraform and GitHub Actions areas.
