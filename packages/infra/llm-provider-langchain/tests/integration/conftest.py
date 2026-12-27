"""通过测试自有的本机服务返回合成的模型响应。"""

from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import SimpleQueue
from threading import Thread

import pytest


@pytest.fixture
def provider_requests() -> SimpleQueue[tuple[str, dict[str, str], bytes]]:
    return SimpleQueue()


@pytest.fixture
def provider_url(
    monkeypatch: pytest.MonkeyPatch,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
    provider_response: bytes,
) -> Iterator[str]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGSMITH_TRACING_V2", "false")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)

    class ProviderHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                self.send_error(411)
                return
            body = self.rfile.read(int(raw_length))
            headers = {name.lower(): value for name, value in self.headers.items()}
            provider_requests.put((self.path, headers, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(provider_response)))
            self.end_headers()
            self.wfile.write(provider_response)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), ProviderHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()
