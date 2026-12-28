"""Uçtan uca test: simülatör -> gerçek MQTT broker -> köprü -> Lambda kodu -> (sahte) InfluxDB.

Docker gerektirmez. Broker olarak saf Python `amqtt` kullanılır; InfluxDB'nin
yerini yazma isteklerini kaydeden küçük bir HTTP sunucusu alır. Böylece MQTT
bağlantısı, konu yapısı, QoS 1 teslimatı, kural olayı ve line protocol çıktısı
tek testte birlikte doğrulanır.
"""

import asyncio
import socket
import threading
import time

import pytest

pytest.importorskip("amqtt")

from amqtt.broker import Broker  # noqa: E402

import bridge as bridge_module  # noqa: E402
import simulator  # noqa: E402
from test_ingest import FakeInflux  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BrokerThread:
    """amqtt broker'ını kendi olay döngüsünde, arka plan iş parçacığında çalıştırır."""

    def __init__(self, port: int):
        self.port = port
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.broker = None

    def _run(self):
        asyncio.set_event_loop(self.loop)

        async def start():
            self.broker = Broker(
                {
                    "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{self.port}"}},
                    "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
                }
            )
            await self.broker.start()
            self.ready.set()

        self.loop.run_until_complete(start())
        self.loop.run_forever()

    def start(self):
        self.thread.start()
        assert self.ready.wait(10), "broker başlamadı"

    def stop(self):
        asyncio.run_coroutine_threadsafe(self.broker.shutdown(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


def wait_until(condition, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def stack(monkeypatch):
    port = free_port()
    broker = BrokerThread(port)
    broker.start()
    influx = FakeInflux()
    monkeypatch.setenv("INFLUX_URL", influx.url)
    monkeypatch.setenv("INFLUX_ORG", "iot")
    monkeypatch.setenv("INFLUX_BUCKET", "sensors")
    monkeypatch.setenv("INFLUX_TOKEN", "e2e-token")
    bridge = bridge_module.Bridge("127.0.0.1", port, temp_max=30, hum_max=80, cooldown_s=60)
    bridge.start()
    assert bridge.connected.wait(10), "köprü broker'a bağlanamadı"
    yield port, bridge, influx
    bridge.stop()
    influx.close()
    broker.stop()


def test_readings_flow_from_simulator_to_influx_and_spike_raises_one_alert(stack):
    port, bridge, influx = stack
    args = simulator.parse_args(
        [
            "--mode", "local", "--host", "127.0.0.1", "--port", str(port),
            "--devices", "3", "--interval", "0.2", "--duration", "2.5", "--seed", "1",
            "--spike-device", "dev-02", "--spike-after", "1.0", "--spike-duration", "1.0",
        ]
    )
    published = simulator.run(args)
    assert published >= 30  # 3 cihaz x ~12 tur

    assert wait_until(lambda: bridge.written == published), (bridge.written, published)
    assert bridge.rejected == 0

    lines = [r["body"] for r in influx.requests]
    assert len(lines) == published
    assert all(r["auth"] == "Token e2e-token" for r in influx.requests)

    # Her cihazın verisi ulaştı ve sıra numaraları eksiksiz (mesaj kaybı yok).
    for device in ("dev-01", "dev-02", "dev-03"):
        mine = [l for l in lines if f"device_id={device}," in l]
        seqs = sorted(int(l.split("seq=")[1].split("i")[0]) for l in mine)
        assert seqs == list(range(1, len(seqs) + 1)), (device, seqs)

    # Yalnızca dev-02 eşiği aştı; bekleme süresi sayesinde tek uyarı üretildi.
    assert [a["device_id"] for a in bridge.alerts] == ["dev-02"]
    assert bridge.alerts[0]["temperature"] > 30


def test_malformed_payload_is_rejected_and_bridge_keeps_working(stack):
    import paho.mqtt.client as mqtt

    port, bridge, influx = stack
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="bozuk-cihaz")
    client.connect("127.0.0.1", port)
    client.loop_start()
    client.publish("sensors/dev-09/telemetry", "json değil", qos=1).wait_for_publish(5)
    client.publish("sensors/dev-09/telemetry", '{"temperature": "sıcak", "humidity": 40}', qos=1).wait_for_publish(5)
    client.publish("sensors/dev-09/telemetry", '{"temperature": 21.5, "humidity": 40}', qos=1).wait_for_publish(5)
    client.loop_stop()
    client.disconnect()

    assert wait_until(lambda: bridge.written == 1 and bridge.rejected == 2), (bridge.written, bridge.rejected)
    assert len(influx.requests) == 1
    assert "device_id=dev-09 temperature=21.5,humidity=40.0" in influx.requests[0]["body"]
