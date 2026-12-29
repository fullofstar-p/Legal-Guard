import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import Base, SessionLocal, engine, ensure_schema_migrations
from app.routers import auth, governance, kb, tasks
from app.seed import seed_initial_data
from app.services.scheduler import auto_purge_loop


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()

    purge_task = asyncio.create_task(auto_purge_loop())
    try:
        yield
    finally:
        purge_task.cancel()
        try:
            await purge_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="法智合规 LegalGuard — 企业合同与方案 AI 合规审查系统",
    version="2.0.0-phase2",
    lifespan=lifespan,
)

_cors_origins = [
    o.strip() for o in (settings.cors_allow_origins or "").split(",") if o.strip()
] or ["http://localhost:5173", "http://127.0.0.1:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(tasks.router)
app.include_router(kb.router)
app.include_router(governance.router)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "legalguard-backend", "phase": "phase2"}
