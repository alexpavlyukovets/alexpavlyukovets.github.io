import { Icon } from '../components/Icon';

const support = [
  'Private S3 origin + CloudFront OAC',
  'Least-privilege IAM + GitHub OIDC / AWS STS',
  'Route 53 + ACM + AWS WAF',
  'Terraform + encrypted remote state management',
  'CloudWatch monitoring + SNS notifications',
  'Serverless S3 origin analytics',
  'Pinned Actions + Dependabot updates',
  'CloudFront security response headers',
];

export function Architecture() {
  return <section className="section architecture" id="architecture" aria-labelledby="architecture-title">
    <div className="section-heading"><div><p className="section-kicker">04 / production architecture</p><h2 id="architecture-title">Static delivery, implemented as a cloud-native stack.</h2></div><p>Production delivery, request handling, and origin analytics are separate flows managed as Infrastructure as Code in the repository.</p></div>
    <div className="architecture-panel">
      <div className="architecture-flow" aria-label="Production deployment and website request architecture"><div className="flow-node developer"><span>01</span><strong>Developer</strong><small>Source changes</small></div><div className="flow-line">↓</div><div className="flow-node"><span>02</span><strong>GitHub repository</strong><small>Version control</small></div><div className="flow-line">↓</div><div className="flow-node"><span>03</span><strong>GitHub Actions</strong><small>OIDC delivery pipeline</small></div><div className="flow-line">↓</div><div className="flow-node cloud"><span>04</span><strong>Amazon S3</strong><small>Private static origin</small></div><div className="flow-connection">↕</div><div className="flow-node cloud"><span>05</span><strong>Amazon CloudFront</strong><small>CDN, HTTPS, OAC</small></div><div className="flow-connection">↕</div><div className="flow-node visitor"><span>06</span><strong>End user</strong><small>Fast, secure access</small></div></div>
      <aside className="architecture-support"><div className="support-icon"><Icon name="terminal" /></div><h3>Supporting controls</h3><ul>{support.map((item) => <li key={item}><Icon name="check" />{item}</li>)}</ul><p>43 Terraform-managed resources define the delivery, security, monitoring, and analytics controls.</p></aside>
    </div>
    <p className="architecture-caption">Deployment flow moves reviewed static assets through GitHub Actions. Website request flow is End user → CloudFront → private S3 origin through OAC.</p>
    <div className="analytics-panel" aria-labelledby="analytics-title"><div className="analytics-heading"><p className="section-kicker">serverless observability &amp; analytics</p><h3 id="analytics-title">Event-driven S3 origin analytics.</h3><p>Analytics measure S3 origin requests, not total website requests or unique visitors. CloudFront cache hits are not included, and S3 access logging is best effort.</p></div><div className="analytics-flow" aria-label="Serverless observability and analytics architecture"><div className="analytics-node cloud"><strong>S3 origin</strong><small>Server access logging</small></div><div className="analytics-arrow">→</div><div className="analytics-node"><strong>Private logs bucket</strong><small>S3 access logs</small></div><div className="analytics-arrow">→</div><div className="analytics-node"><strong>S3 Event Notifications</strong><small>ObjectCreated filter</small></div><div className="analytics-arrow">→</div><div className="analytics-node cloud"><strong>Python 3.13 Lambda</strong><small>Log Analyzer</small></div><div className="analytics-arrow">→</div><div className="analytics-node"><strong>Aggregated JSON</strong><small>Privacy-preserving reports</small></div><div className="analytics-branch"><div className="analytics-node"><strong>EventBridge Scheduler</strong><small>Daily schedule</small></div><div className="analytics-arrow">→</div><div className="analytics-node cloud"><strong>Daily Report Lambda</strong><small>Processing-period summary</small></div><div className="analytics-arrow">→</div><div className="analytics-node"><strong>Amazon SNS</strong><small>Email notifications</small></div><div className="analytics-arrow">→</div><div className="analytics-node monitor"><strong>CloudWatch</strong><small>Operational monitoring</small></div></div></div><p className="architecture-validation">Verified project validation: two Python 3.13 Lambda functions, automated CI/CD, private encrypted storage, HTTPS/CDN/WAF protection, event-driven analytics, daily reporting, zero Terraform drift at the last production validation, and 16/16 Python unit tests at v2.1.0 validation. These are recorded validation results, not a live dashboard.</p></div>
  </section>;
}
