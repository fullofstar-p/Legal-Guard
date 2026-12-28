import type {
  ComplianceRule,
  DashboardData,
  DesensitizationPreview,
  DetectedEntity,
  KBDocumentItem,
  OutboundLogItem,
  ReviewWorkspaceData,
  RuleSet,
  SystemSettingsData,
  TaskListItem,
  UserInfo,
} from '../types';

let currentUsername = 'legal';

export function setCurrentUsername(username: string) {
  currentUsername = username;
}

export function getCurrentUsername(): string {
  return currentUsername;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  headers.set('X-User', currentUsername);
  if (!(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let msg = `请求失败 (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  // Dashboard & Tasks
  getDashboard: () => request<DashboardData>('/api/tasks/dashboard'),
  listTasks: () => request<TaskListItem[]>('/api/tasks'),
  uploadTask: (file: File, ruleSetId: string, amountStrategy: string) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('rule_set_id', ruleSetId);
    fd.append('amount_strategy', amountStrategy);
    return request<{ task_id: string; status: string }>('/api/tasks/upload', {
      method: 'POST',
      body: fd,
    });
  },
  createFromSample: (sampleKey: string, ruleSetId?: string, amountStrategy = 'RANGE') =>
    request<{ task_id: string; status: string }>('/api/tasks/from-sample', {
      method: 'POST',
      body: JSON.stringify({
        sample_key: sampleKey,
        rule_set_id: ruleSetId || null,
        amount_strategy: amountStrategy,
      }),
    }),
  getDesensitization: (taskId: string) =>
    request<DesensitizationPreview>(`/api/tasks/${taskId}/desensitization`),
  updateDesensitization: (
    taskId: string,
    payload: {
      entities?: DetectedEntity[];
      add_term?: string;
      add_entity_type?: string;
      add_to_global_dict?: boolean;
      whitelist_term?: string;
    }
  ) =>
    request<DesensitizationPreview>(`/api/tasks/${taskId}/desensitization/entities`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  confirmAndAudit: (taskId: string) =>
    request<{ task_id: string; status: string }>(`/api/tasks/${taskId}/confirm-and-audit`, {
      method: 'POST',
    }),
  getTaskStatus: (taskId: string) =>
    request<{
      id: string;
      status: string;
      progress_pct: number;
      progress_message: string;
      error_message: string;
      used_demo_mode: boolean;
    }>(`/api/tasks/${taskId}/status`),
  getReview: (taskId: string) => request<ReviewWorkspaceData>(`/api/tasks/${taskId}/review`),
  updateFindingReview: (
    taskId: string,
    findingId: string,
    payload: {
      human_review_status: string;
      human_override_status?: string;
      human_notes?: string;
      save_as_exception?: boolean;
    }
  ) =>
    request<{ ok: boolean; saved_exception: boolean }>(
      `/api/tasks/${taskId}/findings/${findingId}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }
    ),

  // Knowledge Base & Rule Sets
  listRuleSets: () => request<RuleSet[]>('/api/kb/rule-sets'),
  listRules: (ruleSetId: string) => request<ComplianceRule[]>(`/api/kb/rule-sets/${ruleSetId}/rules`),
  createRule: (
    ruleSetId: string,
    payload: {
      rule_code: string;
      title: string;
      category: string;
      check_type: string;
      default_severity: string;
      standard_desc: string;
      redline_desc: string;
      keywords: string[];
      status: string;
    }
  ) =>
    request<{ id: string }>(`/api/kb/rule-sets/${ruleSetId}/rules`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateRule: (ruleId: string, payload: Record<string, unknown>) =>
    request<{ ok: boolean }>(`/api/kb/rules/${ruleId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteRule: (ruleId: string) =>
    request<{ ok: boolean }>(`/api/kb/rules/${ruleId}`, { method: 'DELETE' }),
  listKBDocuments: () => request<KBDocumentItem[]>('/api/kb/documents'),
  uploadKBDocument: (file: File, title: string, docType: string) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('title', title);
    fd.append('doc_type', docType);
    return request<{ id: string; title: string; chunk_count: number }>('/api/kb/documents/upload', {
      method: 'POST',
      body: fd,
    });
  },
  searchKB: (query: string, topK = 5) =>
    request<
      Array<{
        chunk_id: string;
        document_title: string;
        section_title: string;
        content: string;
        score: number;
      }>
    >('/api/kb/search', {
      method: 'POST',
      body: JSON.stringify({ query, top_k: topK }),
    }),
  listExceptions: () =>
    request<
      Array<{
        id: string;
        rule_id: string;
        rule_code: string;
        rule_title: string;
        quoted_text: string;
        reason: string;
        created_by: string;
        created_at: string | null;
      }>
    >('/api/kb/exceptions'),
  deleteException: (id: string) =>
    request<{ ok: boolean }>(`/api/kb/exceptions/${id}`, { method: 'DELETE' }),

  // Governance & Settings
  listUsers: () => request<UserInfo[]>('/api/governance/users'),
  listOutboundLogs: () => request<OutboundLogItem[]>('/api/governance/outbound-logs'),
  listSensitiveTerms: () =>
    request<Array<{ id: string; term: string; entity_type: string; is_whitelist: boolean }>>(
      '/api/governance/sensitive-terms'
    ),
  addSensitiveTerm: (term: string, entityType: string, isWhitelist: boolean) =>
    request<{ id: string }>('/api/governance/sensitive-terms', {
      method: 'POST',
      body: JSON.stringify({ term, entity_type: entityType, is_whitelist: isWhitelist }),
    }),
  deleteSensitiveTerm: (id: string) =>
    request<{ ok: boolean }>(`/api/governance/sensitive-terms/${id}`, { method: 'DELETE' }),
  getSettings: () => request<SystemSettingsData>('/api/governance/settings'),
  updateSettings: (payload: Record<string, unknown>) =>
    request<SystemSettingsData>('/api/governance/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  purgeExpired: () =>
    request<{ removed_files: number; cleared_vaults: number }>('/api/governance/purge-expired', {
      method: 'POST',
    }),
};
