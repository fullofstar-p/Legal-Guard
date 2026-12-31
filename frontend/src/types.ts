export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface UserInfo {
  id: string;
  username: string;
  display_name: string;
  role: string;
  role_name?: string;
  department: string;
  department_id?: string | null;
  data_scope?: 'ALL' | 'DEPARTMENT' | 'OWN';
  is_active?: boolean;
  must_change_password?: boolean;
  last_login_at?: string | null;
  created_at?: string | null;
  permissions?: string[];
}

export interface PermissionGroup {
  group: string;
  items: Array<{
    code: string;
    label: string;
    desc: string;
  }>;
}

export interface RoleItem {
  id: string;
  code: string;
  name: string;
  description: string;
  permissions: string[];
  data_scope: 'ALL' | 'DEPARTMENT' | 'OWN';
  is_system: boolean;
  user_count: number;
  created_at: string | null;
}

export interface DepartmentItem {
  id: string;
  code: string;
  name: string;
  parent_id: string | null;
  parent_name: string;
  manager_name: string;
  description: string;
  sort_order: number;
  is_active: boolean;
  user_count: number;
  child_count: number;
  created_at: string | null;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserInfo;
}

export interface SecurityAuditLogItem {
  id: string;
  actor_username: string;
  actor_role: string;
  action: string;
  target: string;
  detail: string;
  ip_address: string;
  success: boolean;
  created_at: string | null;
}

export interface DocTypeItem {
  id: string;
  code: string;
  name: string;
  description: string;
  sort_order: number;
  is_system: boolean;
  rule_set_count: number;
  task_count: number;
  created_at: string | null;
}

export interface RuleSet {
  id: string;
  name: string;
  description: string;
  doc_type: string;
  party_stance: string;
  version: string;
  is_active: boolean;
  rule_count: number;
  published_count: number;
  draft_count?: number;
}

export interface ComplianceRule {
  id: string;
  rule_set_id: string;
  rule_code: string;
  title: string;
  category: string;
  check_type: 'MANDATORY_PRESENCE' | 'THRESHOLD_CHECK' | 'SEMANTIC_RISK';
  default_severity: 'HIGH' | 'MEDIUM' | 'LOW';
  standard_desc: string;
  redline_desc: string;
  legal_source?: string;
  source_type?: string;
  owner_department?: string;
  keywords: string[];
  threshold_config: Record<string, unknown>;
  source_chunk_count: number;
  exception_count: number;
  status: 'DRAFT' | 'PUBLISHED';
}

export interface DashboardData {
  user: UserInfo;
  kpi: {
    total_docs: number;
    high_risk_intercepted: number;
    avg_seconds: number;
    published_rules: number;
  };
  llm_mode: 'LIVE' | 'DEMO';
  llm_main_model: string;
  embedding_provider?: 'LOCAL_HASH' | 'OLLAMA' | 'OPENAI_COMPAT';
  embedding_model?: string;
  ocr_capabilities?: {
    rapidocr_available: boolean;
    pymupdf_available: boolean;
    scanned_pdf_ready: boolean;
    engine_label: string;
  };
}

export interface TaskRuleSetRef {
  id: string;
  name: string;
  doc_type: string;
  party_stance: string;
}

export interface TaskListItem {
  id: string;
  file_name: string;
  file_ext: string;
  doc_type: string;
  party_stance: string;
  rule_set_ids?: string[];
  rule_sets?: TaskRuleSetRef[];
  amount_strategy: string;
  status: 'PARSING' | 'AWAITING_CONFIRM' | 'AUDITING' | 'COMPLETED' | 'FAILED';
  progress_pct: number;
  progress_message: string;
  used_demo_mode: boolean;
  has_tracked_changes: boolean;
  created_at: string | null;
  completed_at: string | null;
  summary: {
    non_compliant: number;
    missing: number;
    uncertain: number;
    compliant: number;
  };
}

export interface DetectedEntity {
  id: string;
  original: string;
  placeholder: string;
  entity_type: string;
  category_label: string;
  count: number;
  enabled: boolean;
  source: string;
}

export interface DesensitizationPreview {
  task: {
    id: string;
    file_name: string;
    doc_type: string;
    party_stance: string;
    amount_strategy: string;
    status: string;
    has_tracked_changes: boolean;
    confirmed_at: string | null;
  };
  entities: DetectedEntity[];
  blocks: Array<{
    id: string;
    order_index: number;
    block_type: 'heading' | 'paragraph' | 'table' | 'header' | 'footer';
    section_path: string;
    page_num: number;
    raw_text: string;
    desensitized_text: string;
  }>;
}

export interface ConfidenceBreakdown {
  grounding_score: number;
  grounding_label: string;
  rule_clarity_score: number;
  rule_clarity_label: string;
  consistency_score: number;
  consistency_label: string;
  llm_rubric_score: number;
  llm_rubric_label: string;
  hallucination_breaker_triggered: boolean;
  summary_tags: string[];
}

export interface AuditFinding {
  id: string;
  rule_id: string | null;
  block_id: string | null;
  engine_source: 'CHECKLIST' | 'RAG_SCAN';
  rule_code: string;
  rule_title: string;
  status: 'COMPLIANT' | 'NON_COMPLIANT' | 'MISSING' | 'UNCERTAIN';
  effective_status: 'COMPLIANT' | 'NON_COMPLIANT' | 'MISSING' | 'UNCERTAIN';
  severity: 'HIGH' | 'MEDIUM' | 'LOW';
  confidence_score: number;
  confidence_pct: number;
  confidence_level: 'HIGH' | 'MEDIUM' | 'LOW';
  confidence_breakdown: ConfidenceBreakdown;
  quoted_text: string;
  analysis: string;
  suggestion: string;
  verifier_verdict: 'AGREED' | 'PARTIAL' | 'OVERTURNED' | 'SKIPPED';
  verifier_notes: string;
  source_citation: string;
  owner_department?: string;
  human_review_status: 'PENDING' | 'ACCEPTED' | 'OVERRIDDEN' | 'FALSE_POSITIVE';
  human_override_status: string | null;
  human_notes: string;
}

export interface ReviewWorkspaceData {
  task: {
    id: string;
    file_name: string;
    file_ext: string;
    doc_type: string;
    party_stance: string;
    rule_set_ids?: string[];
    rule_sets?: TaskRuleSetRef[];
    status: string;
    used_demo_mode: boolean;
    has_tracked_changes: boolean;
    can_export_annotated_docx: boolean;
    completed_at: string | null;
  };
  counts: {
    total: number;
    compliant: number;
    non_compliant: number;
    missing: number;
    uncertain: number;
    focus_high_or_low_conf: number;
  };
  blocks: Array<{
    id: string;
    order_index: number;
    block_type: 'heading' | 'paragraph' | 'table' | 'header' | 'footer';
    section_path: string;
    page_num: number;
    text: string;
  }>;
  findings: AuditFinding[];
}

export interface KBDocumentItem {
  id: string;
  title: string;
  doc_type: string;
  source_filename: string;
  chunk_count: number;
  uploaded_by: string;
  created_at: string | null;
  chunks: Array<{
    id: string;
    chunk_index: number;
    section_title: string;
    content: string;
    char_count: number;
    embedding_dim: number;
  }>;
}

export interface KBChunkNeighbor {
  id: string;
  chunk_index: number;
  section_title: string;
  snippet: string;
}

export interface KBChunkDetail {
  id: string;
  kb_document_id: string;
  document_title: string;
  source_filename: string;
  doc_type: string;
  uploaded_by: string;
  chunk_index: number;
  position_1based: number;
  total_chunks: number;
  section_title: string;
  content: string;
  char_count: number;
  embedding_dim: number;
  embedding_norm: number;
  embedding_preview: number[];
  top_tokens: string[];
  created_at: string | null;
  prev_chunk: KBChunkNeighbor | null;
  next_chunk: KBChunkNeighbor | null;
  linked_rules: Array<{
    id: string;
    rule_code: string;
    title: string;
    default_severity: string;
  }>;
}

export interface OutboundLogItem {
  id: string;
  task_id: string;
  file_name: string;
  provider_model: string;
  stage: string;
  sent_desensitized_payload: string;
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number;
  created_at: string | null;
}

export interface SystemSettingsData {
  has_api_key: boolean;
  llm_api_key_masked: string;
  llm_base_url: string;
  llm_main_model: string;
  llm_verifier_model: string;
  llm_fast_model: string;
  llm_max_concurrency?: number;
  llm_timeout_seconds?: number;
  audit_speed_mode?: 'FAST' | 'BALANCED' | 'THOROUGH';
  file_retention_days: number;
  auto_purge_enabled: boolean;
  last_purge_at: string | null;
  last_purge_summary: string;
  ocr_capabilities?: {
    rapidocr_available: boolean;
    pymupdf_available: boolean;
    scanned_pdf_ready: boolean;
    engine_label: string;
  };
  embedding_provider?: 'LOCAL_HASH' | 'OLLAMA' | 'OPENAI_COMPAT';
  embedding_base_url?: string;
  embedding_model?: string;
  has_embedding_api_key?: boolean;
  embedding_api_key_masked?: string;
  embedding_presets?: Array<{
    name: string;
    provider: 'LOCAL_HASH' | 'OLLAMA' | 'OPENAI_COMPAT';
    base_url: string;
    model: string;
  }>;
  presets: Array<{
    name: string;
    base_url: string;
    main_model: string;
    verifier_model: string;
    fast_model: string;
  }>;
}

export interface XlsxSheetPreview {
  name: string;
  row_count: number;
  headers: string[];
  suggested_mapping: Record<string, number | null>;
  preview_rows: string[][];
}

export interface XlsxPreviewResponse {
  temp_file_id: string;
  file_name: string;
  sheet_count: number;
  total_rows: number;
  default_headers: string[];
  suggested_mapping: Record<string, number | null>;
  sheets: XlsxSheetPreview[];
}
