import os

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# SQLite locally; set DATABASE_URL to a PostgreSQL URL when deployed.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./studybuddy.db")

# Providers hand out "postgres://" or "postgresql://" URLs. Newer SQLAlchemy
# versions pick the psycopg3 driver for those, but we install psycopg2, so
# name the driver explicitly.
for prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(prefix):
        DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL[len(prefix):]
        break

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
