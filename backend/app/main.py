import asyncio
from contextlib import asynccontextmanager
import logging
from typing import Optional
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.api.v1.endpoints.health import HealthResponse
from app.api.v1.router import api_router
from app.core.config import settings
from app.db.base import Base
import app.models  # noqa: F401
from app.db.session import SessionLocal, engine
from app.models.user import User
from app.services.ai.local_llm import local_llm_engine

logger = logging.getLogger("mentra.main")


async def _warmup_local_llm() -> None:
    """Load the local model into memory in the background at startup."""
    try:
        warmed = await local_llm_engine.warmup()
        if warmed:
            logger.info("Local LLM ready for the first request (no cold start).")
        else:
            logger.warning(
                "Local LLM warm-up incomplete; the first request will load the model."
            )
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Local LLM warm-up failed: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist with a clean schema
    Base.metadata.create_all(bind=engine)
    # Run legacy ALTER TABLE migrations only against existing SQLite dev DBs
    if engine.dialect.name == "sqlite":
        try:
            with engine.connect() as conn:
                existing_cols = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(coach_messages)")).fetchall()
                }
                for col, col_def in [
                    ("conversation_id", "VARCHAR(36) REFERENCES conversations(id) ON DELETE CASCADE"),
                    ("role", "VARCHAR(20) DEFAULT 'user' NOT NULL"),
                ]:
                    if existing_cols and col not in existing_cols:
                        conn.execute(text(f"ALTER TABLE coach_messages ADD COLUMN {col} {col_def}"))
                        conn.commit()
        except Exception:
            pass
    logger.info("Database schema initialized.")

    # Report the accounts that actually exist. Mentra never invents accounts or
    # rewrites stored credentials on boot: overwriting hashes here previously
    # reset real users' passwords to a shared demo value on every restart.
    try:
        db = SessionLocal()
        user_count = db.query(func.count(User.id)).scalar() or 0
        db.close()
        logger.info("Registered user accounts: %d", user_count)
    except Exception as e:
        logger.warning("Could not read user count at startup: %s", e)

    # Warm the local model so the AI coach answers on the first try.
    warmup_task: Optional[asyncio.Task] = None
    if settings.LOCAL_LLM_WARMUP_ON_STARTUP:
        warmup_task = asyncio.create_task(_warmup_local_llm())
        app.state.local_llm_warmup_task = warmup_task

    yield

    if warmup_task is not None and not warmup_task.done():
        warmup_task.cancel()


app = FastAPI(
    title="Mentra API",
    description="Backend API for Mentra AI Study Coach",
    version=settings.VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# CORS middleware configuration
origins = settings.CORS_ORIGINS
if isinstance(origins, str):
    origins = [origins]

cors_kwargs = {
    "allow_origins": origins,
    "allow_credentials": True,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
}
if settings.CORS_ORIGIN_REGEX:
    cors_kwargs["allow_origin_regex"] = settings.CORS_ORIGIN_REGEX

app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(CORSMiddleware, **cors_kwargs)


def _humanize_validation_error(err: dict) -> str:
    msg = str(err.get("msg", "Invalid value."))
    if msg.startswith("Value error, "):
        msg = msg[len("Value error, "):]

    loc = err.get("loc") or []
    field = str(loc[-1]).replace("_", " ").capitalize() if loc and loc[-1] != "body" else ""
    err_type = err.get("type", "")
    ctx = err.get("ctx") or {}

    if err_type == "string_too_short" and "min_length" in ctx:
        return f"{field or 'This field'} must be at least {ctx['min_length']} characters."
    if err_type == "string_too_long" and "max_length" in ctx:
        return f"{field or 'This field'} must be at most {ctx['max_length']} characters."
    if err_type == "missing":
        return f"{field or 'This field'} is required."
    if field and msg.startswith("String "):
        return f"{field} {msg[len('String '):]}"
    if field and "valid email" in msg.lower():
        return "Please enter a valid email address."
    return msg


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    formatted = []
    for err in exc.errors():
        item = dict(err)
        item["msg"] = _humanize_validation_error(item)
        # Drop non-JSON-serializable exception objects from ctx if present
        if "ctx" in item and isinstance(item["ctx"], dict):
            item["ctx"] = {
                k: (str(v) if isinstance(v, Exception) else v)
                for k, v in item["ctx"].items()
            }
        formatted.append(item)
    return JSONResponse(status_code=422, content={"detail": formatted})


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def root_health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="mentra-api",
        version=settings.VERSION,
    )


# Include API v1 router
app.include_router(api_router, prefix="/api/v1")
