export interface AppInfo {
  name: string;
  version: string;
  platform: string;
  desktop: boolean;
  homeDirectory: string;
}

export interface RecentProject {
  path: string;
  name: string;
  lastOpenedAt: string | null;
  exists: boolean;
}

export interface WorkflowStep {
  index: number;
  action: string;
  selector: string | null;
  caption: string;
  chapter: string;
  assertions: number;
  hasNarration: boolean;
  zoom: number;
}

export interface ProjectDetail {
  name: string;
  path: string;
  directory: string;
  yamlName: string;
  url: string;
  stepCount: number;
  workflow: WorkflowStep[];
  opening: { title: string; subtitle: string };
  closing: { title: string; subtitle: string };
  branding: {
    name: string;
    accent: string;
    background: string;
    foreground: string;
  };
  validation: { valid: boolean; problems: string[] };
}

export interface ProjectPreview {
  ok: boolean;
  name: string;
  parent: string;
  destination: string | null;
  problems: string[];
}

export interface JobSummary {
  id: string;
  kind: string;
  title: string;
  state: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  progress: number;
  message: string;
  error: { code: string; message: string } | null;
}
