// API 客户端：演示级认证用请求头 X-User-Name，角色取自后端种子用户。

export type Role = "reporter" | "developer" | "qa" | "release" | "support" | "maintainer";

export interface User {
  id: number;
  name: string;
  display_name: string;
  role: Role;
  customer: string | null;
}

export interface Product {
  id: number;
  name: string;
  current_version: string;
  configs: { key: string; name: string; description: string }[];
  current_support_configs: string[];
  support_effective_from: number;
}

export interface Coverage {
  version: string;
  covered: boolean;
  installation_id: number | null;
}

export interface Defect {
  id: number;
  key: string;
  title: string;
  product_id: number;
  product_name: string;
  affected_versions: string[];
  status: string;
  created_at: number;
  closed_at: number | null;
  close_note: string | null;
  config: string;
  repro_steps: string;
  expected_result: string;
  actual_result: string;
  reporter: User;
  repro_attempts: { id: number; verdict: string; note: string; created_at: number }[];
  coverage: Coverage[];
}

export interface Message {
  id: number;
  kind: "internal" | "public";
  body: string;
  created_at: number;
  author: User;
}

export interface Attachment {
  id: number;
  filename: string;
  owner_customer: string;
  created_at: number;
  content: string | null;
  note: string | null;
}

export interface QaSummary {
  required_configs: string[];
  missing_configs: string[];
  passed_configs: string[];
  blocking_configs: string[];
  all_passed: boolean;
  per_config: Record<string, unknown>;
}

export interface Build {
  id: number;
  build_no: string;
  change_id: number;
  change_no: string;
  defect_id: number;
  developer: User;
  required_configs: string[];
  config_summary: Record<string, string>;
  code_edition: Record<string, Record<string, string>>;
  created_at: number;
  candidate_state: string;
  candidate_note: string | null;
  approved_at: number | null;
  qa_summary: QaSummary;
}

export interface Change {
  id: number;
  change_no: string;
  defect_id: number;
  description: string;
  created_at: number;
  developer: User;
}

export interface TestCase {
  id: number;
  defect_id: number;
  title: string;
  config_key: string;
  test_input: string;
  expected_output: string;
  steps: Record<string, unknown>[];
  version: number;
  archived: boolean;
  edited_from_id: number | null;
  edit_reason: string | null;
  created_at: number;
}

export interface ConfigResult {
  id: number;
  config_key: string;
  seq: number;
  state: string;
  phase_entered_at: number | null;
  install_clear_minutes: number;
  test_minutes: number;
  records: Record<string, unknown>[];
  actual_output: string | null;
  failure_reason: string | null;
  isolation_check: { clean?: boolean; stale_records?: unknown[]; domain?: string };
  resolved_note: string | null;
}

export interface Run {
  id: number;
  run_no: string;
  build_id: number;
  build_no: string;
  state: string;
  slot: string | null;
  data_domain: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  queued_note: string;
  delay_minutes: number;
  contamination_config: string | null;
  timeout_config: string | null;
  live_records: Record<string, unknown>[];
  config_results: ConfigResult[];
}

export interface Slot {
  id: number;
  name: string;
  state: string;
  data_domain: string | null;
  occupied_since: number | null;
  run_no: string | null;
}

export interface Installation {
  id: number;
  install_no: string;
  build_id: number;
  build_no: string;
  target_customer: string;
  target_version: string;
  requested_config: string;
  returned_build_no: string | null;
  returned_config: string | null;
  state: string;
  matched: boolean;
  note: string;
  created_at: number;
}

export interface EventLog {
  id: number;
  ts: number;
  category: string;
  message: string;
  payload: Record<string, unknown>;
  actor: User | null;
}

export interface ProtocolInfo {
  implemented: string;
  name: string;
  rules: string[];
  sample: Record<string, unknown>;
  tradeoff: string;
}

// --- 维护分支 ---

export interface MaintenanceLine {
  id: number;
  key: string;
  name: string;
  product_id: number;
  product_name: string | null;
  version: string;
  state: string;
  baseline_seq: number;
  abandon_reason: string | null;
  abandoned_at: number | null;
  owner: User;
  created_at: number;
}

export interface RepoChange {
  change_ref: string;
  title: string;
  kind: string;
  requires: string[];
  conflicts_with: string[];
}

export interface PatchGroup { id: number; group_ref: string; name: string; members: string[] }

export interface GroupRecord {
  id: number; group_id: number; line_id: number; state: string;
  evidence_note: string; withdrawn_reason: string | null;
  created_at: number; withdrawn_at: number | null;
}

export interface RepoView { changes: RepoChange[]; groups: PatchGroup[]; group_records: GroupRecord[] }

export interface PreviewDetail {
  change_ref: string; title: string; kind: string; requires: string[];
  conflicts_with: string[]; adaptation_no: string | null;
  compatibility_state: string; allowed_interfaces: string[]; already_in_baseline: boolean;
}

export interface DependencyPreview {
  line_id: number; line_key: string; target_change: string; baseline_seq: number;
  direct_requires: string[]; minimum_set: string[]; minimum_set_detail: PreviewDetail[];
  candidate_groups: { group_id: number; group_ref: string; members: string[] }[];
  repo_known_refs: string[];
}

export interface WorkPlan {
  delivery_kind: string;
  combination_proof_items: number;
  combination_proof_minutes: number;
  regression_items: number;
  regression_minutes: number;
  group_record_used: { record_id: number; state: string; evidence_note: string } | null;
  total_qa_minutes: number;
  customer_receives_changes: string[];
  customer_receives_count: number;
  evidence_note: string;
}

export interface CheckIssue { type: string; message: string; [k: string]: unknown }

export interface BackportRequest {
  id: number; req_no: string; line_id: number; line_key: string;
  defect_id: number | null; developer: User; target_change_ref: string;
  delivery_kind: string; requested_changes: string[]; group_id: number | null;
  baseline_seq: number; state: string;
  missing_dependencies: CheckIssue[]; conflicts: CheckIssue[]; baseline_issues: CheckIssue[];
  work_plan: WorkPlan; decision_note: string | null;
  duplicate_of_id: number | null; created_at: number; decided_at: number | null;
}

export interface MaintenanceQaItem {
  id: number; seq: number; kind: string; title: string; detail: string;
  minutes: number; state: string; phase_entered_at: number | null; result_note: string | null;
}

export interface MaintenanceQaRun {
  id: number; run_no: string; build_id: number; build_no: string; line_id: number;
  qa: User; state: string; created_at: number; started_at: number | null;
  finished_at: number | null; total_minutes: number; note: string;
  items: MaintenanceQaItem[];
}

export interface MaintenanceBuild {
  id: number; build_no: string; line_id: number; line_key: string;
  request_id: number; defect_id: number | null; developer: User;
  delivery_kind: string; changes: string[]; adaptation_nos: Record<string, string>;
  baseline_seq: number; code_edition: Record<string, unknown>;
  manifest: Record<string, unknown>; candidate_state: string;
  faults: { fault_ref: string; note: string; at: number; changes: string[] }[];
  created_at: number; qa_runs: MaintenanceQaRun[];
}

export interface MaintenanceInstallation {
  id: number; install_no: string; build_id: number; build_no: string;
  line_id: number; line_key: string; target_customer: string; target_version: string;
  state: string; returned_build_no: string | null; matched: boolean;
  requested_at: number; receipt_at: number | null; delay_minutes: number; note: string;
}

export interface LineBoard {
  line: { id: number; key: string; name: string; version: string; state: string;
          baseline_seq: number; abandon_reason: string | null };
  baseline: { seq: number; component_summary: Record<string, string>;
              included_changes: string[]; effective_from: number; reason: string };
  interfaces: { iface_ref: string; name: string; allowed_changes: string[] }[];
  compatibilities: { change_ref: string; adaptation_no: string; state: string; note: string }[];
  requests: BackportRequest[];
  builds: {
    build_id: number; build_no: string; delivery_kind: string; changes: string[];
    adaptation_nos: Record<string, string>; baseline_seq: number; candidate_state: string;
    manifest: Record<string, unknown>; faults: unknown[];
    qa_runs: { run_id: number; run_no: string; state: string; total_minutes: number;
               passed_items: number; total_items: number }[];
  }[];
  installations: {
    install_id: number; install_no: string; build_id: number; build_no: string;
    customer: string; version: string; state: string; matched: boolean;
    requested_at: number; receipt_at: number | null; delay_minutes: number; note: string;
  }[];
  defect_status: { defect_id: number | null; fixed: boolean;
                   matched_installations: string[]; explanation: string };
}

let currentUser = "";
export function setUser(name: string) {
  currentUser = name;
  localStorage.setItem("dp_user", name);
}
export function getUser() {
  return currentUser || localStorage.getItem("dp_user") || "";
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-User-Name": getUser(),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error(data?.detail || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export const api = {
  get: <T,>(p: string) => request<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
};
