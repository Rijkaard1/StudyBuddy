import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import models, security
from .database import Base, SessionLocal, engine
from .routes import router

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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_demo_users()
    yield


app = FastAPI(title="StudyBuddy API", lifespan=lifespan)

# Comma-separated list of allowed frontend origins; "*" is fine for a demo.
origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok"}
