from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timedelta, timezone
import io
import json
import re
import time
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.auth import (
    ALL_PERMISSION_CODES,
    PERMISSION_CATALOG,
    extract_client_ip,
    record_security_event,
    require_permission,
    serialize_user,
)
from app.config import settings
from app.database import get_db
from app.pagination import paginate_query
from app.models import (
    AuditTask,
    CustomSensitiveTerm,
    Department,
    OutboundAPIAuditLog,
    Role,
    SecurityAuditLog,
    SystemSetting,
    User,
)
from app.schemas import (
    AdminResetPasswordRequest,
    BatchDeleteRequest,
    DepartmentCreateRequest,
    DepartmentUpdateRequest,
    EmbeddingTestRequest,
    LLMConnectionTestRequest,
    RoleCreateRequest,
    RoleUpdateRequest,
    SensitiveTermCreate,
    SystemSettingsUpdate,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.security import hash_password, validate_password_policy
from app.services.embedding_client import (
    EmbeddingRuntimeConfig,
    load_embedding_config,
    test_embedding_connection,
)
from app.services.llm_client import load_llm_config
from app.services.ocr_engine import get_ocr_capabilities
from app.services.scheduler import execute_purge_once

router = APIRouter(prefix="/api/governance", tags=["Governance & Security"])


def _serialize_role(db: Session, r: Role) -> dict:
    try:
        perms = json.loads(r.permissions_json or "[]")
    except Exception:
        perms = []
    user_count = db.query(User).filter(User.role == r.code).count()
    return {
        "id": r.id,
        "code": r.code,
        "name": r.name,
        "description": r.description or "",
        "permissions": perms,
        "data_scope": r.data_scope or "OWN",
        "is_system": bool(r.is_system),
        "user_count": user_count,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _serialize_department(db: Session, d: Department, dept_map: dict[str, str]) -> dict:
    user_count = (
        db.query(User)
        .filter(or_(User.department_id == d.id, User.department == d.name))
        .count()
    )
    child_count = db.query(Department).filter(Department.parent_id == d.id).count()
    return {
        "id": d.id,
        "code": d.code,
        "name": d.name,
        "parent_id": d.parent_id,
        "parent_name": dept_map.get(d.parent_id, "") if d.parent_id else "",
        "manager_name": d.manager_name or "",
        "description": d.description or "",
        "sort_order": d.sort_order or 0,
        "is_active": bool(d.is_active),
        "user_count": user_count,
        "child_count": child_count,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


# ==================== RBAC: PERMISSION CATALOG & ROLES CRUD ====================


@router.get("/permissions")
def get_permission_catalog(
    _user: User = Depends(require_permission("roles:read")),
):
    return PERMISSION_CATALOG


@router.get("/roles")
def list_roles(
    _user: User = Depends(require_permission("roles:read")),
    db: Session = Depends(get_db),
):
    roles = db.query(Role).order_by(Role.is_system.desc(), Role.created_at.asc()).all()
    return [_serialize_role(db, r) for r in roles]


@router.post("/roles")
def create_role(
    body: RoleCreateRequest,
    request: Request,
    actor: User = Depends(require_permission("roles:write")),
    db: Session = Depends(get_db),
):
    code = re.sub(r"[^A-Za-z0-9_]", "_", (body.code or "").strip()).upper()
    name = (body.name or "").strip()
    if not code or len(code) < 2 or not name:
        raise HTTPException(status_code=400, detail="角色编码（至少2位英文/数字）与角色名称不能为空")
    if db.query(Role).filter(Role.code == code).first():
        raise HTTPException(status_code=400, detail=f"角色编码 {code} 已存在")

    scope = (body.data_scope or "OWN").strip().upper()
    if scope not in {"ALL", "DEPARTMENT", "OWN"}:
        raise HTTPException(status_code=400, detail="数据范围必须为 ALL / DEPARTMENT / OWN")

    valid_perms = sorted({p for p in (body.permissions or []) if p in ALL_PERMISSION_CODES})
    role = Role(
        code=code,
        name=name,
        description=(body.description or "").strip(),
        permissions_json=json.dumps(valid_perms, ensure_ascii=False),
        data_scope=scope,
        is_system=False,
    )
    db.add(role)
    db.commit()
    db.refresh(role)
    record_security_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="ROLE_CREATED",
        target=role.code,
        detail=f"新增自定义角色 {role.name} ({role.code})，数据范围={scope}，权限数={len(valid_perms)}",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return _serialize_role(db, role)


@router.put("/roles/{role_id}")
def update_role(
    role_id: str,
    body: RoleUpdateRequest,
    request: Request,
    actor: User = Depends(require_permission("roles:write")),
    db: Session = Depends(get_db),
):
    role = db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")

    changes = []
    if body.name is not None and body.name.strip():
        role.name = body.name.strip()
        changes.append(f"名称={role.name}")
    if body.description is not None:
        role.description = body.description.strip()
    if body.data_scope is not None:
        scope = body.data_scope.strip().upper()
        if scope not in {"ALL", "DEPARTMENT", "OWN"}:
            raise HTTPException(status_code=400, detail="数据范围必须为 ALL / DEPARTMENT / OWN")
        if role.code == "ADMIN" and scope != "ALL":
            raise HTTPException(status_code=400, detail="内置系统管理员（ADMIN）数据范围必须保持为 ALL")
        role.data_scope = scope
        changes.append(f"数据范围={scope}")
    if body.permissions is not None:
        if role.code == "ADMIN":
            # Prevent locking everyone out by stripping ADMIN permissions
            valid_perms = sorted(ALL_PERMISSION_CODES)
        else:
            valid_perms = sorted({p for p in body.permissions if p in ALL_PERMISSION_CODES})
        role.permissions_json = json.dumps(valid_perms, ensure_ascii=False)
        changes.append(f"权限数={len(valid_perms)}")

    db.commit()
    record_security_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="ROLE_UPDATED",
        target=role.code,
        detail="；".join(changes) or "更新角色说明",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return _serialize_role(db, role)


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: str,
    request: Request,
    actor: User = Depends(require_permission("roles:write")),
    db: Session = Depends(get_db),
):
    role = db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.is_system:
        raise HTTPException(status_code=400, detail="系统内置核心角色不允许删除")
    assigned_cnt = db.query(User).filter(User.role == role.code).count()
    if assigned_cnt > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该角色下仍有 {assigned_cnt} 名成员，请先在「成员管理」将其调整至其他角色后再删除",
        )
    rcode, rname = role.code, role.name
    db.delete(role)
    db.commit()
    record_security_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="ROLE_DELETED",
        target=rcode,
        detail=f"删除自定义角色 {rname} ({rcode})",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {"ok": True}


# ==================== RBAC: DEPARTMENTS CRUD ====================


@router.get("/departments")
def list_departments(
    _user: User = Depends(require_permission("departments:read")),
    db: Session = Depends(get_db),
):
    depts = db.query(Department).order_by(Department.sort_order.asc(), Department.created_at.asc()).all()
    dept_map = {d.id: d.name for d in depts}
    return [_serialize_department(db, d, dept_map) for d in depts]


@router.post("/departments")
def create_department(
    body: DepartmentCreateRequest,
    request: Request,
    actor: User = Depends(require_permission("departments:write")),
    db: Session = Depends(get_db),
):
    code = re.sub(r"[^A-Za-z0-9_-]", "_", (body.code or "").strip()).upper()
    name = (body.name or "").strip()
    if not code or not name:
        raise HTTPException(status_code=400, detail="部门编码与部门名称不能为空")
    if db.query(Department).filter(Department.code == code).first():
        raise HTTPException(status_code=400, detail=f"部门编码 {code} 已存在")
    if db.query(Department).filter(Department.name == name).first():
        raise HTTPException(status_code=400, detail=f"部门名称「{name}」已存在")

    parent_id = (body.parent_id or "").strip() or None
    if parent_id and not db.get(Department, parent_id):
        raise HTTPException(status_code=404, detail="指定的上级部门不存在")

    dept = Department(
        code=code,
        name=name,
        parent_id=parent_id,
        manager_name=(body.manager_name or "").strip(),
        description=(body.description or "").strip(),
        sort_order=int(body.sort_order or 0),
        is_active=bool(body.is_active),
    )
    db.add(dept)
    db.commit()
    db.refresh(dept)
    record_security_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="DEPARTMENT_CREATED",
        target=dept.code,
        detail=f"新增部门「{dept.name}」({dept.code})，负责人={dept.manager_name or '未指定'}",
        ip_address=extract_client_ip(request),
        success=True,
    )
    all_depts = {d.id: d.name for d in db.query(Department).all()}
    return _serialize_department(db, dept, all_depts)


@router.put("/departments/{dept_id}")
def update_department(
    dept_id: str,
    body: DepartmentUpdateRequest,
    request: Request,
    actor: User = Depends(require_permission("departments:write")),
    db: Session = Depends(get_db),
):
    dept = db.get(Department, dept_id)
    if not dept:
        raise HTTPException(status_code=404, detail="部门不存在")

    old_name = dept.name
    changes = []

    if body.code is not None and body.code.strip():
        new_code = re.sub(r"[^A-Za-z0-9_-]", "_", body.code.strip()).upper()
        if new_code != dept.code:
            if db.query(Department).filter(Department.code == new_code).first():
                raise HTTPException(status_code=400, detail=f"部门编码 {new_code} 已被占用")
            dept.code = new_code
            changes.append(f"编码={new_code}")

    if body.name is not None and body.name.strip():
        new_name = body.name.strip()
        if new_name != dept.name:
            if db.query(Department).filter(Department.name == new_name).first():
                raise HTTPException(status_code=400, detail=f"部门名称「{new_name}」已存在")
            dept.name = new_name
            changes.append(f"名称 {old_name}->{new_name}")
            # Keep linked users' department display name in sync!
            linked_users = db.query(User).filter(or_(User.department_id == dept.id, User.department == old_name)).all()
            for u in linked_users:
                u.department = new_name
                u.department_id = dept.id

    if body.parent_id is not None:
        pid = body.parent_id.strip() or None
        if pid == dept.id:
            raise HTTPException(status_code=400, detail="不能将部门自身设为上级部门")
        if pid:
            parent_obj = db.get(Department, pid)
            if not parent_obj:
                raise HTTPException(status_code=404, detail="指定的上级部门不存在")
            # Prevent cycle in department hierarchy
            cursor = parent_obj
            while cursor is not None:
                if cursor.id == dept.id:
                    raise HTTPException(status_code=400, detail="上级部门设置存在循环层级，请重新选择")
                cursor = db.get(Department, cursor.parent_id) if cursor.parent_id else None
        dept.parent_id = pid
        changes.append("调整上级部门")

    if body.manager_name is not None:
        dept.manager_name = body.manager_name.strip()
        changes.append(f"负责人={dept.manager_name}")
    if body.description is not None:
        dept.description = body.description.strip()
    if body.sort_order is not None:
        dept.sort_order = int(body.sort_order)
    if body.is_active is not None:
        dept.is_active = bool(body.is_active)
        changes.append("启用" if dept.is_active else "停用")

    db.commit()
    record_security_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="DEPARTMENT_UPDATED",
        target=dept.code,
        detail="；".join(changes) or "更新部门信息",
        ip_address=extract_client_ip(request),
        success=True,
    )
    all_depts = {d.id: d.name for d in db.query(Department).all()}
    return _serialize_department(db, dept, all_depts)


@router.delete("/departments/{dept_id}")
def delete_department(
    dept_id: str,
    request: Request,
    actor: User = Depends(require_permission("departments:write")),
    db: Session = Depends(get_db),
):
    dept = db.get(Department, dept_id)
    if not dept:
        raise HTTPException(status_code=404, detail="部门不存在")
    child_cnt = db.query(Department).filter(Department.parent_id == dept.id).count()
    if child_cnt > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该部门下仍有 {child_cnt} 个下级子部门，请先移除或调整子部门后再删除",
        )
    member_cnt = (
        db.query(User)
        .filter(or_(User.department_id == dept.id, User.department == dept.name))
        .count()
    )
    if member_cnt > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该部门下仍有 {member_cnt} 名成员，请先在「成员管理」将其调整至其他部门后再删除",
        )
    dcode, dname = dept.code, dept.name
    db.delete(dept)
    db.commit()
    record_security_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="DEPARTMENT_DELETED",
        target=dcode,
        detail=f"删除部门「{dname}」({dcode})",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {"ok": True}


# ==================== RBAC: USERS CRUD ====================


@router.get("/users")
def list_users(
    _admin: User = Depends(require_permission("users:read")),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.asc()).all()
    return [serialize_user(u, db) for u in users]


@router.post("/users")
def create_user(
    body: UserCreateRequest,
    request: Request,
    admin: User = Depends(require_permission("users:write")),
    db: Session = Depends(get_db),
):
    uname = body.username.strip().lower()
    if not uname or not body.display_name.strip():
        raise HTTPException(status_code=400, detail="登录账号与显示名称不能为空")
    role_code = body.role.strip().upper()
    if not db.query(Role).filter(Role.code == role_code).first():
        raise HTTPException(status_code=400, detail=f"角色编码 {role_code} 不存在，请先在角色管理中创建")
    pwd_err = validate_password_policy(body.password)
    if pwd_err:
        raise HTTPException(status_code=400, detail=f"初始密码不符合安全策略：{pwd_err}")
    if db.query(User).filter(User.username == uname).first():
        raise HTTPException(status_code=400, detail=f"账号 {uname} 已存在")

    dept_id = (body.department_id or "").strip() or None
    dept_name = (body.department or "").strip()
    if dept_id:
        dept_obj = db.get(Department, dept_id)
        if not dept_obj:
            raise HTTPException(status_code=404, detail="指定的所属部门不存在")
        dept_name = dept_obj.name
    elif dept_name:
        dept_obj = db.query(Department).filter(Department.name == dept_name).first()
        if dept_obj:
            dept_id = dept_obj.id
    else:
        dept_name = "未分配部门"

    u = User(
        username=uname,
        display_name=body.display_name.strip(),
        role=role_code,
        department=dept_name,
        department_id=dept_id,
        password_hash=hash_password(body.password),
        is_active=True,
        must_change_password=bool(body.must_change_password),
        token_version=1,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    record_security_event(
        db,
        actor_username=admin.username,
        actor_role=admin.role,
        action="USER_CREATED",
        target=u.username,
        detail=f"新建成员 {u.display_name}，角色={u.role}，部门={u.department}",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return serialize_user(u, db)


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdateRequest,
    request: Request,
    admin: User = Depends(require_permission("users:write")),
    db: Session = Depends(get_db),
):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="成员不存在")
    changes = []
    revoke_sessions = False

    if body.display_name is not None and body.display_name.strip():
        u.display_name = body.display_name.strip()
        changes.append(f"姓名={u.display_name}")
    if body.department_id is not None:
        did = body.department_id.strip() or None
        if did:
            dept_obj = db.get(Department, did)
            if not dept_obj:
                raise HTTPException(status_code=404, detail="指定的部门不存在")
            u.department_id = dept_obj.id
            u.department = dept_obj.name
            changes.append(f"部门={dept_obj.name}")
        else:
            u.department_id = None
            if body.department is not None:
                u.department = body.department.strip() or "未分配部门"
    elif body.department is not None:
        dname = body.department.strip()
        u.department = dname
        dept_obj = db.query(Department).filter(Department.name == dname).first()
        u.department_id = dept_obj.id if dept_obj else None
        changes.append(f"部门={dname}")
    if body.role is not None:
        role_code = body.role.strip().upper()
        if not db.query(Role).filter(Role.code == role_code).first():
            raise HTTPException(status_code=400, detail=f"无效角色：{role_code}")
        if u.id == admin.id and role_code != "ADMIN":
            raise HTTPException(status_code=400, detail="不能降级当前登录的管理员自身角色")
        if role_code != u.role:
            changes.append(f"角色 {u.role}->{role_code}")
            u.role = role_code
            revoke_sessions = True
    if body.is_active is not None:
        if u.id == admin.id and not body.is_active:
            raise HTTPException(status_code=400, detail="不能停用当前登录的管理员账号")
        if bool(body.is_active) != bool(u.is_active):
            u.is_active = bool(body.is_active)
            changes.append("启用账号" if u.is_active else "停用账号")
            if not u.is_active:
                revoke_sessions = True
            else:
                u.failed_login_attempts = 0
                u.locked_until = None

    if revoke_sessions:
        u.token_version = int(u.token_version or 1) + 1

    db.commit()
    record_security_event(
        db,
        actor_username=admin.username,
        actor_role=admin.role,
        action="USER_UPDATED",
        target=u.username,
        detail="；".join(changes) or "更新成员资料",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {"ok": True, "user": serialize_user(u, db)}


@router.post("/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: str,
    body: AdminResetPasswordRequest,
    request: Request,
    admin: User = Depends(require_permission("users:write")),
    db: Session = Depends(get_db),
):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="成员不存在")
    pwd_err = validate_password_policy(body.new_password)
    if pwd_err:
        raise HTTPException(status_code=400, detail=pwd_err)

    u.password_hash = hash_password(body.new_password)
    u.must_change_password = bool(body.must_change_password)
    u.failed_login_attempts = 0
    u.locked_until = None
    u.token_version = int(u.token_version or 1) + 1
    db.commit()
    record_security_event(
        db,
        actor_username=admin.username,
        actor_role=admin.role,
        action="PASSWORD_RESET_BY_ADMIN",
        target=u.username,
        detail="管理员重置密码并解锁账号，历史会话已吊销",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_permission("users:write")),
    db: Session = Depends(get_db),
):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="成员不存在")
    if u.id == admin.id or u.username == "admin":
        raise HTTPException(status_code=400, detail="不允许删除当前登录账号或系统主管理员账号")
    uname = u.username
    dname = u.display_name
    # Preserve historical audit trail by transferring any owned AuditTasks to the acting admin
    reassigned = (
        db.query(AuditTask)
        .filter(AuditTask.user_id == u.id)
        .update({AuditTask.user_id: admin.id}, synchronize_session=False)
    )
    db.delete(u)
    db.commit()
    extra = f"（已将其名下 {reassigned} 份历史审查记录移交至 {admin.username} 归档）" if reassigned else ""
    record_security_event(
        db,
        actor_username=admin.username,
        actor_role=admin.role,
        action="USER_DELETED",
        target=uname,
        detail=f"删除成员 {dname} ({uname}){extra}",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return {"ok": True, "reassigned_tasks": reassigned}


def _parse_iso_date_bound(raw: str, *, end_of_day: bool = False) -> Optional[datetime]:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        dt = datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return dt + timedelta(days=1) if end_of_day else dt
    except ValueError:
        return None


def _build_security_logs_query(db: Session, keyword: str, start_date: str, end_date: str):
    q = db.query(SecurityAuditLog)
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(
            or_(
                SecurityAuditLog.actor_username.ilike(kw),
                SecurityAuditLog.action.ilike(kw),
                SecurityAuditLog.target.ilike(kw),
                SecurityAuditLog.detail.ilike(kw),
            )
        )
    start_dt = _parse_iso_date_bound(start_date, end_of_day=False)
    end_dt = _parse_iso_date_bound(end_date, end_of_day=True)
    if start_dt:
        q = q.filter(SecurityAuditLog.created_at >= start_dt)
    if end_dt:
        q = q.filter(SecurityAuditLog.created_at < end_dt)
    return q


def _build_outbound_logs_query(db: Session, keyword: str, start_date: str, end_date: str):
    q = db.query(OutboundAPIAuditLog)
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(
            or_(
                OutboundAPIAuditLog.provider_model.ilike(kw),
                OutboundAPIAuditLog.stage.ilike(kw),
                OutboundAPIAuditLog.sent_desensitized_payload.ilike(kw),
            )
        )
    start_dt = _parse_iso_date_bound(start_date, end_of_day=False)
    end_dt = _parse_iso_date_bound(end_date, end_of_day=True)
    if start_dt:
        q = q.filter(OutboundAPIAuditLog.created_at >= start_dt)
    if end_dt:
        q = q.filter(OutboundAPIAuditLog.created_at < end_dt)
    return q


@router.get("/security-logs")
def list_security_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    keyword: str = Query(""),
    start_date: str = Query(""),
    end_date: str = Query(""),
    _admin: User = Depends(require_permission("security_logs:read")),
    db: Session = Depends(get_db),
):
    q = _build_security_logs_query(db, keyword, start_date, end_date)
    rows, meta = paginate_query(
        q.order_by(SecurityAuditLog.created_at.desc()), page=page, page_size=page_size
    )
    items = [
        {
            "id": r.id,
            "actor_username": r.actor_username,
            "actor_role": r.actor_role,
            "action": r.action,
            "target": r.target,
            "detail": r.detail,
            "ip_address": r.ip_address,
            "success": bool(r.success),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return {"items": items, **meta}


@router.get("/security-logs/export-csv")
def export_security_audit_logs_csv(
    keyword: str = Query(""),
    start_date: str = Query(""),
    end_date: str = Query(""),
    _admin: User = Depends(require_permission("security_logs:read")),
    db: Session = Depends(get_db),
):
    rows = (
        _build_security_logs_query(db, keyword, start_date, end_date)
        .order_by(SecurityAuditLog.created_at.desc())
        .limit(5000)
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["时间", "操作账号", "角色", "动作类型", "结果", "目标对象", "事件明细", "来源 IP"])
    for r in rows:
        writer.writerow(
            [
                r.created_at.isoformat() if r.created_at else "",
                r.actor_username or "",
                r.actor_role or "",
                r.action or "",
                "成功" if r.success else "拦截/失败",
                r.target or "",
                r.detail or "",
                r.ip_address or "",
            ]
        )
    fname = quote(f"安全与权限审计日志_{datetime.now().strftime('%Y%m%d')}.csv")
    return Response(
        content=("\ufeff" + buf.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
    )


@router.get("/outbound-logs")
def list_outbound_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str = Query(""),
    start_date: str = Query(""),
    end_date: str = Query(""),
    _user: User = Depends(require_permission("audit_logs:read")),
    db: Session = Depends(get_db),
):
    q = _build_outbound_logs_query(db, keyword, start_date, end_date)
    logs, meta = paginate_query(q.order_by(OutboundAPIAuditLog.created_at.desc()), page=page, page_size=page_size)
    task_map = {t.id: t.file_name for t in db.query(AuditTask).all()}
    items = [
        {
            "id": lg.id,
            "task_id": lg.task_id,
            "file_name": task_map.get(lg.task_id, ""),
            "provider_model": lg.provider_model,
            "stage": lg.stage,
            "sent_desensitized_payload": lg.sent_desensitized_payload,
            "prompt_tokens": lg.prompt_tokens,
            "completion_tokens": lg.completion_tokens,
            "latency_ms": lg.latency_ms,
            "created_at": lg.created_at.isoformat() if lg.created_at else None,
        }
        for lg in logs
    ]
    return {"items": items, **meta}


@router.get("/outbound-logs/export-csv")
def export_outbound_logs_csv(
    keyword: str = Query(""),
    start_date: str = Query(""),
    end_date: str = Query(""),
    _user: User = Depends(require_permission("audit_logs:read")),
    db: Session = Depends(get_db),
):
    logs = (
        _build_outbound_logs_query(db, keyword, start_date, end_date)
        .order_by(OutboundAPIAuditLog.created_at.desc())
        .limit(5000)
        .all()
    )
    task_map = {t.id: t.file_name for t in db.query(AuditTask).all()}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["时间", "关联文档", "任务 ID", "模型名称", "审查阶段", "输入 Token", "输出 Token", "耗时(ms)", "出境脱敏内容摘要"]
    )
    for lg in logs:
        writer.writerow(
            [
                lg.created_at.isoformat() if lg.created_at else "",
                task_map.get(lg.task_id, ""),
                lg.task_id or "",
                lg.provider_model or "",
                lg.stage or "",
                lg.prompt_tokens or 0,
                lg.completion_tokens or 0,
                lg.latency_ms or 0,
                (lg.sent_desensitized_payload or "")[:1000],
            ]
        )
    fname = quote(f"出境脱敏审计日志_{datetime.now().strftime('%Y%m%d')}.csv")
    return Response(
        content=("\ufeff" + buf.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
    )


@router.get("/sensitive-terms")
def list_sensitive_terms(
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    keyword: str = Query(""),
    _user: User = Depends(require_permission("sensitive_terms:read")),
    db: Session = Depends(get_db),
):
    q = db.query(CustomSensitiveTerm)
    if keyword.strip():
        q = q.filter(CustomSensitiveTerm.term.ilike(f"%{keyword.strip()}%"))
    terms, meta = paginate_query(q.order_by(CustomSensitiveTerm.created_at.desc()), page=page, page_size=page_size)
    items = [
        {
            "id": t.id,
            "term": t.term,
            "entity_type": t.entity_type,
            "is_whitelist": t.is_whitelist,
        }
        for t in terms
    ]
    return {"items": items, **meta}


@router.post("/sensitive-terms")
def add_sensitive_term(
    body: SensitiveTermCreate,
    _user: User = Depends(require_permission("sensitive_terms:write")),
    db: Session = Depends(get_db),
):
    term_str = body.term.strip()
    if not term_str:
        raise HTTPException(status_code=400, detail="词条不能为空")
    existing = db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.term == term_str).first()
    if existing:
        existing.entity_type = body.entity_type
        existing.is_whitelist = body.is_whitelist
        db.commit()
        return {"id": existing.id, "term": existing.term}
    t = CustomSensitiveTerm(
        term=term_str,
        entity_type=body.entity_type,
        is_whitelist=body.is_whitelist,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return {"id": t.id, "term": t.term}


@router.delete("/sensitive-terms/{term_id}")
def delete_sensitive_term(
    term_id: str,
    _user: User = Depends(require_permission("sensitive_terms:write")),
    db: Session = Depends(get_db),
):
    t = db.get(CustomSensitiveTerm, term_id)
    if not t:
        raise HTTPException(status_code=404, detail="词条不存在")
    db.delete(t)
    db.commit()
    return {"ok": True}


@router.post("/sensitive-terms/batch-delete")
def batch_delete_sensitive_terms(
    body: BatchDeleteRequest,
    _user: User = Depends(require_permission("sensitive_terms:write")),
    db: Session = Depends(get_db),
):
    if not body.ids:
        return {"deleted_count": 0}
    rows = db.query(CustomSensitiveTerm).filter(CustomSensitiveTerm.id.in_(body.ids)).all()
    for r in rows:
        db.delete(r)
    db.commit()
    return {"deleted_count": len(rows)}


@router.get("/settings")
def get_system_settings(
    _admin: User = Depends(require_permission("settings:read")),
    db: Session = Depends(get_db),
):
    cfg = load_llm_config(db)
    ret_row = db.get(SystemSetting, "file_retention_days")
    ret_days = int(ret_row.value) if ret_row and ret_row.value.isdigit() else settings.file_retention_days
    purge_flag = db.get(SystemSetting, "auto_purge_enabled")
    auto_purge_enabled = True if (not purge_flag or purge_flag.value.lower() != "false") else False
    last_purge_at = db.get(SystemSetting, "last_purge_at")
    last_purge_summary = db.get(SystemSetting, "last_purge_summary")

    masked_key = ""
    if cfg.api_key:
        masked_key = cfg.api_key[:4] + "****" + cfg.api_key[-4:] if len(cfg.api_key) > 10 else "****"

    emb_cfg = load_embedding_config(db)
    emb_key_masked = ""
    if emb_cfg.api_key:
        emb_key_masked = emb_cfg.api_key[:4] + "****" + emb_cfg.api_key[-4:] if len(emb_cfg.api_key) > 10 else "****"

    return {
        "has_api_key": bool(cfg.api_key),
        "llm_api_key_masked": masked_key,
        "llm_base_url": cfg.base_url,
        "llm_main_model": cfg.main_model,
        "llm_verifier_model": cfg.verifier_model,
        "llm_fast_model": cfg.fast_model,
        "llm_max_concurrency": cfg.max_concurrency,
        "llm_timeout_seconds": cfg.timeout_seconds,
        "audit_speed_mode": cfg.audit_speed_mode,
        "file_retention_days": ret_days,
        "auto_purge_enabled": auto_purge_enabled,
        "last_purge_at": last_purge_at.value if last_purge_at else None,
        "last_purge_summary": last_purge_summary.value if last_purge_summary else "尚未执行定时清理",
        "ocr_capabilities": get_ocr_capabilities(),
        "embedding_provider": emb_cfg.provider,
        "embedding_base_url": emb_cfg.base_url,
        "embedding_model": emb_cfg.model,
        "has_embedding_api_key": bool(emb_cfg.api_key),
        "embedding_api_key_masked": emb_key_masked,
        "embedding_presets": [
            {
                "name": "本地 Ollama · bge-m3（纯离线·最高安全·免费）",
                "provider": "OLLAMA",
                "base_url": "http://127.0.0.1:11434",
                "model": "bge-m3",
            },
            {
                "name": "硅基流动 · BAAI/bge-m3（在线免费·1024维）",
                "provider": "OPENAI_COMPAT",
                "base_url": "https://api.siliconflow.cn/v1",
                "model": "BAAI/bge-m3",
            },
            {
                "name": "阿里云百炼 · text-embedding-v3",
                "provider": "OPENAI_COMPAT",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "text-embedding-v3",
            },
        ],
        "presets": [
            {
                "name": "智谱 GLM-4.7-Flash（官方免费 · 混合思考推荐）",
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "main_model": "glm-4.7-flash",
                "verifier_model": "glm-4.7-flash",
                "fast_model": "glm-4.7-flash",
            },
            {
                "name": "硅基流动 SiliconFlow（免费 7B / 开源模型广场）",
                "base_url": "https://api.siliconflow.cn/v1",
                "main_model": "Qwen/Qwen2.5-7B-Instruct",
                "verifier_model": "Qwen/Qwen2.5-7B-Instruct",
                "fast_model": "Qwen/Qwen2.5-7B-Instruct",
            },
            {
                "name": "本地 Ollama · Qwen3（完全免费 · 纯内网离线）",
                "base_url": "http://127.0.0.1:11434/v1",
                "main_model": "qwen3:8b",
                "verifier_model": "qwen3:8b",
                "fast_model": "qwen3:8b",
            },
            {
                "name": "DeepSeek 官方 API（V4 · 1M 上下文高性价比）",
                "base_url": "https://api.deepseek.com/v1",
                "main_model": "deepseek-flash",
                "verifier_model": "deepseek-v4-pro",
                "fast_model": "deepseek-flash",
            },
            {
                "name": "阿里云百炼 · 通义千问 Qwen4 / Qwen3.8",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "main_model": "qwen4-max",
                "verifier_model": "qwen3.7-plus",
                "fast_model": "qwen3.8-flash",
            },
        ],
    }


@router.put("/settings")
def update_system_settings(
    body: SystemSettingsUpdate,
    request: Request,
    admin: User = Depends(require_permission("settings:write")),
    db: Session = Depends(get_db),
):
    updates = body.model_dump(exclude_unset=True)
    changed_keys = []
    for k, v in updates.items():
        if v is None:
            continue
        if isinstance(v, bool):
            val_str = "true" if v else "false"
        else:
            val_str = str(v).strip()
        row = db.get(SystemSetting, k)
        if row:
            row.value = val_str
        else:
            db.add(SystemSetting(key=k, value=val_str))
        changed_keys.append(k)
    db.commit()
    record_security_event(
        db,
        actor_username=admin.username,
        actor_role=admin.role,
        action="SETTINGS_UPDATED",
        target="system_settings",
        detail=f"更新配置项：{', '.join(changed_keys) or '无变更'}",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return get_system_settings(admin, db)


def _probe_single_llm_model(base_url: str, api_key: str, model: str) -> dict:
    url = f"{base_url}/chat/completions"
    t0 = time.perf_counter()
    test_payload: dict = {
        "model": model,
        "max_tokens": 16,
        "temperature": 0,
        "messages": [{"role": "user", "content": "请仅回复 OK"}],
    }
    b_low = base_url.lower()
    m_low = model.lower()
    added_think = None
    if "deepseek" in b_low or m_low.startswith("deepseek-") or "bigmodel" in b_low or m_low.startswith("glm-"):
        test_payload["thinking"] = {"type": "disabled"}
        added_think = "thinking"
    elif "dashscope" in b_low or m_low.startswith("qwen"):
        test_payload["enable_thinking"] = False
        added_think = "enable_thinking"

    try:
        with httpx.Client(timeout=20) as client:
            resp = client.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=test_payload,
            )
            if resp.status_code in (400, 422) and added_think:
                test_payload.pop(added_think, None)
                resp = client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=test_payload,
                )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "model": model,
                    "latency_ms": latency_ms,
                    "reply_preview": "",
                    "error": f"HTTP {resp.status_code}: {resp.text[:220]}",
                }
            data = resp.json()
            msg = data.get("choices", [{}])[0].get("message", {}) or {}
            reply = (msg.get("content") or msg.get("reasoning_content") or "").strip()
            return {
                "ok": True,
                "model": model,
                "latency_ms": latency_ms,
                "reply_preview": reply[:60] or "OK",
                "error": "",
            }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": False,
            "model": model,
            "latency_ms": latency_ms,
            "reply_preview": "",
            "error": str(exc)[:220],
        }


@router.post("/settings/test-connection")
def test_llm_connection(
    body: LLMConnectionTestRequest,
    _admin: User = Depends(require_permission("settings:write")),
    db: Session = Depends(get_db),
):
    cfg = load_llm_config(db)
    api_key = (body.llm_api_key or "").strip() or cfg.api_key
    base_url = ((body.llm_base_url or "").strip() or cfg.base_url).rstrip("/")
    main_model = (body.llm_main_model or "").strip() or cfg.main_model
    verifier_model = (body.llm_verifier_model or "").strip() or cfg.verifier_model or main_model

    if not api_key:
        err_msg = "尚未填写 API Key，请先输入后再测试连通性（未填写时系统会自动使用本地演示引擎）"
        empty_main = {"ok": False, "model": main_model, "latency_ms": 0, "reply_preview": "", "error": err_msg}
        empty_ver = {"ok": False, "model": verifier_model, "latency_ms": 0, "reply_preview": "", "error": err_msg}
        return {
            "ok": False,
            "model": main_model,
            "latency_ms": 0,
            "reply_preview": "",
            "error": err_msg,
            "main_result": empty_main,
            "verifier_result": empty_ver,
        }

    if verifier_model and verifier_model != main_model:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_main = pool.submit(_probe_single_llm_model, base_url, api_key, main_model)
            f_ver = pool.submit(_probe_single_llm_model, base_url, api_key, verifier_model)
            main_res = f_main.result()
            ver_res = f_ver.result()
        ver_res["reused_from_main"] = False
    else:
        main_res = _probe_single_llm_model(base_url, api_key, main_model)
        ver_res = {**main_res, "reused_from_main": True}

    all_ok = bool(main_res["ok"] and ver_res["ok"])
    combined_errors = []
    if not main_res["ok"]:
        combined_errors.append(f"主模型({main_model})失败：{main_res['error']}")
    if not ver_res["ok"] and not ver_res.get("reused_from_main"):
        combined_errors.append(f"复核模型({verifier_model})失败：{ver_res['error']}")

    return {
        "ok": all_ok,
        "model": main_model,
        "latency_ms": max(main_res["latency_ms"], ver_res["latency_ms"]),
        "reply_preview": main_res["reply_preview"],
        "error": "；".join(combined_errors),
        "main_result": main_res,
        "verifier_result": ver_res,
    }


@router.post("/settings/test-embedding")
def test_embedding_endpoint(
    body: EmbeddingTestRequest,
    _admin: User = Depends(require_permission("settings:write")),
    db: Session = Depends(get_db),
):
    cur = load_embedding_config(db)
    cfg = EmbeddingRuntimeConfig(
        provider=(body.embedding_provider or cur.provider).strip().upper(),
        base_url=((body.embedding_base_url or cur.base_url).strip()).rstrip("/"),
        api_key=(body.embedding_api_key or "").strip() or cur.api_key,
        model=(body.embedding_model or cur.model).strip(),
    )
    return test_embedding_connection(cfg)


@router.post("/purge-expired")
def purge_expired_files_and_vaults(
    request: Request,
    admin: User = Depends(require_permission("purge:execute")),
    db: Session = Depends(get_db),
):
    """Deletes expired local original files & clears expired desensitization mapping vaults."""
    res = execute_purge_once(db)
    record_security_event(
        db,
        actor_username=admin.username,
        actor_role=admin.role,
        action="PURGE_EXPIRED_EXECUTED",
        target="uploads_and_vaults",
        detail=f"手动销毁 {res.get('removed_files', 0)} 份过期文件与 {res.get('cleared_vaults', 0)} 份映射库",
        ip_address=extract_client_ip(request),
        success=True,
    )
    return res
