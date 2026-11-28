import re
from typing import List

from pydantic import BaseModel, field_validator

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _check_password(v: str) -> str:
    if len(v) < 6:
        raise ValueError("Password must be at least 6 characters.")
    return v


class SignupIn(BaseModel):
    id: str
    name: str
    email: str
    password: str

    @field_validator("id", "name")
    @classmethod
    def not_blank(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("This field cannot be empty.")
        return v

    @field_validator("email")
    @classmethod
    def valid_email(cls, v):
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Please enter a valid email address.")
        return v

    @field_validator("password")
    @classmethod
    def valid_password(cls, v):
        return _check_password(v)


class VerifyIn(BaseModel):
    id: str
    code: str


class IdIn(BaseModel):
    id: str


class LoginIn(BaseModel):
    id: str
    password: str


class ForgotRequestIn(BaseModel):
    id: str
    email: str


class ForgotResetIn(BaseModel):
    id: str
    code: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def valid_password(cls, v):
        return _check_password(v)


class ChangePasswordIn(BaseModel):
    code: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def valid_password(cls, v):
        return _check_password(v)


class ProfileIn(BaseModel):
    gender: str
    major: str
    freeDays: List[str] = []
    classDays: List[str] = []
    avatar: str = ""

    @field_validator("avatar")
    @classmethod
    def avatar_ok(cls, v):
        if len(v) > 600_000:
            raise ValueError("Photo is too large (max about 400 KB).")
        if v and not v.startswith("data:image/"):
            raise ValueError("Invalid photo.")
        return v
