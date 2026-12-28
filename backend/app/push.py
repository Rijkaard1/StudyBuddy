"""Opt-in Web Push. Only fixed event categories leave the application."""
import base64
import binascii
import json
import logging
import os
import re

import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, safety
from .database import SessionLocal, get_db
from .deps import get_current_user

router = APIRouter(prefix="/push")
log = logging.getLogger(__name__)
# Push delivery makes an outbound HTTP request. Restrict the destination to
# browser push services, even if someone submits a hand-written subscription.
ENDPOINT = re.compile(
    r"https://(?:fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|"
    r"web\.push\.apple\.com|(?:[a-z0-9-]+\.)*notify\.windows\.com)/[A-Za-z0-9_~.:%/?=&+-]+"
)


class PushSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


class Endpoint(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)


class Keys(BaseModel):
    p256dh: str = Field(min_length=87, max_length=88)
    auth: str = Field(min_length=22, max_length=24)


class Subscription(Endpoint):
    keys: Keys


def application_key(db):
    # One durable key per installation, shared by all workers and restarts.
    stored = db.get(models.PushIdentity, 1)
    if stored is None:
        key = Vapid()
        key.generate_keys()
        db.add(models.PushIdentity(id=1, pem=key.private_pem().decode("ascii")))
        try:
            db.commit()
            return key
        except IntegrityError:
            db.rollback()
            stored = db.get(models.PushIdentity, 1)
            if stored is None:
                raise
    return Vapid.from_pem(stored.pem.encode("ascii"))


@router.get("/key")
def public_key(me=Depends(get_current_user), db: Session = Depends(get_db)):
    raw = application_key(db).public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {"key": base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")}


def decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


@router.put("/subscription")
def subscribe(data: Subscription, me=Depends(get_current_user), db: Session = Depends(get_db)):
    if not ENDPOINT.fullmatch(data.endpoint):
        raise HTTPException(422, "This browser’s push service is not supported yet.")
    try:
        key = decode(data.keys.p256dh)
        if len(key) != 65 or len(decode(data.keys.auth)) != 16:
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Invalid subscription keys.")
    row = db.get(models.PushSubscription, data.endpoint)
    if row and row.user_id != me.id:
        raise HTTPException(409, "This subscription belongs to another account. Reconnect this device.")
    if not row:
        if db.query(models.PushSubscription).filter_by(user_id=me.id).count() >= 10:
            raise HTTPException(409, "Turn notifications off on another device first.")
        row = models.PushSubscription(endpoint=data.endpoint, user_id=me.id)
        db.add(row)
    row.p256dh, row.auth = data.keys.p256dh, data.keys.auth
    db.commit()
    return {"enabled": True}


@router.post("/status")
def status(data: Endpoint, me=Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(models.PushSubscription, data.endpoint)
    return {"enabled": bool(row and row.user_id == me.id)}


@router.delete("/subscription")
def unsubscribe(data: Endpoint, me=Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(models.PushSubscription).filter_by(user_id=me.id, endpoint=data.endpoint).delete()
    db.commit()
    return {"enabled": False}


def notify(sender, recipients, kind):
    """Run after commit with a separate DB session. Never log subscription URLs."""
    try:
        with SessionLocal() as db:
            eligible = set(recipients) - {sender} - safety.blocked_with(db, sender)
            devices = (db.query(models.PushSubscription).join(
                models.User, models.User.id == models.PushSubscription.user_id)
                .filter(models.PushSubscription.user_id.in_(eligible),
                        models.User.role == "student", models.User.status == "active",
                        models.User.is_verified.is_(True)).all())
            if not devices:
                return
            key = application_key(db)
            targets = [(d.user_id, {"endpoint": d.endpoint, "keys": {"p256dh": d.p256dh, "auth": d.auth}})
                       for d in devices]
        with PushSession() as session:
            for uid, info in targets:
                if not ENDPOINT.fullmatch(info["endpoint"]):
                    continue
                try:
                    webpush(subscription_info=info, data=json.dumps({"kind": kind}),
                            vapid_private_key=key, timeout=5, ttl=900, requests_session=session,
                            vapid_claims={"sub": os.getenv("VAPID_SUBJECT", "https://rijkaard1.github.io")})
                except WebPushException as exc:
                    if exc.response is not None and exc.response.status_code in (404, 410):
                        with SessionLocal() as db:
                            db.query(models.PushSubscription).filter_by(
                                endpoint=info["endpoint"], user_id=uid).delete()
                            db.commit()
                    else:
                        log.warning("Push provider declined delivery")
                except Exception:
                    log.warning("Device push delivery failed")
    except Exception:
        log.warning("Could not prepare push delivery")
