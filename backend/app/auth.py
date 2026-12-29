"""
Production-grade JWT Authentication & Dynamic Role-Based Access Control (RBAC).
- Strictly verifies HS256 JWT from `Authorization: Bearer <token>` or HttpOnly cookie.
- Resolves permissions and data_scope (`ALL` | `DEPARTMENT` | `OWN`) dynamically from the `roles` table.
- Enforces instant session revocation via `User.token_version` and `User.is_active`.
- Enforces strict tenant/department/owner isolation on audit tasks (zero IDOR).
"""
import json
from typing import Callable, List, Optional, Set
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import AuditTask, Department, Role, SecurityAuditLog, User
from app.security import decode_access_token

PERMISSION_CATALOG = [
    {
        "group": "审查任务与审阅台",
        "items": [
            {"code": "tasks:read_own", "label": "查看本人审查任务", "desc": "查看及导出自己上传的合同审查报告"},
            {"code": "tasks:read_dept", "label": "查看本部门审查任务", "desc": "查看本部门成员提交的所有审查任务"},
            {"code": "tasks:read_all", "label": "查看全公司审查任务", "desc": "全局视图查看所有部门的审查任务"},
            {"code": "tasks:write_own", "label": "新建与操作本人任务", "desc": "上传合同、脱敏确认、发起审查与删除本人任务"},
            {"code": "tasks:write_all", "label": "操作全公司任务", "desc": "重审、删除或协助处理任意部门的审查任务"},
            {"code": "tasks:review", "label": "法务复核与沉淀例外", "desc": "采纳/改判结论并将误报沉淀到知识库例外案例"},
        ],
    },
    {
        "group": "合规知识库与规则集",
        "items": [
            {"code": "kb:read", "label": "浏览规则集与制度库", "desc": "查看合规清单、检索制度向量库与例外案例"},
            {"code": "kb:write", "label": "维护规则集与知识库", "desc": "增删改规则、导入Excel/CSV、上传制度、AI提炼与重建向量"},
        ],
    },
    {
        "group": "脱敏词库与安全审计",
        "items": [
            {"code": "sensitive_terms:read", "label": "查看自定义敏感词库", "desc": "查看企业自定义敏感实体词库与白名单"},
            {"code": "sensitive_terms:write", "label": "维护自定义敏感词库", "desc": "新增与删除企业自定义敏感词及脱敏白名单"},
            {"code": "audit_logs:read", "label": "查看出境脱敏审计日志", "desc": "抽查发往外部大模型的脱敏文本快照与Token消耗"},
            {"code": "security_logs:read", "label": "查看安全与权限审计日志", "desc": "查看登录、失败锁定、密码修改及角色变更日志"},
        ],
    },
    {
        "group": "系统网关与存储治理",
        "items": [
            {"code": "settings:read", "label": "查看模型与系统配置", "desc": "查看大模型网关、向量引擎、OCR与保留策略配置"},
            {"code": "settings:write", "label": "修改模型与系统配置", "desc": "编辑API Key、切换向量引擎与测试连通性"},
            {"code": "purge:execute", "label": "执行过期敏感数据销毁", "desc": "手动触发清理过期原件与脱敏映射库"},
        ],
    },
    {
        "group": "组织与权限管理 (RBAC)",
        "items": [
            {"code": "users:read", "label": "查看团队成员列表", "desc": "浏览企业账号、角色分配与登录状态"},
            {"code": "users:write", "label": "管理团队成员账号", "desc": "新建成员、变更角色/部门、停用账号与重置密码"},
            {"code": "roles:read", "label": "查看角色与权限矩阵", "desc": "查看内置与自定义角色及权限配置"},
            {"code": "roles:write", "label": "管理角色与权限矩阵", "desc": "新增、编辑、删除自定义角色及调整权限勾选"},
            {"code": "departments:read", "label": "查看组织部门架构", "desc": "查看企业部门树与负责人信息"},
            {"code": "departments:write", "label": "管理组织部门架构", "desc": "新增、编辑与删除部门节点"},
        ],
    },
]

ALL_PERMISSION_CODES: Set[str] = {
    item["code"] for group in PERMISSION_CATALOG for item in group["items"]
}

DEFAULT_ROLE_DEFS = {
    "ADMIN": {
        "name": "系统管理员",
        "description": "拥有平台全部管理权限，包括组织架构、角色权限、模型/向量网关、数据销毁及全局安全审计。",
        "data_scope": "ALL",
        "permissions": sorted(ALL_PERMISSION_CODES),
        "is_system": True,
    },
    "LEGAL": {
        "name": "法务审核员",
        "description": "负责维护合规规则集与制度知识库、全局审阅合同风险、维护敏感词库及抽查出境脱敏日志。",
        "data_scope": "ALL",
        "permissions": sorted(
            {
                "tasks:read_own",
                "tasks:read_dept",
                "tasks:read_all",
                "tasks:write_own",
                "tasks:write_all",
                "tasks:review",
                "kb:read",
                "kb:write",
                "sensitive_terms:read",
                "sensitive_terms:write",
                "audit_logs:read",
            }
        ),
        "is_system": True,
    },
    "BUSINESS": {
        "name": "业务经办人",
        "description": "负责上传与脱敏本人业务合同/方案、查看并导出本人审查报告，只读浏览合规知识库。",
        "data_scope": "OWN",
        "permissions": sorted(
            {
                "tasks:read_own",
                "tasks:write_own",
                "kb:read",
            }
        ),
        "is_system": True,
    },
}


def resolve_role_record(db: Optional[Session], role_code: str) -> Optional[Role]:
    if db is None:
        return None
    return db.query(Role).filter(Role.code == (role_code or "").upper()).first()


def resolve_user_permissions(db: Optional[Session], user: User) -> Set[str]:
    code = (user.role or "").upper()
    if code == "ADMIN":
        return set(ALL_PERMISSION_CODES)
    role_obj = resolve_role_record(db, code)
    if role_obj:
        try:
            perms = json.loads(role_obj.permissions_json or "[]")
            if isinstance(perms, list):
                return {str(p) for p in perms if str(p) in ALL_PERMISSION_CODES}
        except Exception:
            pass
    default_def = DEFAULT_ROLE_DEFS.get(code)
    return set(default_def["permissions"]) if default_def else set()


def resolve_user_data_scope(db: Optional[Session], user: User) -> str:
    code = (user.role or "").upper()
    if code == "ADMIN":
        return "ALL"
    perms = resolve_user_permissions(db, user)
    if "tasks:read_all" in perms:
        return "ALL"
    role_obj = resolve_role_record(db, code)
    if role_obj and role_obj.data_scope in {"ALL", "DEPARTMENT", "OWN"}:
        return role_obj.data_scope
    if "tasks:read_dept" in perms:
        return "DEPARTMENT"
    default_def = DEFAULT_ROLE_DEFS.get(code)
    return default_def["data_scope"] if default_def else "OWN"


def get_role_permissions(role_code: str, db: Optional[Session] = None) -> List[str]:
    code = (role_code or "").upper()
    if code == "ADMIN":
        return sorted(ALL_PERMISSION_CODES)
    role_obj = resolve_role_record(db, code)
    if role_obj:
        try:
            perms = json.loads(role_obj.permissions_json or "[]")
            if isinstance(perms, list):
                return sorted({str(p) for p in perms if str(p) in ALL_PERMISSION_CODES})
        except Exception:
            pass
    default_def = DEFAULT_ROLE_DEFS.get(code)
    return list(default_def["permissions"]) if default_def else []


def user_has_permission(user: User, permission: str, db: Optional[Session] = None) -> bool:
    return permission in resolve_user_permissions(db, user)


def serialize_user(u: User, db: Optional[Session] = None) -> dict:
    role_obj = resolve_role_record(db, u.role)
    role_name = role_obj.name if role_obj else DEFAULT_ROLE_DEFS.get(u.role.upper(), {}).get("name", u.role)
    dept_name = u.department
    if db is not None and u.department_id:
        dept_obj = db.get(Department, u.department_id)
        if dept_obj:
            dept_name = dept_obj.name
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "role": u.role,
        "role_name": role_name,
        "department": dept_name,
        "department_id": u.department_id,
        "data_scope": resolve_user_data_scope(db, u),
        "is_active": bool(u.is_active),
        "must_change_password": bool(u.must_change_password),
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "permissions": sorted(resolve_user_permissions(db, u)),
    }


def extract_client_ip(request: Optional[Request]) -> str:
    if not request:
        return ""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def record_security_event(
    db: Session,
    *,
    actor_username: str,
    actor_role: str = "",
    action: str,
    target: str = "",
    detail: str = "",
    ip_address: str = "",
    success: bool = True,
):
    db.add(
        SecurityAuditLog(
            actor_username=actor_username[:64],
            actor_role=actor_role[:20],
            action=action[:64],
            target=target[:160],
            detail=detail,
            ip_address=ip_address[:64],
            success=success,
        )
    )
    db.commit()


def _extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get(settings.auth_cookie_name)
    if cookie_token:
        return cookie_token.strip()
    return None


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token = _extract_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未登录或会话已过期，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token)
    if not payload or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效或已过期的访问令牌，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.get(User, str(payload["sub"]))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号不存在，请重新登录",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号已被管理员停用，请联系系统管理员",
        )
    if int(payload.get("ver", -1)) != int(user.token_version or 1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="会话已因密码修改、权限变更或登出而失效，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_roles(*allowed_roles: str) -> Callable:
    allowed = {r.upper() for r in allowed_roles}

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role.upper() not in allowed:
            role_names = " / ".join(sorted(allowed))
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足：该操作仅限 [{role_names}] 角色执行",
            )
        return user

    return _checker


def require_permission(permission: str) -> Callable:
    def _checker(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if not user_has_permission(user, permission, db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足：当前角色 {user.role} 缺少权限 {permission}",
            )
        return user

    return _checker


def require_any_permission(*permissions: str) -> Callable:
    def _checker(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        user_perms = resolve_user_permissions(db, user)
        if not any(p in user_perms for p in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足：当前角色 {user.role} 无权执行此操作",
            )
        return user

    return _checker


def get_visible_user_ids_for_scope(db: Session, user: User) -> Optional[List[str]]:
    """
    Returns None if user can see ALL tasks, else returns the list of user_ids whose tasks are visible
    (either same department for `DEPARTMENT` scope, or `[user.id]` for `OWN` scope).
    """
    scope = resolve_user_data_scope(db, user)
    if scope == "ALL":
        return None
    if scope == "DEPARTMENT":
        if user.department_id:
            mates = db.query(User.id).filter(User.department_id == user.department_id).all()
            ids = [m[0] for m in mates]
            if user.id not in ids:
                ids.append(user.id)
            return ids
        mates = db.query(User.id).filter(User.department == user.department).all()
        ids = [m[0] for m in mates]
        if user.id not in ids:
            ids.append(user.id)
        return ids
    return [user.id]


def assert_task_access(task: AuditTask, user: User, db: Optional[Session] = None):
    """Strict data-scope enforcement (`ALL` / `DEPARTMENT` / `OWN`) eliminating IDOR across all task endpoints."""
    scope = resolve_user_data_scope(db, user)
    if scope == "ALL":
        return
    if task.user_id == user.id:
        return
    if scope == "DEPARTMENT" and db is not None:
        owner = db.get(User, task.user_id)
        if owner:
            if user.department_id and owner.department_id == user.department_id:
                return
            if not user.department_id and owner.department == user.department:
                return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="越权访问已拦截：您无权访问超出数据权限范围的审查任务",
    )
