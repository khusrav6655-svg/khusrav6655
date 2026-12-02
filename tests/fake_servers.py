"""Имитации Telegram Bot API и Claude API для проверки без интернета.

Они повторяют формат запросов и ответов из официальной документации, но НЕ заменяют проверку с настоящим
Telegram и настоящим ключом Claude.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Server:
    def __init__(self):
        self.lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b"{}"
                try:
                    data = json.loads(raw or b"{}")
                except ValueError:
                    data = {}
                status, payload = outer.handle(self.path, data, dict(self.headers))
                out = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.url = "http://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class FakeTelegram(_Server):
    def __init__(self, username="MironShopTestBot"):
        self.username = username
        self.calls = []       # (method, params)
        self.updates = []     # очередь входящих сообщений
        self._uid = 0
        super().__init__()

    def push(self, chat_id, text=None, contact=None, user_id=None, username="tester"):
        """Имитирует сообщение пользователя боту."""
        with self.lock:
            self._uid += 1
            msg = {"message_id": self._uid, "date": 0, "chat": {"id": chat_id, "type": "private"},
                   "from": {"id": user_id or chat_id, "is_bot": False, "first_name": "Test", "username": username}}
            if text is not None:
                msg["text"] = text
            if contact is not None:
                msg["contact"] = contact
            self.updates.append({"update_id": self._uid, "message": msg})

    def sent(self, chat_id=None):
        with self.lock:
            return [p for m, p in self.calls if m == "sendMessage" and (chat_id is None or str(p.get("chat_id")) == str(chat_id))]

    def handle(self, path, data, headers):
        method = path.rsplit("/", 1)[-1]
        with self.lock:
            self.calls.append((method, data))
            if method == "getMe":
                return 200, {"ok": True, "result": {"id": 1, "is_bot": True, "username": self.username}}
            if method == "getUpdates":
                off = int(data.get("offset") or 0)
                res = [u for u in self.updates if u["update_id"] >= off]
                return 200, {"ok": True, "result": res}
            return 200, {"ok": True, "result": {"message_id": 1}}


class FakeAnthropic(_Server):
    """Отдаёт заранее заготовленные ответы по очереди. script — список словарей-ответов (content, stop_reason)."""

    def __init__(self):
        self.requests = []
        self.script = []
        super().__init__()

    def handle(self, path, data, headers):
        with self.lock:
            self.requests.append({"path": path, "body": data, "headers": headers})
            if self.script:
                resp = self.script.pop(0)
            else:
                resp = {"content": [{"type": "text", "text": "ОК"}], "stop_reason": "end_turn"}
        resp = dict(resp)
        resp.setdefault("id", "msg_fake")
        resp.setdefault("type", "message")
        resp.setdefault("role", "assistant")
        resp.setdefault("model", data.get("model", "fake"))
        resp.setdefault("usage", {"input_tokens": 10, "output_tokens": 10})
        return 200, resp


class FakeMail(_Server):
    """Имитация почтовых API (Brevo: POST /v3/smtp/email, Resend: POST /emails). Хранит «отправленные» письма."""
    def __init__(self):
        self.mails = []
        self.fail = False
        super().__init__()

    def handle(self, path, data, headers):
        with self.lock:
            if self.fail:
                return 500, {"message": "boom"}
            if path == "/v3/smtp/email":
                self.mails.append({"provider": "brevo", "to": data["to"][0]["email"], "subject": data.get("subject"),
                                   "text": data.get("textContent"), "from": data["sender"]["email"],
                                   "key": headers.get("api-key")})
                return 201, {"messageId": "<x@brevo>"}
            if path == "/emails":
                self.mails.append({"provider": "resend", "to": data["to"][0], "subject": data.get("subject"),
                                   "text": data.get("text"), "from": data["from"],
                                   "key": headers.get("Authorization")})
                return 200, {"id": "x"}
            return 404, {}

    def last_code(self, to=None):
        import re
        with self.lock:
            for m in reversed(self.mails):
                if to is None or m["to"] == to:
                    return re.search(r"\b(\d{6})\b", m["text"]).group(1)
        return None
