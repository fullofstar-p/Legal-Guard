from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import threading
import time
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.auth import (
    extract_client_ip,
    get_current_user,
    record_security_event,
    serialize_user,
)
from app.config import settings
from app.database import get_db
from app.models import User
from app.schemas import ChangePasswordRequest, LoginRequest
from app.security import (
    create_access_token,
    hash_password,
    validate_password_policy,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication & Session"])

_IP_FAIL_LOCK = threading.Lock()
_IP_FAIL_TIMESTAMPS: dict[str, deque[float]] = defaultdict(deque)


def _prune_ip_window(ip: str, now_mono: float, window_sec: int) -> deque[float]:
    dq = _IP_FAIL_TIMESTAMPS[ip]
    cutoff = now_mono - max(1, window_sec)
    while dq and dq[0] < cutoff:
        dq.popleft()
    return dq


def _is_ip_rate_limited(ip: str) -> tuple[bool, int]:
    max_attempts = max(1, int(settings.auth_ip_rate_limit_max or 20))
    window_sec = max(1, int(settings.auth_ip_rate_limit_window_seconds or 60))
    now_mono = time.monotonic()
    with _IP_FAIL_LOCK:
        dq = _prune_ip_window(ip, now_mono, window_sec)
        if len(dq) >= max_attempts:
            retry_after = max(1, int(window_sec - (now_mono - dq[0])) + 1)
            return True, retry_after
    return False, 0


def _record_ip_failure(ip: str) -> None:
    window_sec = max(1, int(settings.auth_ip_rate_limit_window_seconds or 60))
    now_mono = time.monotonic()
    with _IP_FAIL_LOCK:
        dq = _prune_ip_window(ip, now_mono, window_sec)
        dq.append(now_mono)


def reset_ip_rate_limiter() -> None:
    with _IP_FAIL_LOCK:
        _IP_FAIL_TIMESTAMPS.clear()


def _set_auth_cookie(response: Response, token: str, max_age_sec: int):
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=max_age_sec,
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )


@router.post("/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    uname = (body.username or "").strip().lower()
    ip = extract_client_ip(request)

    limited, retry_after = _is_ip_rate_limited(ip)
    if limited:
        record_security_event(
            db,
            actor_username=uname or "anonymous",
            action="LOGIN_RATE_LIMITED",
            target=uname,
            detail=f"触发同 IP 防撞库限流（约 {retry_after} 秒后重试）",
            ip_address=ip,
            success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"当前 IP 登录失败过于频繁，请在约 {retry_after} 秒后重试",
        )

    user = db.query(User).filter(User.username == uname).first()

    if not user:
        _record_ip_failure(ip)
        record_security_event(
            db,
            actor_username=uname or "anonymous",
            action="LOGIN_FAILED",
            target=uname,
            detail="账号不存在",
            ip_address=ip,
            success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号或密码错误",
        )

    if not user.is_active:
        record_security_event(
            db,
            actor_username=user.username,
            actor_role=user.role,
            action="LOGIN_BLOCKED",
            target=user.username,
            detail="账号已停用",
            ip_address=ip,
            success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="该账号已被管理员停用，请联系系统管理员",
        )

    now = datetime.now(timezone.utc)
    if user.locked_until:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            remain_min = max(1, int((locked_until - now).total_seconds() // 60) + 1)
            record_security_event(
                db,
                actor_username=user.username,
                actor_role=user.role,
                action="LOGIN_LOCKED",
                target=user.username,
                detail=f"连续输错密码，锁定剩余约 {remain_min} 分钟",
                ip_address=ip,
                success=False,
            )
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"连续登录失败次数过多，账号已临时锁定（约 {remain_min} 分钟后自动解锁，或联系管理员重置）",
            )

    if not verify_password(body.password, user.password_hash):
        _record_ip_failure(ip)
        user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
        lock_note = ""
        if user.failed_login_attempts >= settings.auth_max_failed_attempts:
            user.locked_until = now + timedelta(minutes=settings.auth_lockout_minutes)
            lock_note = f"，已触发 {settings.auth_lockout_minutes} 分钟防爆破锁定"
        db.commit()
        record_security_event(
            db,
            actor_username=user.username,
            actor_role=user.role,
            action="LOGIN_FAILED",
            target=user.username,
            detail=f"密码错误（连续第 {user.failed_login_attempts} 次{lock_note}）",
            ip_address=ip,
            success=False,
        )
        if lock_note:
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"密码错误已达 {settings.auth_max_failed_attempts} 次，账号已锁定 {settings.auth_lockout_minutes} 分钟",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号或密码错误",
        )

    # Login succeeded — clear failure counter & issue fresh JWT + HttpOnly cookie
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    db.commit()

    token, expires_in = create_access_token(
        user_id=user.id,
        username=user.username,
        role=user.role,
        token_version=user.token_version or 1,
    )
    _set_auth_cookie(response, token, expires_in)
    record_security_event(
        db,
        actor_username=user.username,
        actor_role=user.role,
        action="LOGIN_SUCCESS",
        target=user.username,
        detail="密码认证通过，签发会话令牌",
        ip_address=ip,
        success=True,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": serialize_user(user, db),
    }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Bump token_version to immediately revoke the current JWT everywhere
    user.token_version = int(user.token_version or 1) + 1
    db.commit()
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    record_security_event(
        db,
        actor_username=user.username,
        actor_role=user.role,
        action="LOGOUT",
        target=user.username,
        detail="主动退出登录并吊销当前会话令牌",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {"ok": True}


@router.get("/me")
def get_me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return serialize_user(user, db)


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="当前原密码输入不正确")
    err = validate_password_policy(body.new_password)
    if err:
        raise HTTPException(status_code=400, detail=err)
    if body.new_password == body.current_password:
        raise HTTPException(status_code=400, detail="新密码不能与原密码相同")

    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.token_version = int(user.token_version or 1) + 1
    db.commit()

    # Re-issue a fresh token for the current session while invalidating all old sessions
    token, expires_in = create_access_token(
        user_id=user.id,
        username=user.username,
        role=user.role,
        token_version=user.token_version,
    )
    _set_auth_cookie(response, token, expires_in)
    record_security_event(
        db,
        actor_username=user.username,
        actor_role=user.role,
        action="PASSWORD_CHANGED",
        target=user.username,
        detail="用户自助修改密码，历史会话已全部失效",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {
        "ok": True,
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": serialize_user(user, db),
    }
