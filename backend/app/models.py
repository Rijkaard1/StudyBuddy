import datetime as dt

from sqlalchemy import Boolean, Column, DateTime, String, Text

from .database import Base


def utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(String(32), primary_key=True)          # Student ID
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)

    major = Column(String(120), default="", nullable=False)
    gender = Column(String(40), default="", nullable=False)
    free_days = Column(String(60), default="", nullable=False)    # "Mon,Wed"
    class_days = Column(String(60), default="", nullable=False)
    avatar = Column(Text, default="", nullable=False)             # data URL

    is_verified = Column(Boolean, default=False, nullable=False)

    # Admin features (used by the admin panel in the next step)
    role = Column(String(20), default="student", nullable=False)     # student | admin
    status = Column(String(20), default="active", nullable=False)    # active | suspended | terminated
    suspended_until = Column(DateTime, nullable=True)
    last_active_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
