"""Ingest Lambda'sının birim testleri (InfluxDB yerine sahte HTTP sunucusu)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
from conftest import load_module

app = load_module("ingest_app", "functions/ingest/app.py")

NOW = 1_767_000_000_500
EVENT = {
    "device_id": "dev-01",
    "location": "sera-1",
    "temperature": 23.4,
    "humidity": 51.2,
    "ts": NOW - 180,
    "seq": 7,
    "received_at": NOW - 20,
}


class FakeInflux:
    """/api/v2/write isteklerini kaydeden küçük bir sunucu."""

    def __init__(self, status=204):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                url = urlparse(self.path)
                outer.requests.append(
                    {"path": url.path, "query": parse_qs(url.query), "auth": self.headers.get("Authorization"), "body": body}
                )
                self.send_response(status)
                self.end_headers()
                if status >= 400:
                    self.wfile.write(b'{"message":"boom"}')

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def influx(monkeypatch):
    fake = FakeInflux()
    monkeypatch.setenv("INFLUX_URL", fake.url + "/")
    monkeypatch.setenv("INFLUX_ORG", "iot")
    monkeypatch.setenv("INFLUX_BUCKET", "sensors")
    monkeypatch.setenv("INFLUX_TOKEN", "test-token")
    yield fake
    fake.close()


def test_line_protocol_full_event():
    line = app.to_line_protocol(EVENT, now_ms=NOW)
    assert line == (
        "sensor_readings,device_id=dev-01,location=sera-1 "
        f"temperature=23.4,humidity=51.2,latency_ms=180i,seq=7i {NOW - 180}"
    )


def test_line_protocol_integer_values_are_written_as_floats():
    """InfluxDB'de alan tipi ilk yazmada sabitlenir; 23 ile 23.4 aynı tipte olmalı."""
    line = app.to_line_protocol({**EVENT, "temperature": 23, "humidity": 50}, now_ms=NOW)
    assert "temperature=23.0,humidity=50.0" in line


def test_line_protocol_escapes_tag_values():
    line = app.to_line_protocol({**EVENT, "location": "sera 1,kat=2"}, now_ms=NOW)
    assert r"location=sera\ 1\,kat\=2" in line


def test_missing_device_timestamp_falls_back_to_cloud_time():
    event = {k: v for k, v in EVENT.items() if k != "ts"}
    assert app.to_line_protocol(event, now_ms=NOW).endswith(f" {NOW - 20}")


def test_absurd_latency_is_not_written():
    line = app.to_line_protocol({**EVENT, "ts": NOW + 60_000}, now_ms=NOW)  # cihaz saati ileride
    assert "latency_ms" not in line


@pytest.mark.parametrize(
    "patch",
    [
        {"temperature": "23.4"},
        {"temperature": None},
        {"temperature": True},
        {"temperature": float("nan")},
        {"temperature": 500},
        {"humidity": -1},
        {"humidity": 101},
        {"device_id": "dev 01"},
        {"device_id": "a,b=c"},
        {"device_id": ""},
        {"device_id": None},
    ],
)
def test_invalid_readings_are_rejected(patch):
    with pytest.raises(app.InvalidReading):
        app.to_line_protocol({**EVENT, **patch}, now_ms=NOW)


def test_handler_writes_to_influx(influx):
    assert app.lambda_handler(dict(EVENT)) == {"written": 1}
    (request,) = influx.requests
    assert request["path"] == "/api/v2/write"
    assert request["query"] == {"org": ["iot"], "bucket": ["sensors"], "precision": ["ms"]}
    assert request["auth"] == "Token test-token"
    assert request["body"].startswith("sensor_readings,device_id=dev-01,location=sera-1 temperature=23.4,humidity=51.2")


def test_handler_drops_invalid_reading_without_calling_influx(influx, capsys):
    result = app.lambda_handler({**EVENT, "temperature": "sıcak"})
    assert result["written"] == 0
    assert influx.requests == []
    assert json.loads(capsys.readouterr().out)["level"] == "WARN"


def test_handler_raises_when_influx_fails(monkeypatch):
    fake = FakeInflux(status=500)
    monkeypatch.setenv("INFLUX_URL", fake.url)
    monkeypatch.setenv("INFLUX_ORG", "iot")
    monkeypatch.setenv("INFLUX_BUCKET", "sensors")
    monkeypatch.setenv("INFLUX_TOKEN", "t")
    try:
        with pytest.raises(Exception):  # hata yukarı taşınmalı ki Lambda yeniden denesin
            app.lambda_handler(dict(EVENT))
    finally:
        fake.close()
