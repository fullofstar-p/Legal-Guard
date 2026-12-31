import type {
  ComplianceRule,
  DashboardData,
  DepartmentItem,
  DesensitizationPreview,
  DetectedEntity,
  DocTypeItem,
  KBChunkDetail,
  KBDocumentItem,
  LoginResponse,
  OutboundLogItem,
  PaginatedResponse,
  PermissionGroup,
  ReviewWorkspaceData,
  RoleItem,
  RuleSet,
  SecurityAuditLogItem,
  SystemSettingsData,
  TaskListItem,
  UserInfo,
  XlsxPreviewResponse,
} from '../types';

const TOKEN_STORAGE_KEY = 'legalguard_access_token';
let unauthorizedHandler: (() => void) | null = null;

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export function setUnauthorizedHandler(fn: (() => void) | null) {
  unauthorizedHandler = fn;
}

async function request<T>(path: string, init: RequestInit = {}, skipAuthRedirect = false): Promise<T> {
  const headers = new Headers(init.headers || {});
  const token = getAuthToken();
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(path, { ...init, headers, credentials: 'include' });
  if (!resp.ok) {
    let msg = `请求失败 (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      // ignore
    }
    if (resp.status === 401 && !skipAuthRedirect) {
      setAuthToken(null);
      if (unauthorizedHandler) unauthorizedHandler();
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

function extractFilenameFromDisposition(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      return utf8Match[1].trim();
    }
  }
  const plainMatch = disposition.match(/filename="?([^";]+)"?/i);
  return plainMatch?.[1]?.trim() || fallback;
}

export async function downloadAuthedFile(path: string, fallbackFilename: string): Promise<void> {
  const headers = new Headers();
  const token = getAuthToken();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { method: 'GET', headers, credentials: 'include' });
  if (!resp.ok) {
    let msg = `导出失败 (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      // ignore
    }
    if (resp.status === 401) {
      setAuthToken(null);
      if (unauthorizedHandler) unauthorizedHandler();
    }
    throw new Error(msg);
  }
  const blob = await resp.blob();
  const filename = extractFilenameFromDisposition(
    resp.headers.get('Content-Disposition'),
    fallbackFilename
  );
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export async function openAuthedHtmlPreview(path: string): Promise<void> {
  const headers = new Headers();
  const token = getAuthToken();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { method: 'GET', headers, credentials: 'include' });
  if (!resp.ok) {
    let msg = `打开预览失败 (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      // ignore
    }
    if (resp.status === 401) {
      setAuthToken(null);
      if (unauthorizedHandler) unauthorizedHandler();
    }
    throw new Error(msg);
  }
  const htmlText = await resp.text();
  const blob = new Blob([htmlText], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  window.open(url, '_blank', 'noopener,noreferrer');
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export const api = {
  // Authentication & Session
  login: async (username: string, password: string) => {
    const res = await request<LoginResponse>(
      '/api/auth/login',
      {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      },
      true
    );
    setAuthToken(res.access_token);
    return res;
  },
  logout: async () => {
    try {
      await request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }, true);
    } finally {
      setAuthToken(null);
    }
  },
  getMe: () => request<UserInfo>('/api/auth/me', {}, true),
  changePassword: async (currentPassword: string, newPassword: string) => {
    const res = await request<LoginResponse & { ok: boolean }>('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    });
    if (res.access_token) {
      setAuthToken(res.access_token);
    }
    return res;
  },

  // Dashboard & Tasks
  getDashboard: () => request<DashboardData>('/api/tasks/dashboard'),
  listTasks: (params: { page?: number; page_size?: number; keyword?: string; status?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    if (params.status) sp.set('status', params.status);
    const qs = sp.toString();
    return request<PaginatedResponse<TaskListItem>>(`/api/tasks${qs ? `?${qs}` : ''}`);
  },
  deleteTask: (taskId: string) =>
    request<{ ok: boolean }>(`/api/tasks/${taskId}`, { method: 'DELETE' }),
  batchDeleteTasks: (ids: string[]) =>
    request<{ deleted_count: number }>('/api/tasks/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),
  uploadTask: (file: File, ruleSetIds: string[], amountStrategy: string) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('rule_set_id', ruleSetIds[0] || '');
    fd.append('rule_set_ids', JSON.stringify(ruleSetIds));
    fd.append('amount_strategy', amountStrategy);
    return request<{ task_id: string; status: string }>('/api/tasks/upload', {
      method: 'POST',
      body: fd,
    });
  },
  getDesensitization: (taskId: string) =>
    request<DesensitizationPreview>(`/api/tasks/${taskId}/desensitization`),
  updateDesensitization: (
    taskId: string,
    payload: {
      entities?: DetectedEntity[];
      add_term?: string;
      add_placeholder?: string;
      add_entity_type?: string;
      add_to_global_dict?: boolean;
      whitelist_term?: string;
    }
  ) =>
    request<DesensitizationPreview>(`/api/tasks/${taskId}/desensitization/entities`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  redetectDesensitization: (taskId: string) =>
    request<DesensitizationPreview>(`/api/tasks/${taskId}/desensitization/redetect`, {
      method: 'POST',
    }),
  confirmAndAudit: (taskId: string) =>
    request<{ task_id: string; status: string }>(`/api/tasks/${taskId}/confirm-and-audit`, {
      method: 'POST',
    }),
  reAuditTask: (taskId: string, ruleSetIds?: string[]) =>
    request<{ task_id: string; status: string }>(`/api/tasks/${taskId}/re-audit`, {
      method: 'POST',
      body: JSON.stringify(ruleSetIds ? { rule_set_ids: ruleSetIds } : {}),
    }),
  cancelAuditTask: (taskId: string) =>
    request<{ task_id: string; status: string; cancelled: boolean }>(`/api/tasks/${taskId}/cancel`, {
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
      elapsed_seconds?: number;
      audit_speed_mode?: string;
      llm_main_model?: string;
    }>(`/api/tasks/${taskId}/status`),
  getReview: (taskId: string) => request<ReviewWorkspaceData>(`/api/tasks/${taskId}/review`),
  updateFindingReview: (
    taskId: string,
    findingId: string,
    payload: {
      human_review_status?: string;
      human_override_status?: string;
      human_notes?: string;
      save_as_exception?: boolean;
      suggestion?: string;
    }
  ) =>
    request<{ ok: boolean; saved_exception: boolean; removed_exception?: boolean; suggestion?: string }>(
      `/api/tasks/${taskId}/findings/${findingId}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }
    ),
  acceptHighConfidenceFindings: (taskId: string) =>
    request<{ accepted_count: number }>(`/api/tasks/${taskId}/findings/accept-high-confidence`, {
      method: 'POST',
    }),

  // Knowledge Base, Doc Types & Rule Sets
  listDocTypes: () => request<DocTypeItem[]>('/api/kb/doc-types'),
  createDocType: (payload: {
    code: string;
    name: string;
    description?: string;
    sort_order?: number;
  }) =>
    request<DocTypeItem>('/api/kb/doc-types', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateDocType: (
    docTypeId: string,
    payload: {
      code?: string;
      name?: string;
      description?: string;
      sort_order?: number;
    }
  ) =>
    request<DocTypeItem>(`/api/kb/doc-types/${docTypeId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteDocType: (docTypeId: string) =>
    request<{ ok: boolean }>(`/api/kb/doc-types/${docTypeId}`, { method: 'DELETE' }),

  listRuleSets: () => request<RuleSet[]>('/api/kb/rule-sets'),
  createRuleSet: (payload: {
    name: string;
    description: string;
    doc_type: string;
    party_stance: string;
    version: string;
  }) =>
    request<{ id: string; name: string }>('/api/kb/rule-sets', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateRuleSet: (
    ruleSetId: string,
    payload: {
      name?: string;
      description?: string;
      doc_type?: string;
      party_stance?: string;
      version?: string;
      is_active?: boolean;
    }
  ) =>
    request<{ id: string; name: string; is_active: boolean }>(`/api/kb/rule-sets/${ruleSetId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteRuleSet: (ruleSetId: string) =>
    request<{ ok: boolean }>(`/api/kb/rule-sets/${ruleSetId}`, { method: 'DELETE' }),
  listRules: (
    ruleSetId: string,
    params: { page?: number; page_size?: number; keyword?: string } = {}
  ) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    const qs = sp.toString();
    return request<PaginatedResponse<ComplianceRule>>(
      `/api/kb/rule-sets/${ruleSetId}/rules${qs ? `?${qs}` : ''}`
    );
  },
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
      legal_source?: string;
      source_type?: string;
      owner_department?: string;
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
  batchDeleteRules: (ids: string[]) =>
    request<{ deleted_count: number }>('/api/kb/rules/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),
  listKBDocuments: (params: { page?: number; page_size?: number; keyword?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    const qs = sp.toString();
    return request<PaginatedResponse<KBDocumentItem>>(`/api/kb/documents${qs ? `?${qs}` : ''}`);
  },
  getKBChunkDetail: (chunkId: string) => request<KBChunkDetail>(`/api/kb/chunks/${chunkId}`),
  updateKBChunk: (chunkId: string, payload: { section_title?: string; content?: string }) =>
    request<KBChunkDetail>(`/api/kb/chunks/${chunkId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteKBChunk: (chunkId: string) =>
    request<{ ok: boolean }>(`/api/kb/chunks/${chunkId}`, { method: 'DELETE' }),
  batchDeleteKBChunks: (ids: string[]) =>
    request<{ deleted_count: number }>('/api/kb/chunks/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),
  deleteKBDocument: (docId: string) =>
    request<{ ok: boolean }>(`/api/kb/documents/${docId}`, { method: 'DELETE' }),
  batchDeleteKBDocuments: (ids: string[]) =>
    request<{ deleted_count: number }>('/api/kb/documents/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),
  extractRulesFromDocument: (docId: string, ruleSetId: string, maxRules = 12) =>
    request<{
      extracted_count: number;
      mode: 'LIVE_LLM' | 'LOCAL_EXTRACTOR';
      rule_set_id: string;
      rule_set_name: string;
      rules: Array<{ id: string; rule_code: string; title: string; status: string }>;
    }>(`/api/kb/documents/${docId}/extract-rules`, {
      method: 'POST',
      body: JSON.stringify({ rule_set_id: ruleSetId, max_rules: maxRules }),
    }),
  batchPublishRules: (ruleSetId: string, ruleIds?: string[]) =>
    request<{ published_count: number }>(`/api/kb/rule-sets/${ruleSetId}/rules/batch-publish`, {
      method: 'POST',
      body: JSON.stringify({ rule_ids: ruleIds || null }),
    }),
  importRuleSetCSV: (ruleSetId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ imported_count: number; skipped_count: number }>(
      `/api/kb/rule-sets/${ruleSetId}/import-csv`,
      { method: 'POST', body: fd }
    );
  },
  previewXlsxImport: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<XlsxPreviewResponse>('/api/kb/import-xlsx/preview', {
      method: 'POST',
      body: fd,
    });
  },
  commitXlsxImport: (payload: {
    temp_file_id: string;
    mode: 'PER_SHEET' | 'MERGE';
    selected_sheets: string[];
    target_rule_set_id?: string | null;
    doc_type: string;
    party_stance: string;
    column_mapping: Record<string, number | null>;
    also_index_to_rag: boolean;
  }) =>
    request<{
      imported_rules: number;
      skipped_rows: number;
      created_rule_sets: Array<{ id: string; name: string; sheet: string }>;
      created_kb_chunks: number;
      embedding_provider: string;
    }>('/api/kb/import-xlsx/commit', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  reindexEmbeddings: () =>
    request<{
      reindexed_chunks: number;
      reindexed_rules: number;
      provider: string;
      model: string;
      dim: number;
    }>('/api/kb/reindex-embeddings', {
      method: 'POST',
    }),
  refreshRuleKeywords: (ruleSetId?: string) => {
    const qs = ruleSetId ? `?rule_set_id=${encodeURIComponent(ruleSetId)}` : '';
    return request<{ updated_count: number }>(`/api/kb/rules/refresh-keywords${qs}`, {
      method: 'POST',
    });
  },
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
  listExceptions: (params: { page?: number; page_size?: number; keyword?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    const qs = sp.toString();
    return request<
      PaginatedResponse<{
        id: string;
        rule_id: string;
        rule_code: string;
        rule_title: string;
        quoted_text: string;
        reason: string;
        created_by: string;
        created_at: string | null;
      }>
    >(`/api/kb/exceptions${qs ? `?${qs}` : ''}`);
  },
  deleteException: (id: string) =>
    request<{ ok: boolean }>(`/api/kb/exceptions/${id}`, { method: 'DELETE' }),
  batchDeleteExceptions: (ids: string[]) =>
    request<{ deleted_count: number }>('/api/kb/exceptions/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  // RBAC: Permissions, Roles, Departments, Users
  getPermissionCatalog: () => request<PermissionGroup[]>('/api/governance/permissions'),
  listRoles: () => request<RoleItem[]>('/api/governance/roles'),
  createRole: (payload: {
    code: string;
    name: string;
    description: string;
    permissions: string[];
    data_scope: 'ALL' | 'DEPARTMENT' | 'OWN';
  }) =>
    request<RoleItem>('/api/governance/roles', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateRole: (
    roleId: string,
    payload: {
      name?: string;
      description?: string;
      permissions?: string[];
      data_scope?: 'ALL' | 'DEPARTMENT' | 'OWN';
    }
  ) =>
    request<RoleItem>(`/api/governance/roles/${roleId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteRole: (roleId: string) =>
    request<{ ok: boolean }>(`/api/governance/roles/${roleId}`, { method: 'DELETE' }),

  listDepartments: () => request<DepartmentItem[]>('/api/governance/departments'),
  createDepartment: (payload: {
    code: string;
    name: string;
    parent_id?: string | null;
    manager_name?: string;
    description?: string;
    sort_order?: number;
    is_active?: boolean;
  }) =>
    request<DepartmentItem>('/api/governance/departments', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateDepartment: (
    deptId: string,
    payload: {
      code?: string;
      name?: string;
      parent_id?: string | null;
      manager_name?: string;
      description?: string;
      sort_order?: number;
      is_active?: boolean;
    }
  ) =>
    request<DepartmentItem>(`/api/governance/departments/${deptId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteDepartment: (deptId: string) =>
    request<{ ok: boolean }>(`/api/governance/departments/${deptId}`, { method: 'DELETE' }),

  listUsers: () => request<UserInfo[]>('/api/governance/users'),
  createUser: (payload: {
    username: string;
    display_name: string;
    role: string;
    department?: string;
    department_id?: string | null;
    password: string;
    must_change_password?: boolean;
  }) =>
    request<UserInfo>('/api/governance/users', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateUser: (
    userId: string,
    payload: {
      display_name?: string;
      role?: string;
      department?: string;
      department_id?: string | null;
      is_active?: boolean;
    }
  ) =>
    request<{ ok: boolean; user: UserInfo }>(`/api/governance/users/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  resetUserPassword: (
    userId: string,
    payload: { new_password: string; must_change_password?: boolean }
  ) =>
    request<{ ok: boolean }>(`/api/governance/users/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteUser: (userId: string) =>
    request<{ ok: boolean }>(`/api/governance/users/${userId}`, { method: 'DELETE' }),
  listSecurityLogs: (
    params: {
      page?: number;
      page_size?: number;
      keyword?: string;
      start_date?: string;
      end_date?: string;
    } = {}
  ) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    if (params.start_date) sp.set('start_date', params.start_date);
    if (params.end_date) sp.set('end_date', params.end_date);
    const qs = sp.toString();
    return request<PaginatedResponse<SecurityAuditLogItem>>(
      `/api/governance/security-logs${qs ? `?${qs}` : ''}`
    );
  },
  listOutboundLogs: (
    params: {
      page?: number;
      page_size?: number;
      keyword?: string;
      start_date?: string;
      end_date?: string;
    } = {}
  ) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    if (params.start_date) sp.set('start_date', params.start_date);
    if (params.end_date) sp.set('end_date', params.end_date);
    const qs = sp.toString();
    return request<PaginatedResponse<OutboundLogItem>>(
      `/api/governance/outbound-logs${qs ? `?${qs}` : ''}`
    );
  },
  listSensitiveTerms: (params: { page?: number; page_size?: number; keyword?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.page) sp.set('page', String(params.page));
    if (params.page_size) sp.set('page_size', String(params.page_size));
    if (params.keyword) sp.set('keyword', params.keyword);
    const qs = sp.toString();
    return request<
      PaginatedResponse<{ id: string; term: string; entity_type: string; is_whitelist: boolean }>
    >(`/api/governance/sensitive-terms${qs ? `?${qs}` : ''}`);
  },
  addSensitiveTerm: (term: string, entityType: string, isWhitelist: boolean) =>
    request<{ id: string }>('/api/governance/sensitive-terms', {
      method: 'POST',
      body: JSON.stringify({ term, entity_type: entityType, is_whitelist: isWhitelist }),
    }),
  deleteSensitiveTerm: (id: string) =>
    request<{ ok: boolean }>(`/api/governance/sensitive-terms/${id}`, { method: 'DELETE' }),
  batchDeleteSensitiveTerms: (ids: string[]) =>
    request<{ deleted_count: number }>('/api/governance/sensitive-terms/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),
  getSettings: () => request<SystemSettingsData>('/api/governance/settings'),
  updateSettings: (payload: Record<string, unknown>) =>
    request<SystemSettingsData>('/api/governance/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  testLLMConnection: (payload: {
    llm_api_key?: string;
    llm_base_url?: string;
    llm_main_model?: string;
    llm_verifier_model?: string;
  }) =>
    request<{
      ok: boolean;
      model: string;
      latency_ms: number;
      reply_preview: string;
      error: string;
      main_result?: {
        ok: boolean;
        model: string;
        latency_ms: number;
        reply_preview: string;
        error: string;
      };
      verifier_result?: {
        ok: boolean;
        model: string;
        latency_ms: number;
        reply_preview: string;
        error: string;
        reused_from_main?: boolean;
      };
    }>('/api/governance/settings/test-connection', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  testEmbeddingConnection: (payload: {
    embedding_provider?: string;
    embedding_base_url?: string;
    embedding_api_key?: string;
    embedding_model?: string;
  }) =>
    request<{
      ok: boolean;
      provider: string;
      model: string;
      dim: number;
      latency_ms: number;
      error: string;
      hint?: string;
    }>('/api/governance/settings/test-embedding', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  purgeExpired: () =>
    request<{ removed_files: number; cleared_vaults: number }>('/api/governance/purge-expired', {
      method: 'POST',
    }),
};
