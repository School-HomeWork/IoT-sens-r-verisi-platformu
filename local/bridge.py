#!/usr/bin/env python3
"""Yerel köprü: AWS IoT kurallarının yerel karşılığı.

Bulutta şu zincir çalışır:

    cihaz -> IoT Core -> IoT kuralı -> Lambda (ingest) -> InfluxDB
                      -> IoT kuralı (WHERE eşik) -> Lambda (alert) -> SNS e-posta

Yerelde IoT Core yerine Mosquitto vardır ve kuralları bu betik taklit eder:
`sensors/+/telemetry` konusuna abone olur, IoT kuralının SQL'inin ürettiği
olayın aynısını kurar ve GERÇEK Lambda kodunu (`functions/ingest/app.py`)
çağırır. Eşik aşımında e-posta yerine konsola uyarı yazar.
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parent.parent
TOPIC_FILTER = "sensors/+/telemetry"


def _load(name: str, path: Path):
    """İki Lambda'nın dosya adı da app.py olduğu için modüller yoldan yüklenir."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ingest = _load("ingest_app", ROOT / "functions" / "ingest" / "app.py")


def rule_event(topic: str, payload: bytes) -> dict:
    """IoT kuralının SELECT ifadesinin ürettiği olayı kurar.

    SELECT *, topic(2) AS device_id, timestamp() AS received_at
    """
    event = json.loads(payload)
    if not isinstance(event, dict):
        raise ValueError("payload bir JSON nesnesi değil")
    event["device_id"] = topic.split("/")[1]  # topic(2)
    event["received_at"] = int(time.time() * 1000)  # timestamp()
    return event


class Bridge:
    def __init__(self, host: str, port: int, temp_max: float, hum_max: float, cooldown_s: int = 60):
        self.host, self.port = host, port
        self.temp_max, self.hum_max, self.cooldown_s = temp_max, hum_max, cooldown_s
        self.written = 0
        self.rejected = 0
        self.alerts: list[dict] = []
        self._last_alert: dict[str, float] = {}
        self.connected = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="local-bridge")
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)

    def _on_connect(self, client, _userdata, _flags, reason_code, _props):
        if reason_code == 0:
            # Abonelik on_connect içinde yapılır ki yeniden bağlanınca da yenilensin.
            client.subscribe(TOPIC_FILTER, qos=1)
            self.connected.set()
            print(f"köprü bağlandı, abone olunan konu: {TOPIC_FILTER}", flush=True)
        else:
            print(f"köprü bağlanamadı: {reason_code}", file=sys.stderr, flush=True)

    def _on_message(self, _client, _userdata, message):
        try:
            event = rule_event(message.topic, message.payload)
        except (ValueError, IndexError) as exc:
            self.rejected += 1
            print(f"bozuk mesaj atlandı ({message.topic}): {exc}", file=sys.stderr, flush=True)
            return

        try:
            result = ingest.lambda_handler(event)
        except Exception as exc:  # InfluxDB kapalıysa köprü çökmesin
            print(f"InfluxDB'ye yazılamadı: {exc}", file=sys.stderr, flush=True)
            return
        if result.get("written"):
            self.written += 1
        else:
            self.rejected += 1

        self._check_threshold(event)

    def _check_threshold(self, event: dict) -> None:
        """İkinci IoT kuralının (WHERE temperature > X OR humidity > Y) karşılığı."""
        temperature, humidity = event.get("temperature"), event.get("humidity")
        over = (isinstance(temperature, (int, float)) and temperature > self.temp_max) or (
            isinstance(humidity, (int, float)) and humidity > self.hum_max
        )
        if not over:
            return
        device_id = event["device_id"]
        now = time.time()
        if now - self._last_alert.get(device_id, 0) < self.cooldown_s:
            return  # bekleme süresi dolmadı
        self._last_alert[device_id] = now
        self.alerts.append(event)
        print(
            f"UYARI: {device_id} eşiği aştı -> {temperature} °C, %{humidity} "
            f"(bulutta bu noktada SNS e-postası gider)",
            flush=True,
        )

    def start(self) -> None:
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

    def stop(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()


def main() -> None:
    bridge = Bridge(
        host=os.environ.get("MQTT_HOST", "localhost"),
        port=int(os.environ.get("MQTT_PORT", "1883")),
        temp_max=float(os.environ.get("TEMP_THRESHOLD", "30")),
        hum_max=float(os.environ.get("HUMIDITY_THRESHOLD", "80")),
        cooldown_s=int(os.environ.get("ALERT_COOLDOWN_SECONDS", "60")),
    )
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    bridge.start()
    while not stop.wait(30):
        print(f"durum: yazılan={bridge.written} reddedilen={bridge.rejected} uyarı={len(bridge.alerts)}", flush=True)
    bridge.stop()


if __name__ == "__main__":
    main()
