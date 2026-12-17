"""Tests for scripts/app_health_checker.py."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scripts import app_health_checker as ahc


class _TestHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/ok":
            body = b"<html><pre>Moo! Fortune favors the tested.</pre></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("X-Received-Host", self.headers.get("Host", ""))
            self.send_header("X-Custom", self.headers.get("X-Test", ""))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/nocontent":
            self.send_response(204)
            self.end_headers()
        elif self.path == "/unhealthy":
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b"Service Unavailable")
        elif self.path == "/slow":
            time.sleep(0.4)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"slow ok")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture()
def test_server() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    yield f"http://{host}:{port}"
    server.shutdown()
    server.server_close()


def test_check_endpoint_200_up(test_server: str) -> None:
    result = ahc.check_endpoint(f"{test_server}/ok")

    assert result["url"] == f"{test_server}/ok"
    assert result["status"] == "up"
    assert result["http_status"] == 200
    assert isinstance(result["latency_ms"], float) and result["latency_ms"] >= 0.0
    assert result["error"] is None
    assert isinstance(result["timestamp"], str) and result["timestamp"]


def test_check_endpoint_503_down(test_server: str) -> None:
    result = ahc.check_endpoint(f"{test_server}/unhealthy")

    assert result["status"] == "down"
    assert result["http_status"] == 503
    assert result["error"] is not None and "503" in result["error"]


def test_check_endpoint_contains_match_and_mismatch(test_server: str) -> None:
    ok_res = ahc.check_endpoint(f"{test_server}/ok", contains="<pre>")
    assert ok_res["status"] == "up"

    bad_res = ahc.check_endpoint(f"{test_server}/ok", contains="MISSING_MARKER")
    assert bad_res["status"] == "down"
    assert bad_res["http_status"] == 200
    assert bad_res["error"] is not None and "MISSING_MARKER" in bad_res["error"]


def test_check_endpoint_custom_headers_and_expected_statuses(test_server: str) -> None:
    res_204 = ahc.check_endpoint(
        f"{test_server}/nocontent",
        expected_statuses=(200, 204),
        headers={"Host": "wisecow.local"},
    )
    assert res_204["status"] == "up"
    assert res_204["http_status"] == 204


def test_check_endpoint_unreachable_port_down() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]

    result = ahc.check_endpoint(f"http://127.0.0.1:{unused_port}/", timeout=1.0)
    assert result["status"] == "down"
    assert result["http_status"] is None
    assert isinstance(result["error"], str) and len(result["error"]) > 0


def test_check_endpoint_timeout_down(test_server: str) -> None:
    result = ahc.check_endpoint(f"{test_server}/slow", timeout=0.05)

    assert result["status"] == "down"
    assert result["http_status"] is None
    assert isinstance(result["error"], str) and len(result["error"]) > 0


def test_check_endpoint_insecure_passes_verify_false(monkeypatch) -> None:
    captured_kwargs: dict = {}

    class FakeResp:
        status_code = 200
        text = "<pre>ok</pre>"

    def fake_get(url: str, **kwargs: object) -> FakeResp:
        captured_kwargs.update(kwargs)
        return FakeResp()

    monkeypatch.setattr(ahc.requests, "get", fake_get)
    result = ahc.check_endpoint(
        "https://wisecow.local/",
        verify_tls=False,
        headers={"Host": "wisecow.local"},
    )

    assert result["status"] == "up"
    assert captured_kwargs["verify"] is False
    assert captured_kwargs["headers"] == {"Host": "wisecow.local"}


def test_check_all_and_cli_json_and_log_file(
    test_server: str, tmp_path: Path, capsys
) -> None:
    log_file = tmp_path / "app_health.log"

    results, code = ahc.check_all(
        [f"{test_server}/ok", f"{test_server}/nocontent"],
        expected_statuses=(200, 204),
        log_file=str(log_file),
    )
    assert code == 0
    assert len(results) == 2
    assert all(r["status"] == "up" for r in results)

    _, fail_code = ahc.check_all([f"{test_server}/ok", f"{test_server}/unhealthy"])
    assert fail_code == 1
    capsys.readouterr()

    cli_ok = ahc.main(
        [
            "--url",
            f"{test_server}/ok",
            "--expected-status",
            "200",
            "--contains",
            "<pre>",
            "--header",
            "Host: wisecow.local",
            "--log-file",
            str(log_file),
            "--json",
        ]
    )
    out = capsys.readouterr().out
    payload = json.loads(out)

    assert cli_ok == 0
    assert payload["overall_status"] == "up"
    assert len(payload["results"]) == 1
    assert payload["results"][0]["status"] == "up"
    assert "UP" in log_file.read_text(encoding="utf-8").upper()

    cli_fail = ahc.main(["--url", f"{test_server}/unhealthy", "--insecure", "--json"])
    out_fail = capsys.readouterr().out
    payload_fail = json.loads(out_fail)

    assert cli_fail == 1
    assert payload_fail["overall_status"] == "down"


def test_check_endpoint_cacert_passes_ca_path(monkeypatch) -> None:
    captured_kwargs: dict = {}

    class FakeResp:
        status_code = 200
        text = "<pre>ok</pre>"

    def fake_get(url: str, **kwargs: object) -> FakeResp:
        captured_kwargs.update(kwargs)
        return FakeResp()

    monkeypatch.setattr(ahc.requests, "get", fake_get)
    exit_code = ahc.main(
        [
            "--url",
            "https://wisecow.local/",
            "--cacert",
            "/tmp/wisecow.crt",
            "--contains",
            "<pre>",
        ]
    )

    assert exit_code == 0
    assert captured_kwargs["verify"] == "/tmp/wisecow.crt"
