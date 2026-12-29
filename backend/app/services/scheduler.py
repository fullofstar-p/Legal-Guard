"""
Lightweight asyncio periodic auto-purge scheduler for expired local contract files
and AES desensitization mapping vaults. Runs inside FastAPI lifespan without extra cron containers.
"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import AuditTask, DesensitizationVault, SystemSetting


def execute_purge_once(db: Session) -> Dict[str, int]:
    """Destroys expired local original files & clears expired AES entity mapping vaults."""
    now = datetime.now(timezone.utc)
    expired_tasks = (
        db.query(AuditTask)
        .filter(AuditTask.file_expires_at != None, AuditTask.file_expires_at < now)
        .all()
    )
    removed_files = 0
    for t in expired_tasks:
        p = Path(t.file_path)
        if p.exists():
            try:
                p.unlink()
                removed_files += 1
            except Exception:
                pass

    expired_vaults = (
        db.query(DesensitizationVault)
        .filter(DesensitizationVault.expires_at != None, DesensitizationVault.expires_at < now)
        .all()
    )
    cleared_vaults = 0
    for v in expired_vaults:
        if v.encrypted_mapping:
            v.encrypted_mapping = b""
            cleared_vaults += 1

    # Record purge audit metadata in SystemSetting
    now_iso = now.isoformat()
    summary = f"清理过期原件 {removed_files} 份，清空过期映射库 {cleared_vaults} 份"
    for k, val in (("last_purge_at", now_iso), ("last_purge_summary", summary)):
        row = db.get(SystemSetting, k)
        if row:
            row.value = val
        else:
            db.add(SystemSetting(key=k, value=val))
    db.commit()
    return {"removed_files": removed_files, "cleared_vaults": cleared_vaults}


async def auto_purge_loop(interval_seconds: int = 6 * 3600):
    """Runs periodically while the backend is alive when auto_purge_enabled != 'false'."""
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            db = SessionLocal()
            try:
                flag = db.get(SystemSetting, "auto_purge_enabled")
                if not flag or flag.value.lower() != "false":
                    execute_purge_once(db)
            finally:
                db.close()
        except asyncio.CancelledError:
            break
        except Exception:
            # Never crash the background loop
            continue
