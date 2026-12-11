"""The HTTP client, against a local server that speaks both wire formats."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from fakelos.services import llm


class Handler(BaseHTTPRequestHandler):
    received: list = []
    mode = "ok"

    def do_POST(self):  # noqa: N802 (name required by http.server)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.received.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if Handler.mode == "fail":
            self.send_response(500)
            self.end_headers()
            return
        answer = '{"document_type_matches": true}'
        if self.path.endswith("/messages"):
            payload = {"content": [{"type": "text", "text": answer}]}
        else:
            payload = {"choices": [{"message": {"content": answer}}]}
        if Handler.mode == "garbage":
            payload = {"unexpected": True}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture()
def server():
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    Handler.received, Handler.mode = [], "ok"
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_openai_format(app, server):
    app.config.update(AI_PROVIDER="openai", AI_API_KEY="sk-test", AI_MODEL="m1",
                      AI_API_URL=server + "/v1/chat/completions")
    with app.app_context():
        text, duration = llm.complete("σύστημα", "χρήστης")
        assert llm.describe() == {"mode": "llm", "provider": "openai", "model": "m1", "host": "127.0.0.1"}
    sent = Handler.received[0]
    assert json.loads(text) == {"document_type_matches": True} and duration >= 0
    assert sent["headers"]["Authorization"] == "Bearer sk-test"
    assert sent["body"]["temperature"] == 0
    assert [m["role"] for m in sent["body"]["messages"]] == ["system", "user"]
    assert sent["body"]["messages"][1]["content"] == "χρήστης"


def test_anthropic_format(app, server):
    app.config.update(AI_PROVIDER="anthropic", AI_API_KEY="key", AI_MODEL="m2",
                      AI_API_URL=server + "/v1/messages")
    with app.app_context():
        text, _ = llm.complete("σύστημα", "χρήστης")
    sent = Handler.received[0]
    assert json.loads(text) == {"document_type_matches": True}
    assert sent["headers"]["X-Api-Key"] == "key" and sent["body"]["system"] == "σύστημα"


@pytest.mark.parametrize("mode", ["fail", "garbage"])
def test_server_errors_become_llm_errors(app, server, mode):
    Handler.mode = mode
    app.config.update(AI_PROVIDER="openai", AI_API_KEY="k", AI_API_URL=server + "/v1/chat/completions")
    with app.app_context(), pytest.raises(llm.LLMError):
        llm.complete("s", "u")


def test_unreachable_server_becomes_llm_error(app):
    app.config.update(AI_PROVIDER="openai", AI_API_KEY="k", AI_API_URL="http://127.0.0.1:9/v1", AI_TIMEOUT=2)
    with app.app_context(), pytest.raises(llm.LLMError):
        llm.complete("s", "u")


def test_not_configured_without_key_or_with_unknown_provider(app):
    with app.app_context():
        assert not llm.is_configured()
        app.config.update(AI_API_KEY="k", AI_PROVIDER="none")
        assert not llm.is_configured() and llm.describe()["mode"] == "rules"
