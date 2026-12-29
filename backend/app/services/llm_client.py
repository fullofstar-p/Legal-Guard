from dataclasses import dataclass
import json
import re
import time
from typing import Optional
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
    max_concurrency: int


@dataclass
class LLMResponse:
    content: str
    parsed_json: Optional[dict]
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    stage: str
    sent_payload: str


_RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


def load_llm_config(db: Session) -> LLMRuntimeConfig:
    rows = {r.key: r.value for r in db.query(SystemSetting).all()}
    return LLMRuntimeConfig(
        api_key=rows.get("llm_api_key", settings.llm_api_key).strip(),
        base_url=rows.get("llm_base_url", settings.llm_base_url).strip().rstrip("/"),
        main_model=rows.get("llm_main_model", settings.llm_main_model).strip(),
        verifier_model=rows.get("llm_verifier_model", settings.llm_verifier_model).strip(),
        fast_model=rows.get("llm_fast_model", settings.llm_fast_model).strip(),
        timeout_seconds=int(rows.get("llm_timeout_seconds", str(settings.llm_timeout_seconds)) or 60),
        max_concurrency=max(1, min(8, int(rows.get("llm_max_concurrency", str(settings.llm_max_concurrency)) or 4))),
    )


def _extract_json_block(text: str) -> Optional[dict]:
    if not text:
        return None
    cleaned = text.strip()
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


def invoke_llm_http(
    cfg: LLMRuntimeConfig,
    *,
    stage: str,  # CHECKLIST | RAG_SCAN | VERIFIER | RULE_EXTRACT
    system_prompt: str,
    user_prompt: str,
    use_verifier_model: bool = False,
    use_fast_model: bool = False,
    max_retries: int = 3,
) -> LLMResponse:
    """
    Thread-safe pure HTTP LLM invocation with exponential backoff retries on 429/5xx/timeouts.
    Does NOT touch SQLAlchemy sessions, making it 100% safe inside ThreadPoolExecutor workers.
    """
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

    last_exc: Optional[Exception] = None
    data = None
    t0 = time.perf_counter()

    for attempt in range(max_retries):
        try:
            with httpx.Client(timeout=cfg.timeout_seconds) as client:
                resp = client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {cfg.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < max_retries - 1:
                    time.sleep(1.2 * (2 ** attempt))
                    continue
                resp.raise_for_status()
                data = resp.json()
                break
        except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
            last_exc = exc
            if attempt < max_retries - 1:
                time.sleep(1.2 * (2 ** attempt))
                continue
            raise
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            if exc.response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_retries - 1:
                time.sleep(1.2 * (2 ** attempt))
                continue
            raise

    if data is None:
        raise RuntimeError(f"外部大模型调用失败: {last_exc}")

    latency_ms = int((time.perf_counter() - t0) * 1000)
    content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
    usage = data.get("usage", {}) or {}
    prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
    completion_tokens = int(usage.get("completion_tokens", 0) or 0)

    return LLMResponse(
        content=content,
        parsed_json=_extract_json_block(content),
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
        stage=stage,
        sent_payload=user_prompt,
    )


def persist_outbound_log(db: Session, task_id: str, resp: LLMResponse):
    """Persist InfoSec outbound payload audit log on the main DB session thread."""
    db.add(
        OutboundAPIAuditLog(
            task_id=task_id,
            provider_model=resp.model,
            stage=resp.stage,
            sent_desensitized_payload=resp.sent_payload,
            prompt_tokens=resp.prompt_tokens,
            completion_tokens=resp.completion_tokens,
            latency_ms=resp.latency_ms,
        )
    )


def call_external_llm_json(
    db: Session,
    *,
    task_id: str,
    stage: str,
    system_prompt: str,
    user_prompt: str,
    use_verifier_model: bool = False,
    use_fast_model: bool = False,
) -> LLMResponse:
    cfg = load_llm_config(db)
    resp = invoke_llm_http(
        cfg,
        stage=stage,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        use_verifier_model=use_verifier_model,
        use_fast_model=use_fast_model,
    )
    persist_outbound_log(db, task_id, resp)
    db.commit()
    return resp
