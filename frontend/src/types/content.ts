export type SkillCategory = {
  title: string;
  summary: string;
  skills: string[];
};

export type Project = {
  title: string;
  description: string;
  problem: string;
  technologies: string[];
  repository: string;
  releaseHistory?: string;
  featured?: boolean;
  status: 'Public repository' | 'Live / Production';
};

export type DevelopmentItem = {
  title: string;
  detail: string;
};
