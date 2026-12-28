from dataclasses import dataclass
import json
import re
import time
from typing import Dict, Optional, Tuple
import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import OutboundAPIAuditLog, SystemSetting


@dataclass
class LLMRuntimeConfig:
    api_key: str
    base_url: str
    main_model: str
    verifier_model: str
    fast_model: str
    timeout_seconds: int


@dataclass
class LLMResponse:
    content: str
    parsed_json: Optional[dict]
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int


def load_llm_config(db: Session) -> LLMRuntimeConfig:
    rows = {r.key: r.value for r in db.query(SystemSetting).all()}
    return LLMRuntimeConfig(
        api_key=rows.get("llm_api_key", settings.llm_api_key).strip(),
        base_url=rows.get("llm_base_url", settings.llm_base_url).strip().rstrip("/"),
        main_model=rows.get("llm_main_model", settings.llm_main_model).strip(),
        verifier_model=rows.get("llm_verifier_model", settings.llm_verifier_model).strip(),
        fast_model=rows.get("llm_fast_model", settings.llm_fast_model).strip(),
        timeout_seconds=int(rows.get("llm_timeout_seconds", str(settings.llm_timeout_seconds)) or 60),
    )


def _extract_json_block(text: str) -> Optional[dict]:
    if not text:
        return None
    cleaned = text.strip()
    # Strip markdown fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            cleaned = cleaned[brace_start : brace_end + 1]
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def call_external_llm_json(
    db: Session,
    *,
    task_id: str,
    stage: str,  # CHECKLIST | RAG_SCAN | VERIFIER | RULE_EXTRACT
    system_prompt: str,
    user_prompt: str,
    use_verifier_model: bool = False,
    use_fast_model: bool = False,
) -> LLMResponse:
    """
    Calls OpenAI-compatible Chat Completions endpoint using ONLY already-desensitized payloads,
    and unconditionally persists an OutboundAPIAuditLog entry for InfoSec auditing.
    """
    cfg = load_llm_config(db)
    if not cfg.api_key:
        raise RuntimeError("LLM_API_KEY is not configured")

    if use_verifier_model:
        model = cfg.verifier_model or cfg.main_model
    elif use_fast_model:
        model = cfg.fast_model or cfg.main_model
    else:
        model = cfg.main_model

    url = f"{cfg.base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    t0 = time.perf_counter()
    with httpx.Client(timeout=cfg.timeout_seconds) as client:
        resp = client.post(
            url,
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

    latency_ms = int((time.perf_counter() - t0) * 1000)
    content = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )
    usage = data.get("usage", {}) or {}
    prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
    completion_tokens = int(usage.get("completion_tokens", 0) or 0)

    # Mandatory InfoSec outbound payload audit log
    audit_log = OutboundAPIAuditLog(
        task_id=task_id,
        provider_model=model,
        stage=stage,
        sent_desensitized_payload=user_prompt,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
    )
    db.add(audit_log)
    db.commit()

    return LLMResponse(
        content=content,
        parsed_json=_extract_json_block(content),
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
    )
