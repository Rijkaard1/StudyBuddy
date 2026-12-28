import re
from typing import List, Optional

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
    acceptedPrivacy: bool = False      # must be true: "I have read the privacy notice"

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
    subjects: Optional[List[str]] = None  # older clients omit this field
    freeDays: List[str] = []
    classDays: List[str] = []
    avatar: str = ""
    name: Optional[str] = None          # only sent when editing (None = keep the current name)
    removeAvatar: bool = False          # true = go back to the generated initials avatar

    @field_validator("name")
    @classmethod
    def name_ok(cls, v):
        if v is None:
            return v
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name cannot be empty.")
        if len(v) > 120:
            raise ValueError("Name is too long (max 120 characters).")
        return v

    @field_validator("subjects")
    @classmethod
    def subjects_ok(cls, values):
        if values is None:
            return None
        unique = {}
        for value in values:
            subject = " ".join(value.split())
            if not subject or len(subject) > 60 or "," in subject or "\x00" in subject:
                raise ValueError("Each subject needs 1 to 60 characters without commas.")
            unique.setdefault(subject.lower(), subject)
        if len(unique) > 8:
            raise ValueError("Choose up to 8 subjects.")
        return list(unique.values())

    @field_validator("major")
    @classmethod
    def major_ok(cls, v):
        v = v.strip()
        if len(v) > 120:
            raise ValueError("Major is too long (max 120 characters).")
        return v

    @field_validator("avatar")
    @classmethod
    def avatar_ok(cls, v):
        if len(v) > 600_000:
            raise ValueError("Photo is too large (max about 400 KB).")
        if v and not v.startswith("data:image/"):
            raise ValueError("Invalid photo.")
        return v


class DeleteAccountIn(BaseModel):
    password: str
