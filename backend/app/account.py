"""Deleting an account.

Everything personal is erased. The messages the student sent are KEPT for the
people they were sent to (chosen in the design), so the account row is not
removed: it is turned into an anonymous "Deleted student" placeholder with a
random ID. The real Student ID and email become free to use again.
"""
import secrets

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from . import models, security


def erase_account(db: Session, user: models.User) -> str:
    old = user.id
    new = "deleted-" + secrets.token_hex(6)

    # Closing hosted rooms removes their invitations and history. Elsewhere
    # preserve the group conversation under the same anonymous identity as DMs.
    from .rooms import remove_rooms
    hosted = [rid for rid, in db.query(models.StudyRoom.id).filter_by(host=old)]
    remove_rooms(db, hosted)
    db.query(models.RoomMember).filter_by(user_id=old).delete(synchronize_session=False)
    db.query(models.RoomPost).filter_by(sender=old).update({"sender": new}, synchronize_session=False)

    received = db.query(models.Message.id).filter(models.Message.receiver_id == old)
    db.query(models.UnreadMessage).filter(
        models.UnreadMessage.message_id.in_(received)).delete(synchronize_session=False)

    db.query(models.PushSubscription).filter_by(user_id=old).delete(synchronize_session=False)
    user.study = None
    db.flush()  # remove subjects before anonymizing the student's primary key

    # Chats: the other person keeps them, now pointing at the anonymous placeholder.
    db.query(models.Message).filter(models.Message.sender_id == old).update(
        {"sender_id": new}, synchronize_session=False)
    db.query(models.Message).filter(models.Message.receiver_id == old).update(
        {"receiver_id": new}, synchronize_session=False)

    # Friendships are re-keyed so friends still see the conversation.
    rows = db.query(models.Friendship).filter(
        or_(models.Friendship.user_a == old, models.Friendship.user_b == old)).all()
    others = [r.user_b if r.user_a == old else r.user_a for r in rows]
    for r in rows:
        db.delete(r)
    db.flush()
    for other in others:
        a, b = (new, other) if new < other else (other, new)
        db.add(models.Friendship(user_a=a, user_b=b))

    # Everything else tied to this person is simply removed.
    db.query(models.ChatPenalty).filter(models.ChatPenalty.user_id == old).delete(synchronize_session=False)
    db.query(models.VerificationCode).filter(models.VerificationCode.user_id == old).delete(synchronize_session=False)
    db.query(models.Consent).filter(models.Consent.user_id == old).delete(synchronize_session=False)
    db.query(models.FriendRequest).filter(
        or_(models.FriendRequest.sender_id == old, models.FriendRequest.receiver_id == old)).delete(synchronize_session=False)
    # Blocks involving them are removed. Reports ABOUT them are removed (nothing left to act on);
    # reports they filed stay, now pointing at the anonymous placeholder.
    db.query(models.Block).filter(or_(models.Block.blocker_id == old, models.Block.blocked_id == old)).delete(synchronize_session=False)
    db.query(models.Report).filter(models.Report.target_id == old).delete(synchronize_session=False)
    db.query(models.Report).filter(models.Report.reporter_id == old).update({"reporter_id": new}, synchronize_session=False)
    # The activity log must not keep a deleted student's name or ID either.
    db.query(models.ActivityLog).filter(models.ActivityLog.target_id == old).update(
        {"target_id": new, "target_name": "Deleted student"}, synchronize_session=False)
    db.query(models.ActivityLog).filter(models.ActivityLog.actor_id == old).update(
        {"actor_id": new, "actor_name": "Deleted student"}, synchronize_session=False)
    db.query(models.LoginThrottle).filter(
        or_(
            (models.LoginThrottle.kind == "acct") & (models.LoginThrottle.key == old),
            (models.LoginThrottle.kind == "pair") & models.LoginThrottle.key.like(old + "|%"),
        )
    ).delete(synchronize_session=False)
    db.flush()

    # The account row becomes the anonymous placeholder (the primary key changes too).
    db.execute(update(models.User).where(models.User.id == old).values(
        id=new, name="Deleted student", email=f"{new}@deleted.invalid",
        password_hash=security.hash_password(secrets.token_hex(16)),   # nobody knows this
        major="", gender="", free_days="", class_days="", avatar="",
        is_verified=False, role="deleted", status="deleted",
        suspended_until=None, last_active_at=None,
    ))
    db.commit()
    return new
