import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Department(Base):
    __tablename__ = "departments"

    id = Column(String(36), primary_key=True, default=_uuid)
    code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(100), unique=True, nullable=False)
    parent_id = Column(String(36), ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    manager_name = Column(String(80), default="")
    description = Column(Text, default="")
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow)


class Role(Base):
    __tablename__ = "roles"

    id = Column(String(36), primary_key=True, default=_uuid)
    code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(80), nullable=False)
    description = Column(Text, default="")
    permissions_json = Column(Text, nullable=False, default="[]")
    data_scope = Column(String(20), nullable=False, default="OWN")  # ALL | DEPARTMENT | OWN
    is_system = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=_utcnow)


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=_uuid)
    username = Column(String(64), unique=True, nullable=False, index=True)
    display_name = Column(String(100), nullable=False)
    role = Column(String(40), nullable=False, default="LEGAL")  # References Role.code
    department = Column(String(100), nullable=False, default="法务合规部")
    department_id = Column(String(36), ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    password_hash = Column(String(255), nullable=False, default="")
    is_active = Column(Boolean, nullable=False, default=True)
    must_change_password = Column(Boolean, nullable=False, default=False)
    token_version = Column(Integer, nullable=False, default=1)
    failed_login_attempts = Column(Integer, nullable=False, default=0)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow)


class SecurityAuditLog(Base):
    __tablename__ = "security_audit_logs"

    id = Column(String(36), primary_key=True, default=_uuid)
    actor_username = Column(String(64), nullable=False, index=True)
    actor_role = Column(String(20), nullable=False, default="")
    action = Column(String(64), nullable=False, index=True)
    target = Column(String(160), default="")
    detail = Column(Text, default="")
    ip_address = Column(String(64), default="")
    success = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, index=True)


class DocumentType(Base):
    __tablename__ = "document_types"

    id = Column(String(36), primary_key=True, default=_uuid)
    code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(80), unique=True, nullable=False)
    description = Column(Text, default="")
    sort_order = Column(Integer, nullable=False, default=0)
    is_system = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=_utcnow)


class RuleSet(Base):
    __tablename__ = "rule_sets"

    id = Column(String(36), primary_key=True, default=_uuid)
    name = Column(String(150), nullable=False)
    description = Column(Text, default="")
    doc_type = Column(String(40), nullable=False)  # PURCHASE | SALES | NDA | PROPOSAL | BIDDING
    party_stance = Column(String(20), nullable=False)  # PARTY_A | PARTY_B | NEUTRAL
    version = Column(String(20), nullable=False, default="v1.0")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    rules = relationship("ComplianceRule", back_populates="rule_set", cascade="all, delete-orphan")


class ComplianceRule(Base):
    __tablename__ = "compliance_rules"

    id = Column(String(36), primary_key=True, default=_uuid)
    rule_set_id = Column(String(36), ForeignKey("rule_sets.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_code = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    category = Column(String(80), nullable=False, default="通用条款")
    check_type = Column(String(30), nullable=False, default="SEMANTIC_RISK")
    # MANDATORY_PRESENCE | THRESHOLD_CHECK | SEMANTIC_RISK
    default_severity = Column(String(20), nullable=False, default="MEDIUM")  # HIGH | MEDIUM | LOW
    standard_desc = Column(Text, nullable=False)
    redline_desc = Column(Text, nullable=False)
    keywords_json = Column(Text, default="[]")  # JSON list of retrieval keywords
    threshold_config_json = Column(Text, default="{}")  # Optional structured threshold hint
    source_chunk_ids_json = Column(Text, default="[]")  # Linked KBChunk IDs
    legal_source = Column(Text, default="")  # 义务溯源 / 法规制度依据
    source_type = Column(String(80), default="")  # 溯源类型（外部法规/内部制度等）
    owner_department = Column(String(100), default="")  # 归口部门
    embedding_json = Column(Text, default="[]")  # Real semantic embedding vector for large-scale rule routing
    status = Column(String(20), nullable=False, default="PUBLISHED")  # DRAFT | PUBLISHED
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    rule_set = relationship("RuleSet", back_populates="rules")
    feedback_examples = relationship(
        "RuleFeedbackExample", back_populates="rule", cascade="all, delete-orphan"
    )


class RuleFeedbackExample(Base):
    __tablename__ = "rule_feedback_examples"

    id = Column(String(36), primary_key=True, default=_uuid)
    rule_id = Column(String(36), ForeignKey("compliance_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    quoted_text = Column(Text, nullable=False)
    reason = Column(Text, nullable=False)
    example_type = Column(String(30), default="FALSE_POSITIVE_EXCEPTION")
    created_by = Column(String(100), default="法务审核员")
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    rule = relationship("ComplianceRule", back_populates="feedback_examples")


class KBDocument(Base):
    __tablename__ = "kb_documents"

    id = Column(String(36), primary_key=True, default=_uuid)
    title = Column(String(200), nullable=False)
    doc_type = Column(String(40), nullable=False, default="GENERAL")
    source_filename = Column(String(255), nullable=False)
    chunk_count = Column(Integer, default=0)
    uploaded_by = Column(String(100), default="法务审核员")
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    chunks = relationship("KBChunk", back_populates="kb_document", cascade="all, delete-orphan")


class KBChunk(Base):
    __tablename__ = "kb_chunks"

    id = Column(String(36), primary_key=True, default=_uuid)
    kb_document_id = Column(String(36), ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    chunk_index = Column(Integer, nullable=False)
    section_title = Column(String(255), default="")
    content = Column(Text, nullable=False)
    embedding_json = Column(Text, default="[]")  # Local dense vector JSON (compatible with SQLite & PG)
    metadata_json = Column(Text, default="{}")
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    kb_document = relationship("KBDocument", back_populates="chunks")


class CustomSensitiveTerm(Base):
    __tablename__ = "custom_sensitive_terms"

    id = Column(String(36), primary_key=True, default=_uuid)
    term = Column(String(200), unique=True, nullable=False, index=True)
    entity_type = Column(String(40), nullable=False, default="CUSTOM")
    # ORG | PERSON | PROJECT | ACCOUNT | CUSTOM
    is_whitelist = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=_utcnow)


class AuditTask(Base):
    __tablename__ = "audit_tasks"

    id = Column(String(36), primary_key=True, default=_uuid)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    rule_set_id = Column(String(36), ForeignKey("rule_sets.id"), nullable=False)
    rule_set_ids_json = Column(Text, default="[]")  # Supports multi-domain audit across multiple RuleSets
    file_name = Column(String(255), nullable=False)
    file_ext = Column(String(20), nullable=False)
    file_path = Column(String(500), nullable=False)
    doc_type = Column(String(40), nullable=False)
    party_stance = Column(String(20), nullable=False)
    amount_strategy = Column(String(20), nullable=False, default="RANGE")  # RANGE | STRICT | KEEP
    status = Column(String(30), nullable=False, default="PARSING")
    # PARSING | AWAITING_CONFIRM | AUDITING | COMPLETED | FAILED
    progress_pct = Column(Integer, default=0)
    progress_message = Column(String(255), default="正在解析文档...")
    error_message = Column(Text, default="")
    has_tracked_changes = Column(Boolean, default=False)
    used_demo_mode = Column(Boolean, default=False)
    file_expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    blocks = relationship(
        "DocumentBlock",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="DocumentBlock.order_index",
    )
    vault = relationship(
        "DesensitizationVault",
        back_populates="task",
        uselist=False,
        cascade="all, delete-orphan",
    )
    findings = relationship("AuditFinding", back_populates="task", cascade="all, delete-orphan")
    outbound_logs = relationship("OutboundAPIAuditLog", back_populates="task", cascade="all, delete-orphan")


class DocumentBlock(Base):
    __tablename__ = "document_blocks"

    id = Column(String(36), primary_key=True, default=_uuid)
    task_id = Column(String(36), ForeignKey("audit_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    order_index = Column(Integer, nullable=False)
    block_type = Column(String(20), nullable=False, default="paragraph")  # heading | paragraph | table
    section_path = Column(String(300), default="")
    page_num = Column(Integer, default=1)
    xml_xpath = Column(String(255), default="")  # e.g. "p:12" or "tbl:1" for native docx comment anchor
    raw_text = Column(Text, nullable=False)
    desensitized_text = Column(Text, nullable=False, default="")

    task = relationship("AuditTask", back_populates="blocks")


class DesensitizationVault(Base):
    __tablename__ = "desensitization_vaults"

    id = Column(String(36), primary_key=True, default=_uuid)
    task_id = Column(String(36), ForeignKey("audit_tasks.id", ondelete="CASCADE"), unique=True, nullable=False)
    encrypted_mapping = Column(LargeBinary, nullable=False)
    entities_json = Column(Text, nullable=False, default="[]")  # Active/inactive entity metadata for UI
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    confirmed_by = Column(String(100), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    task = relationship("AuditTask", back_populates="vault")


class OutboundAPIAuditLog(Base):
    __tablename__ = "outbound_api_audit_logs"

    id = Column(String(36), primary_key=True, default=_uuid)
    task_id = Column(String(36), ForeignKey("audit_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_model = Column(String(120), nullable=False)
    stage = Column(String(40), nullable=False)  # CHECKLIST | RAG_SCAN | VERIFIER
    sent_desensitized_payload = Column(Text, nullable=False)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    latency_ms = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    task = relationship("AuditTask", back_populates="outbound_logs")


class AuditFinding(Base):
    __tablename__ = "audit_findings"

    id = Column(String(36), primary_key=True, default=_uuid)
    task_id = Column(String(36), ForeignKey("audit_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id = Column(String(36), ForeignKey("compliance_rules.id", ondelete="SET NULL"), nullable=True)
    block_id = Column(String(36), ForeignKey("document_blocks.id", ondelete="SET NULL"), nullable=True)
    engine_source = Column(String(20), nullable=False, default="CHECKLIST")  # CHECKLIST | RAG_SCAN
    rule_code = Column(String(50), default="")
    rule_title = Column(String(200), nullable=False)
    status = Column(String(20), nullable=False)  # COMPLIANT | NON_COMPLIANT | MISSING | UNCERTAIN
    severity = Column(String(20), nullable=False, default="MEDIUM")  # HIGH | MEDIUM | LOW
    confidence_score = Column(Float, nullable=False, default=0.5)
    confidence_level = Column(String(10), nullable=False, default="MEDIUM")  # HIGH | MEDIUM | LOW
    confidence_breakdown_json = Column(Text, nullable=False, default="{}")
    quoted_text = Column(Text, default="")  # Stored desensitized; restored dynamically for display/export
    analysis = Column(Text, nullable=False, default="")
    suggestion = Column(Text, default="")
    verifier_verdict = Column(String(30), default="SKIPPED")  # AGREED | PARTIAL | OVERTURNED | SKIPPED
    verifier_notes = Column(Text, default="")
    source_citation = Column(Text, default="")
    owner_department = Column(String(100), default="")
    human_review_status = Column(String(20), nullable=False, default="PENDING")
    # PENDING | ACCEPTED | OVERRIDDEN | FALSE_POSITIVE
    human_override_status = Column(String(20), nullable=True)
    human_notes = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    task = relationship("AuditTask", back_populates="findings")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False, default="")
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
