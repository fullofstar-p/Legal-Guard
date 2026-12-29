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
    add_entity_type: str = "CUSTOM"
    add_to_global_dict: bool = False
    whitelist_term: Optional[str] = None


class FromSampleRequest(BaseModel):
    sample_key: str  # "purchase_contract" | "tech_proposal"
    rule_set_id: Optional[str] = None
    amount_strategy: str = "RANGE"


class FindingReviewUpdate(BaseModel):
    human_review_status: str  # ACCEPTED | OVERRIDDEN | FALSE_POSITIVE | PENDING
    human_override_status: Optional[str] = None  # COMPLIANT | NON_COMPLIANT | MISSING | UNCERTAIN
    human_notes: str = ""
    save_as_exception: bool = False


class RuleSetCreate(BaseModel):
    name: str
    description: str = ""
    doc_type: str = "PURCHASE"
    party_stance: str = "PARTY_A"
    version: str = "v1.0"


class RuleCreate(BaseModel):
    rule_code: str
    title: str
    category: str = "通用条款"
    check_type: str = "SEMANTIC_RISK"  # MANDATORY_PRESENCE | THRESHOLD_CHECK | SEMANTIC_RISK
    default_severity: str = "MEDIUM"
    standard_desc: str
    redline_desc: str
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
    file_retention_days: Optional[int] = None
    auto_purge_enabled: Optional[bool] = None


class LLMConnectionTestRequest(BaseModel):
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_main_model: Optional[str] = None


class UserCreateRequest(BaseModel):
    username: str
    display_name: str
    role: str = "BUSINESS"  # ADMIN | LEGAL | BUSINESS
    department: str = "业务部门"


class UserUpdateRequest(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = None
    department: Optional[str] = None
