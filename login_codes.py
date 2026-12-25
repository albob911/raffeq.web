"""Short-lived sign-in challenges for one Waitress process."""
import hmac
import json
import secrets
import time
from threading import Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flask import abort


def send_code(token, uid, code):
    payload = {"chat_id": uid, "protect_content": True,
               "parse_mode": "HTML",
               "text": f"🔐 <b>تأكيد الدخول إلى نظرتك</b>\n\nرمزك هو <code>{code}</code>\n"
                       "اكتبه في الموقع خلال ٥ دقائق. ما تشاركوش مع أي حد، حتى فريق نظرتك.\n"
                       "لو ما طلبتش تسجيل الدخول، تجاهل الرسالة."}
    request = Request(f"https://api.telegram.org/bot{token}/sendMessage",
                      data=json.dumps(payload).encode(), headers={"Content-Type":"application/json"})
    try:
        with urlopen(request, timeout=6) as response:
            return json.load(response).get("ok") is True
    except HTTPError as error:
        error.close()
        return "unauthorized" if error.code == 401 else False
    except (OSError, ValueError):
        # Avoid logging Telegram URLs with credentials.
        return False


class Challenges:
    def __init__(self):
        self.pending = {}
        self.last_sent = {}
        self.lock = Lock()

    def issue(self, uid, demo=False):
        now = time.monotonic()
        with self.lock:
            self.pending = {k:v for k,v in self.pending.items() if v["expires"] > now}
            self.last_sent = {k:v for k,v in self.last_sent.items() if now-v < 60}
            if not demo and uid in self.last_sent:
                abort(429)
            self.last_sent[uid] = now
            for old in [k for k,v in self.pending.items() if v["uid"] == uid]:
                del self.pending[old]
            key = secrets.token_urlsafe(32)
            code = f"{secrets.randbelow(1000000):06d}"
            self.pending[key] = dict(uid=uid, code=code, expires=now+300, attempts=5)
            return key, code

    def cancel(self, key):
        with self.lock:
            self.pending.pop(key, None)

    def verify(self, key, code):
        with self.lock:
            challenge = self.pending.get(key)
            if not challenge or time.monotonic() >= challenge["expires"]:
                self.pending.pop(key, None)
                abort(401)
            challenge["attempts"] -= 1
            if not code.isascii() or not hmac.compare_digest(challenge["code"], code):
                if challenge["attempts"] <= 0:
                    del self.pending[key]
                abort(401)
            return self.pending.pop(key)["uid"]
