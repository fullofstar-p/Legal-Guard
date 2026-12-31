from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class EntityItem(BaseModel):
    id: str
    original: str
    placeholder: str
    entity_type: str
    category_label: str
    count: int
    enabled: bool = True
    source: str = "AUTO"


class UpdateEntitiesRequest(BaseModel):
    entities: List[EntityItem] = Field(default_factory=list)
    add_term: Optional[str] = None
    add_placeholder: Optional[str] = None
    add_entity_type: str = "CUSTOM"
    add_to_global_dict: bool = False
    whitelist_term: Optional[str] = None


class FindingReviewUpdate(BaseModel):
    human_review_status: Optional[str] = None  # ACCEPTED | OVERRIDDEN | FALSE_POSITIVE | PENDING
    human_override_status: Optional[str] = None  # COMPLIANT | NON_COMPLIANT | MISSING | UNCERTAIN
    human_notes: Optional[str] = None
    save_as_exception: bool = False
    suggestion: Optional[str] = None


class ReAuditRequest(BaseModel):
    rule_set_ids: Optional[List[str]] = None


class DocTypeCreate(BaseModel):
    code: str
    name: str
    description: str = ""
    sort_order: int = 0


class DocTypeUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None


class RuleSetCreate(BaseModel):
    name: str
    description: str = ""
    doc_type: str = "PURCHASE"
    party_stance: str = "PARTY_A"
    version: str = "v1.0"


class RuleSetUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    doc_type: Optional[str] = None
    party_stance: Optional[str] = None
    version: Optional[str] = None
    is_active: Optional[bool] = None


class RuleCreate(BaseModel):
    rule_code: str
    title: str
    category: str = "通用条款"
    check_type: str = "SEMANTIC_RISK"  # MANDATORY_PRESENCE | THRESHOLD_CHECK | SEMANTIC_RISK
    default_severity: str = "MEDIUM"
    standard_desc: str
    redline_desc: str
    legal_source: str = ""
    source_type: str = ""
    owner_department: str = ""
    keywords: List[str] = Field(default_factory=list)
    threshold_config: Dict[str, Any] = Field(default_factory=dict)
    status: str = "PUBLISHED"


class RuleUpdate(BaseModel):
    rule_code: Optional[str] = None
    title: Optional[str] = None
    category: Optional[str] = None
    check_type: Optional[str] = None
    default_severity: Optional[str] = None
    standard_desc: Optional[str] = None
    redline_desc: Optional[str] = None
    legal_source: Optional[str] = None
    source_type: Optional[str] = None
    owner_department: Optional[str] = None
    keywords: Optional[List[str]] = None
    threshold_config: Optional[Dict[str, Any]] = None
    status: Optional[str] = None


class KBSearchRequest(BaseModel):
    query: str
    top_k: int = 5


class KBChunkUpdate(BaseModel):
    section_title: Optional[str] = None
    content: Optional[str] = None


class ExtractRulesRequest(BaseModel):
    rule_set_id: str
    max_rules: int = 12


class BatchPublishRulesRequest(BaseModel):
    rule_ids: Optional[List[str]] = None  # None -> publish all DRAFT rules in the rule set


class BatchDeleteRequest(BaseModel):
    ids: List[str] = Field(default_factory=list)


class SensitiveTermCreate(BaseModel):
    term: str
    entity_type: str = "CUSTOM"
    is_whitelist: bool = False


class SystemSettingsUpdate(BaseModel):
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_main_model: Optional[str] = None
    llm_verifier_model: Optional[str] = None
    llm_fast_model: Optional[str] = None
    llm_max_concurrency: Optional[int] = None
    llm_timeout_seconds: Optional[int] = None
    audit_speed_mode: Optional[str] = None  # FAST | BALANCED | THOROUGH
    file_retention_days: Optional[int] = None
    auto_purge_enabled: Optional[bool] = None
    embedding_provider: Optional[str] = None  # LOCAL_HASH | OLLAMA | OPENAI_COMPAT
    embedding_base_url: Optional[str] = None
    embedding_api_key: Optional[str] = None
    embedding_model: Optional[str] = None


class LLMConnectionTestRequest(BaseModel):
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_main_model: Optional[str] = None
    llm_verifier_model: Optional[str] = None


class EmbeddingTestRequest(BaseModel):
    embedding_provider: Optional[str] = None
    embedding_base_url: Optional[str] = None
    embedding_api_key: Optional[str] = None
    embedding_model: Optional[str] = None


class XlsxImportCommitRequest(BaseModel):
    temp_file_id: str
    mode: str = "PER_SHEET"  # PER_SHEET | MERGE
    selected_sheets: List[str] = Field(default_factory=list)
    target_rule_set_id: Optional[str] = None
    doc_type: str = "PURCHASE"
    party_stance: str = "NEUTRAL"
    column_mapping: Dict[str, Optional[int]] = Field(default_factory=dict)
    also_index_to_rag: bool = True


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class AdminResetPasswordRequest(BaseModel):
    new_password: str
    must_change_password: bool = True


class UserCreateRequest(BaseModel):
    username: str
    display_name: str
    role: str = "BUSINESS"  # Any Role.code in roles table
    department: str = ""
    department_id: Optional[str] = None
    password: str = "LegalGuard@123"
    must_change_password: bool = True


class UserUpdateRequest(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = None
    department: Optional[str] = None
    department_id: Optional[str] = None
    is_active: Optional[bool] = None


class RoleCreateRequest(BaseModel):
    code: str
    name: str
    description: str = ""
    permissions: List[str] = Field(default_factory=list)
    data_scope: str = "OWN"  # ALL | DEPARTMENT | OWN


class RoleUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    permissions: Optional[List[str]] = None
    data_scope: Optional[str] = None


class DepartmentCreateRequest(BaseModel):
    code: str
    name: str
    parent_id: Optional[str] = None
    manager_name: str = ""
    description: str = ""
    sort_order: int = 0
    is_active: bool = True


class DepartmentUpdateRequest(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    parent_id: Optional[str] = None
    manager_name: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
