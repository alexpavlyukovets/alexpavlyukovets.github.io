import type { DevelopmentItem, Project, SkillCategory } from '../types/content';

export const navigation = [
  { label: 'About', href: '#about' },
  { label: 'Skills', href: '#skills' },
  { label: 'Projects', href: '#projects' },
  { label: 'Architecture', href: '#architecture' },
  { label: 'Contact', href: '#contact' },
] as const;

export const skillCategories: SkillCategory[] = [
  {
    title: 'Cloud computing',
    summary: 'Hands-on focus',
    skills: ['AWS', 'EC2', 'S3', 'VPC', 'IAM', 'Route 53', 'CloudFront', 'Lambda', 'CloudFormation', 'EventBridge Scheduler', 'Amazon SNS', 'AWS WAF', 'CloudWatch Monitoring'],
  },
  {
    title: 'Operating systems & networking',
    summary: 'Hands-on focus',
    skills: ['Linux', 'Ubuntu', 'Bash', 'SSH', 'TCP/IP', 'DNS', 'HTTP/HTTPS', 'Subnetting'],
  },
  {
    title: 'DevOps & automation',
    summary: 'Hands-on focus',
    skills: ['Git', 'GitHub', 'Docker', 'Terraform', 'Infrastructure as Code', 'Remote State Management', 'GitHub Actions', 'OIDC', 'Least-Privilege IAM', 'Serverless Architecture', 'Event-Driven Architecture'],
  },
  {
    title: 'Programming & web development',
    summary: 'Applied development background',
    skills: ['Python', 'Python Automation', 'Unit Testing', 'Flask', 'JavaScript', 'TypeScript', 'React', 'Node.js', 'HTML', 'CSS', 'SCSS'],
  },
  {
    title: 'Databases',
    summary: 'Hands-on focus',
    skills: ['MySQL', 'Amazon RDS', 'SQLite'],
  },
];

export const learningNow = ['AWS architecture patterns', 'Terraform module design', 'Operational monitoring practices'];

export const projects: Project[] = [
  {
    title: 'AWS Cloud & DevOps Portfolio',
    description: 'A live React and TypeScript portfolio delivered through a private S3 origin, CloudFront, Terraform, GitHub Actions OIDC delivery, layered security controls, monitoring, and serverless S3 origin analytics.',
    problem: 'Demonstrates an implemented static delivery platform with Infrastructure as Code, least-privilege automation, observability, and event-driven reporting.',
    technologies: ['AWS', 'Terraform', 'Python', 'Lambda', 'S3', 'CloudFront', 'EventBridge', 'SNS', 'CloudWatch', 'WAF', 'GitHub Actions', 'OIDC', 'React', 'TypeScript'],
    repository: 'https://github.com/alexpavlyukovets/alexpavlyukovets.github.io',
    releaseHistory: 'https://github.com/alexpavlyukovets/alexpavlyukovets.github.io/releases',
    featured: true,
    status: 'Live / Production',
  },
  {
    title: 'MySQL Solutions',
    description: 'A collection of practical MySQL exercises and solutions for strengthening relational database fundamentals.',
    problem: 'Turns database concepts into repeatable, query-driven practice.',
    technologies: ['MySQL', 'SQL'],
    repository: 'https://github.com/alexpavlyukovets/MySQL-Solutions',
    status: 'Public repository',
  },
  {
    title: 'SQLite SQLAlchemy',
    description: 'Python examples for working with SQLite through SQLAlchemy and building a clear persistence layer.',
    problem: 'Explores a maintainable bridge between application code and relational data.',
    technologies: ['Python', 'SQLite', 'SQLAlchemy'],
    repository: 'https://github.com/alexpavlyukovets/SQLite-SQLAlchemy',
    status: 'Public repository',
  },
  {
    title: 'Flask Jinja',
    description: 'A Flask project centred on server-rendered templates and structured web application fundamentals.',
    problem: 'Practises composing dynamic, maintainable web views with a minimal Python stack.',
    technologies: ['Python', 'Flask', 'Jinja'],
    repository: 'https://github.com/alexpavlyukovets/Flask-Jinja',
    status: 'Public repository',
  },
];

export const professionalDevelopment: DevelopmentItem[] = [
  {
    title: 'Web development foundation',
    detail: 'Practical work across HTML, CSS, JavaScript, React, Node.js, Python, Flask, and relational databases.',
  },
  {
    title: 'Cloud & DevOps direction',
    detail: 'Applied project work includes Terraform-managed AWS delivery, private S3 and CloudFront hosting, GitHub Actions with OIDC, WAF protection, CloudWatch monitoring, and event-driven S3 analytics.',
  },
  {
    title: 'Observability and automation project work',
    detail: 'Implemented Python Lambda log analysis, EventBridge-scheduled reporting, Amazon SNS notifications, and local unit tests for the portfolio’s S3 origin analytics workflow.',
  },
];
