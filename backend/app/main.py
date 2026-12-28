import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from . import activity, models, security
from .database import Base, SessionLocal, engine
from .admin import router as admin_router
from .chat import router as chat_router
from .safety import router as safety_router
from .netutil import client_ip
from .routes import router
from .rooms import router as rooms_router
from .push import router as push_router

DEMO_USERS = [
    ("6511000001", "Ploy Sirisak", "Computer Science", "Female", "Mon,Wed,Fri", "Tue,Thu"),
    ("6511000002", "Nat Anuwat", "Business Administration", "Male", "Tue,Thu,Sat", "Mon,Wed"),
    ("6511000003", "Mint Chayapa", "Nursing", "Female", "Sat,Sun", "Mon,Tue,Wed"),
    ("6511000004", "Book Teerapat", "Engineering", "Male", "Mon,Tue,Wed,Thu", "Fri"),
    ("6511000005", "Fah Warisara", "Communication Arts", "Female", "Wed,Fri,Sun", "Mon,Tue"),
    ("6511000006", "Kong Pasin", "Accounting", "Male", "Thu,Fri,Sat", "Mon,Wed"),
]


def seed_demo_users():
    """Insert the demo students once so search is not empty (password: demo123)."""
    db = SessionLocal()
    try:
        if db.query(models.User).count() == 0:
            pw = security.hash_password("demo123")
            for sid, name, major, gender, free, cls in DEMO_USERS:
                db.add(models.User(
                    id=sid, name=name, email=f"{sid}@kbu.ac.th", password_hash=pw,
                    major=major, gender=gender, free_days=free, class_days=cls,
                    is_verified=True,
                ))
            db.commit()
    finally:
        db.close()


def ensure_admin():
    """Create or update the admin account from environment variables.

    Set ADMIN_ID and ADMIN_PASSWORD (and optionally ADMIN_NAME / ADMIN_EMAIL)
    in the host's dashboard. The credentials never live in the code, and
    changing ADMIN_PASSWORD there changes the admin's password on next start.
    """
    admin_id = os.getenv("ADMIN_ID", "").strip()
    admin_pw = os.getenv("ADMIN_PASSWORD", "")
    if not admin_id or not admin_pw:
        return
    db = SessionLocal()
    try:
        user = db.get(models.User, admin_id)
        if user is None:
            user = models.User(
                id=admin_id,
                name=os.getenv("ADMIN_NAME", "Admin"),
                email=os.getenv("ADMIN_EMAIL", f"{admin_id}@admin.local").lower(),
            )
            db.add(user)
        user.role, user.is_verified = "admin", True
        user.status, user.suspended_until = "active", None
        if not security.verify_password(admin_pw, user.password_hash or ""):
            user.password_hash = security.hash_password(admin_pw)
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_demo_users()
    ensure_admin()
    db = SessionLocal()
    try:
        activity.purge_old(db)           # drop activity-log entries older than a year
    finally:
        db.close()
    yield


app = FastAPI(title="StudyBuddy API", lifespan=lifespan)

# Comma-separated list of allowed frontend origins; "*" is fine for a demo.
origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
app.include_router(admin_router)
app.include_router(chat_router)
app.include_router(rooms_router)
app.include_router(push_router)
app.include_router(safety_router)


@app.get("/whoami")
def whoami(request: Request):
    """Shows the caller their own address as the server sees it (to check proxy settings)."""
    return {"ip": client_ip(request), "forwardedFor": request.headers.get("x-forwarded-for", "")}


@app.get("/health")
def health():
    return {"status": "ok"}
