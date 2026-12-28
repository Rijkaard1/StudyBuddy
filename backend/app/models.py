import datetime as dt

from sqlalchemy import JSON, BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import relationship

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

    # Store optional subjects separately so create_all also upgrades existing databases.
    study = relationship("StudySubjects", uselist=False, lazy="joined", cascade="all, delete-orphan")


class StudySubjects(Base):
    __tablename__ = "study_subjects"

    user_id = Column(String(32), ForeignKey("users.id"), primary_key=True)
    subjects = Column(JSON, nullable=False)


class Friendship(Base):
    """One row per friend pair; user_a < user_b so a pair is stored once."""
    __tablename__ = "friendships"

    user_a = Column(String(32), primary_key=True)
    user_b = Column(String(32), primary_key=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class FriendRequest(Base):
    """sender_id asked receiver_id to connect. A declined request stays (silently) so the
    sender can't spam: they may ask again after a cool-down."""
    __tablename__ = "friend_requests"

    sender_id = Column(String(32), primary_key=True)
    receiver_id = Column(String(32), primary_key=True, index=True)
    status = Column(String(10), default="pending", nullable=False)   # pending | declined
    created_at = Column(DateTime, default=utcnow, nullable=False)    # when last (re)sent
    responded_at = Column(DateTime, nullable=True)


class UnreadMessage(Base):
    """Only new messages get a marker, so existing history starts as read."""
    __tablename__ = "unread_messages"

    message_id = Column(BigInteger, primary_key=True, autoincrement=False)


class Message(Base):
    __tablename__ = "messages"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    sender_id = Column(String(32), nullable=False)
    receiver_id = Column(String(32), nullable=False)
    type = Column(String(10), nullable=False)          # text | gif | voice
    content = Column(Text, nullable=False)             # text, or a data URL for gif/voice
    created_at = Column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (
        Index("ix_messages_pair", "sender_id", "receiver_id", "id"),
        Index("ix_messages_receiver", "receiver_id", "id"),
    )


class PushIdentity(Base):
    __tablename__ = "push_identity"

    id = Column(Integer, primary_key=True)
    pem = Column(Text, nullable=False)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    endpoint = Column(String(2048), primary_key=True)
    user_id = Column(String(32), nullable=False, index=True)
    p256dh = Column(String(88), nullable=False)
    auth = Column(String(24), nullable=False)


class StudyRoom(Base):
    __tablename__ = "study_rooms"

    id = Column(Integer, primary_key=True, autoincrement=True)
    host = Column(String(32), nullable=False, index=True)
    title = Column(String(80), nullable=False)
    starts = Column(DateTime)  # UTC, null for ongoing rooms
    minutes = Column(Integer)
    place = Column(String(120), nullable=False)
    __table_args__ = {"sqlite_autoincrement": True}


class RoomMember(Base):
    __tablename__ = "room_members"

    room_id = Column(Integer, ForeignKey("study_rooms.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(String(32), primary_key=True, index=True)
    joined = Column(Boolean, nullable=False, default=False)


class RoomPost(Base):
    __tablename__ = "room_posts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    room_id = Column(Integer, ForeignKey("study_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    sender = Column(String(32), nullable=False, index=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ChatPenalty(Base):
    """Moderation strikes and chat suspensions (separate from account status)."""
    __tablename__ = "chat_penalties"

    user_id = Column(String(32), primary_key=True)
    violations = Column(Integer, default=0, nullable=False)
    suspended_until = Column(DateTime, nullable=True)


class VerificationCode(Base):
    """One-time email codes. Only a keyed hash of the code is stored."""
    __tablename__ = "verification_codes"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    user_id = Column(String(32), nullable=False, index=True)
    purpose = Column(String(20), nullable=False)        # signup | reset | change
    code_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    used = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class LoginThrottle(Base):
    """Wrong-password counters used to limit login attempts (see throttle.py)."""
    __tablename__ = "login_throttle"

    kind = Column(String(8), primary_key=True)          # pair | ip | acct
    key = Column(String(120), primary_key=True)
    fails = Column(Integer, default=0, nullable=False)
    lockouts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime, nullable=True)
    last_fail_at = Column(DateTime, nullable=True)


class Consent(Base):
    """When a student accepted which version of the privacy notice."""
    __tablename__ = "consents"

    user_id = Column(String(32), primary_key=True)
    version = Column(String(20), nullable=False)
    accepted_at = Column(DateTime, default=utcnow, nullable=False)


class ActivityLog(Base):
    """Admin actions and security events (see activity.py)."""
    __tablename__ = "activity_log"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    actor_id = Column(String(32), nullable=True)
    actor_name = Column(String(120), default="", nullable=False)
    action = Column(String(30), nullable=False, index=True)
    target_id = Column(String(32), nullable=True, index=True)
    target_name = Column(String(120), default="", nullable=False)
    details = Column(String(200), default="", nullable=False)


class Block(Base):
    """blocker_id has blocked blocked_id: they are hidden from each other (see safety.py)."""
    __tablename__ = "blocks"

    blocker_id = Column(String(32), primary_key=True)
    blocked_id = Column(String(32), primary_key=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class Report(Base):
    """A student reporting another student to the administrator."""
    __tablename__ = "reports"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    reporter_id = Column(String(32), nullable=False, index=True)
    target_id = Column(String(32), nullable=False, index=True)
    reason = Column(String(30), nullable=False)
    note = Column(String(500), default="", nullable=False)
    evidence = Column(Text, default="[]", nullable=False)        # JSON: the last 10 chat messages
    status = Column(String(12), default="open", nullable=False)  # open | resolved | dismissed
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    handled_at = Column(DateTime, nullable=True)
    handled_by = Column(String(32), nullable=True)
