import asyncio
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.config import get_settings
from app.database import SessionLocal, get_db
from app.routers import admin, auth, bookings, catalog, holds, payments
from app.services.inventory import expire_stale_holds

settings = get_settings()


def _run_hold_cleanup_once() -> None:
    with SessionLocal() as db:
        expired_count = expire_stale_holds(db)
        if expired_count:
            db.commit()


async def _hold_cleanup_loop() -> None:
    await asyncio.sleep(2)
    while True:
        try:
            await asyncio.to_thread(_run_hold_cleanup_once)
        except Exception as exc:
            print(f"[Tiqora Hold Cleanup] error: {exc}")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_hold_cleanup_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title=settings.APP_NAME, debug=settings.DEBUG, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=(
        r"https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?"
        if settings.APP_ENV != "production"
        else None
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.api_route("/", methods=["GET", "HEAD"])
def root() -> dict:
    return {"status": "ok", "app": settings.APP_NAME, "health": "/health", "docs": "/docs"}


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "app": settings.APP_NAME}


@app.api_route("/.well-known/zivva.json", methods=["GET", "HEAD"])
def zivva_ownership() -> dict:
    return {
        "site_id": "site_2fO76Hy1PR2N5MnT",
        "verification": "zvc_JBUgMeZSfRcCznxopz6JsdqblHdjuWV-",
        "openapi": "https://tiqora-backend.onrender.com:443/openapi.json",
    }


app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(auth.admin_auth_router, prefix=settings.API_V1_PREFIX)
app.include_router(catalog.router, prefix=settings.API_V1_PREFIX)
app.include_router(holds.router, prefix=settings.API_V1_PREFIX)
app.include_router(bookings.router, prefix=settings.API_V1_PREFIX)
app.include_router(payments.router, prefix=settings.API_V1_PREFIX)
app.include_router(admin.router, prefix=settings.API_V1_PREFIX)
