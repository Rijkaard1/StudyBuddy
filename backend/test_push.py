"""Offline Web Push tests. Run from backend with python -m unittest test_push."""
import base64
import os
import unittest
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from requests import Response
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import account, chat, models, push, rooms
from app.database import Base


class PushTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine)
        self.db = self.sessions()
        self.addCleanup(engine.dispose)
        self.addCleanup(self.db.close)
        for uid in ("a", "b", "c"):
            self.db.add(models.User(id=uid, name=uid, email=uid + "@example.org",
                                    password_hash="unused", is_verified=True))
        self.db.commit()
        self.a, self.b, self.c = [self.db.get(models.User, uid) for uid in ("a", "b", "c")]
        self.endpoint = "https://fcm.googleapis.com/fcm/send/offline-test"
        raw = push.public_key(self.a, self.db)["key"]
        self.data = push.Subscription(endpoint=self.endpoint, keys={
            "p256dh": raw, "auth": base64.urlsafe_b64encode(os.urandom(16)).decode().rstrip("=")})
        self.tasks = BackgroundTasks()

    def test_key_persists(self):
        with self.sessions() as db:
            key = push.public_key(self.b, db)
        self.assertEqual(key, push.public_key(self.a, self.db))
        self.assertEqual(len(push.decode(key["key"])), 65)
        self.assertEqual(set(key), {"key"})

    def test_subscribe_and_remove(self):
        for _ in range(2):
            push.subscribe(self.data, self.b, self.db)
        self.assertEqual(self.db.query(models.PushSubscription).count(), 1)
        with self.assertRaises(HTTPException):
            push.subscribe(self.data, self.a, self.db)
        push.unsubscribe(self.data, self.a, self.db)
        self.assertFalse(push.status(self.data, self.a, self.db)["enabled"])
        self.assertTrue(push.status(self.data, self.b, self.db)["enabled"])
        push.unsubscribe(self.data, self.b, self.db)
        self.assertFalse(push.status(self.data, self.b, self.db)["enabled"])

    def test_validate(self):
        for endpoint in ("http://fcm.googleapis.com/test", "https://example.org/foo",
                         "https://fcm.googleapis.com.example.org/test"):
            with self.assertRaises(HTTPException):
                push.subscribe(self.data.model_copy(update={"endpoint": endpoint}), self.b, self.db)
        self.data.keys.auth = "!" * 22
        with self.assertRaises(HTTPException):
            push.subscribe(self.data, self.b, self.db)

    def test_delivery_and_expiry(self):
        push.subscribe(self.data, self.b, self.db)
        response = Response()
        response.status_code, response._content = 201, b""
        with patch.object(push, "SessionLocal", self.sessions), patch(
                "requests.Session.post", return_value=response) as send:
            push.notify("a", ["b"], "message")
            send.assert_called_once()
            options = send.call_args.kwargs
            self.assertFalse(options["allow_redirects"])
            self.assertNotIn(b"message", options["data"])
            self.assertTrue(any(k.lower() == "authorization" for k in options["headers"]))
            response.status_code = 503
            push.notify("a", ["b"], "room")
            self.assertTrue(push.status(self.data, self.b, self.db)["enabled"])
            response.status_code = 410
            push.notify("a", ["b"], "room")
            self.db.expire_all()
            self.assertFalse(push.status(self.data, self.b, self.db)["enabled"])

    def test_privacy(self):
        push.subscribe(self.data, self.b, self.db)
        with patch.object(push, "SessionLocal", self.sessions), patch.object(push, "webpush") as send:
            push.notify("b", ["b"], "message")
            self.b.status = "suspended"
            self.db.commit()
            push.notify("a", ["b"], "message")
            self.b.status = "active"
            self.db.add(models.Block(blocker_id="b", blocked_id="a"))
            self.db.commit()
            push.notify("a", ["b"], "message")
            send.assert_not_called()
        account.erase_account(self.db, self.b)
        self.assertEqual(self.db.query(models.PushSubscription).count(), 0)

    def test_event_targets(self):
        for _ in range(2):
            chat.add_friend("b", self.tasks, self.a, self.db)
        chat.accept_request("a", self.b, self.db)
        chat.send("b", chat.SendIn(type="text", content="private"), self.tasks, self.a, self.db)
        rid = rooms.create(rooms.RoomIn(title="private", friends=["b"]), self.tasks, self.a, self.db)["id"]
        rooms.join(rid, self.b, self.db)
        rooms.post(rid, rooms.PostIn(content="private"), self.tasks, self.a, self.db)
        self.assertEqual([task.args[2] for task in self.tasks.tasks],
                         ["request", "message", "invitation", "room"])
        for task in self.tasks.tasks:
            self.assertEqual(set(task.args[1]) - {"a"}, {"b"})
            self.assertNotIn("private", str(task.args))


if __name__ == "__main__":
    unittest.main()
