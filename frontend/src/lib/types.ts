export type Decision = "passed" | "blocked";

export interface User {
  id: number;
  login: string;
  name?: string;
}

export interface MeResponse {
  user: User;
  org: { id: number; name: string };
  role: string;
}

export interface RunStub {
  id: number;
  status: string;
  decision: Decision | null;
  created_at: string | null;
}

export interface RepoSummary {
  id: number;
  full_name: string;
  clone_path: string;
  default_branch: string;
  document_count: number;
  latest_runs: RunStub[];
}

export interface RequirementItem {
  key: string;
  title: string;
  acceptance: string[];
  text: string;
}

export interface RequirementDoc {
  id: number;
  repo_id: number;
  title: string;
  sha: string;
  created_at: string | null;
  items: RequirementItem[];
}

export interface RepoDetail {
  id: number;
  full_name: string;
  clone_path: string;
  default_branch: string;
  documents: RequirementDoc[];
}

export interface Commit {
  sha: string;
  short: string;
  subject: string;
  date: string;
}

export interface MatrixCandidate {
  path: string;
  symbol: string;
  kind: string;
  lineno: number;
  end_lineno: number;
}

export interface MatrixRow {
  key: string;
  title: string;
  acceptance: string[];
  status: string;
  reason: string;
  candidate: MatrixCandidate | null;
  covered: boolean;
  probe_verdict: string | null;
}

export interface Finding {
  id: number;
  level: string;
  verdict: string;
  kind: string;
  title: string;
  detail: string;
  requirement_key: string | null;
  file: string | null;
  line_start: number | null;
  line_end: number | null;
  symbol: string | null;
  evidence: Record<string, unknown>;
}

export interface Probe {
  id: number;
  finding_id: number | null;
  filename: string;
  content: string;
  base_exit: number;
  head_exit: number;
  verdict: string;
}

export interface RunSummary {
  decision?: Decision;
  files_changed?: number;
  changed_symbols?: number;
  suite_exit?: number;
  coverage_available?: boolean;
  requirements_checked?: number;
  duration_ms?: number;
  findings?: { block?: number; warn?: number; info?: number };
  matrix?: Record<string, number>;
}

export interface RunDetail {
  id: number;
  repo_id: number;
  pr_id: number | null;
  status: string;
  decision: Decision | null;
  error: string | null;
  summary: RunSummary;
  model: string | null;
  tokens: number | null;
  cost_usd: number | null;
  base_sha: string;
  head_sha: string;
  requirement_doc_id: number | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  pr: { number: number | null; title: string; author: string; body: string } | null;
  matrix: MatrixRow[];
  findings: Finding[];
  probes: Probe[];
}

export interface RunListItem {
  id: number;
  repo_id: number;
  pr_id: number | null;
  status: string;
  decision: Decision | null;
  error: string | null;
  summary: RunSummary;
  model: string | null;
  tokens: number | null;
  cost_usd: number | null;
  base_sha: string;
  head_sha: string;
  created_at: string | null;
  pr: { number: number | null; title: string; author: string; body: string } | null;
}

export interface ConfigResponse {
  version: string;
  model_provider: string;
  model_name: string;
  sandbox: string;
  github_configured: boolean;
  dev_auth: boolean;
}
