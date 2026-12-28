#!/usr/bin/env python3
"""Sanal IoT sensör filosu: ölçümleri MQTT ile yayınlar.

İki modda çalışır:

  local : Şifresiz MQTT (1883) ile yerel Mosquitto broker'ına bağlanır.
  aws   : TLS (8883) ve cihaza özel X.509 sertifikası ile AWS IoT Core'a bağlanır.

Her sanal cihaz kendi MQTT bağlantısını açar ve yalnızca kendi konusuna
(`sensors/<cihaz>/telemetry`) yayın yapar. AWS tarafındaki IoT politikası da
tam olarak buna izin verir.

Örnekler:
  python simulator/simulator.py --mode local --host localhost --devices 3
  python simulator/simulator.py --mode aws --host xxxx-ats.iot.eu-central-1.amazonaws.com \\
      --cert-dir certs --devices 3 --spike-device dev-02 --spike-after 60 --spike-duration 45
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import ssl
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import SensorModel, build_fleet, topic_for  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    env = os.environ
    p = argparse.ArgumentParser(description="Sanal sıcaklık/nem sensörü simülatörü")
    p.add_argument("--mode", choices=["local", "aws"], default=env.get("SIM_MODE", "local"))
    p.add_argument("--host", default=env.get("MQTT_HOST", "localhost"), help="Broker adresi veya IoT Core uç noktası")
    p.add_argument("--port", type=int, default=None, help="Varsayılan: local=1883, aws=8883")
    p.add_argument("--devices", type=int, default=int(env.get("SIM_DEVICES", "3")), help="Sanal cihaz sayısı")
    p.add_argument("--interval", type=float, default=float(env.get("SIM_INTERVAL", "5")), help="Ölçüm aralığı (saniye)")
    p.add_argument("--duration", type=float, default=0, help="Toplam çalışma süresi (saniye); 0 = süresiz")
    p.add_argument("--cert-dir", default=env.get("CERT_DIR", "certs"), help="aws modu: certs/<cihaz>/certificate.pem + private.key")
    p.add_argument("--ca", default=env.get("CA_FILE"), help="aws modu: Amazon Root CA dosyası (boşsa sistem CA deposu)")
    p.add_argument("--spike-device", default=env.get("SPIKE_DEVICE"), help="Eşik aşımı demosu yapılacak cihaz (örn. dev-02)")
    p.add_argument("--spike-after", type=float, default=60, help="Demo kaç saniye sonra başlasın")
    p.add_argument("--spike-duration", type=float, default=45, help="Demo kaç saniye sürsün")
    p.add_argument("--seed", type=int, default=None, help="Tekrarlanabilir değerler için rastgelelik tohumu")
    args = p.parse_args(argv)
    if args.port is None:
        args.port = 8883 if args.mode == "aws" else 1883
    if args.devices < 1:
        p.error("--devices en az 1 olmalı")
    if args.interval <= 0:
        p.error("--interval sıfırdan büyük olmalı")
    return args


class Stats:
    """Broker tarafından onaylanan (PUBACK) mesaj sayısı; iş parçacıkları arası güvenli."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.acked = 0

    def ack(self) -> None:
        with self._lock:
            self.acked += 1


def certificate_files(device_id: str, args: argparse.Namespace) -> tuple[Path, Path]:
    """Cihazın sertifika ve özel anahtar dosyalarını döndürür; eksikse anlaşılır hata verir."""
    cert = Path(args.cert_dir) / device_id / "certificate.pem"
    key = Path(args.cert_dir) / device_id / "private.key"
    for f in (cert, key):
        if not f.is_file():
            raise FileNotFoundError(f"{f} bulunamadı. Önce scripts/provision_devices.sh çalıştırın.")
    return cert, key


def make_client(device_id: str, args: argparse.Namespace, stats: Stats, connected: threading.Event) -> mqtt.Client:
    """Bir cihaz için MQTT istemcisi oluşturur.

    client_id cihaz adına eşittir: IoT Core politikası bağlantıya yalnızca
    client_id == Thing adı olduğunda izin verir.
    """
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=device_id, protocol=mqtt.MQTTv311)

    if args.mode == "aws":
        cert, key = certificate_files(device_id, args)
        client.tls_set(
            ca_certs=args.ca,  # None ise sistemin güvendiği kök sertifikalar kullanılır
            certfile=str(cert),
            keyfile=str(key),
            tls_version=ssl.PROTOCOL_TLS_CLIENT,
        )

    def on_connect(_c, _u, _flags, reason_code, _props):
        if reason_code == 0:
            connected.set()
            print(f"[{device_id}] bağlandı", flush=True)
        else:
            print(f"[{device_id}] bağlantı reddedildi: {reason_code}", file=sys.stderr, flush=True)

    def on_disconnect(_c, _u, _flags, reason_code, _props):
        if reason_code != 0:
            print(f"[{device_id}] bağlantı koptu ({reason_code}), yeniden denenecek", file=sys.stderr, flush=True)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    # QoS 1'de broker her mesajı PUBACK ile onaylar; teslim edilenler burada sayılır.
    client.on_publish = lambda *_: stats.ack()
    # Bağlantı koparsa 1 sn'den başlayıp 30 sn'ye kadar artan aralıklarla yeniden dener.
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def is_spiking(device_id: str, elapsed_s: float, args: argparse.Namespace) -> bool:
    """Bu cihaz şu anda yapay sıcaklık artışı (demo) penceresinde mi?"""
    if not args.spike_device or device_id != args.spike_device:
        return False
    return args.spike_after <= elapsed_s < args.spike_after + args.spike_duration


def run(args: argparse.Namespace, stop: threading.Event | None = None) -> int:
    """Simülatörü çalıştırır; broker'ın onayladığı mesaj sayısını döndürür."""
    stop = stop or threading.Event()
    fleet: list[SensorModel] = build_fleet(args.devices, seed=args.seed)

    # Hiçbir bağlantı açılmadan önce tüm sertifikalar denetlenir; böylece eksik
    # dosya yüzünden yarım kalmış bağlantılar arkada açık kalmaz.
    if args.mode == "aws":
        for sensor in fleet:
            certificate_files(sensor.device_id, args)

    stats = Stats()
    clients: dict[str, mqtt.Client] = {}
    connected: dict[str, threading.Event] = {}
    for sensor in fleet:
        connected[sensor.device_id] = threading.Event()
        client = make_client(sensor.device_id, args, stats, connected[sensor.device_id])
        client.connect_async(args.host, args.port, keepalive=60)
        client.loop_start()  # ağ trafiği arka plan iş parçacığında yürür
        clients[sensor.device_id] = client

    # Yayına başlamadan önce bağlantıların kurulması beklenir (en çok 15 sn).
    deadline = time.time() + 15
    for device_id, event in connected.items():
        while not event.is_set() and time.time() < deadline and not stop.is_set():
            event.wait(0.1)
        if not event.is_set():
            print(f"[{device_id}] henüz bağlanamadı; mesajlar bağlanınca gönderilecek", file=sys.stderr, flush=True)

    print(
        f"{len(fleet)} cihaz -> {args.host}:{args.port} ({args.mode}), "
        f"aralık {args.interval:g} sn. Durdurmak için Ctrl+C.",
        flush=True,
    )

    started = time.time()
    last_info: dict[str, mqtt.MQTTMessageInfo] = {}
    try:
        while not stop.is_set():
            tick = time.time()
            elapsed = tick - started
            if args.duration and elapsed >= args.duration:
                break

            for sensor in fleet:
                spike = is_spiking(sensor.device_id, elapsed, args)
                reading = sensor.read(time.time(), spike=spike)
                # QoS 1: broker mesajı aldığını onaylar (en az bir kez teslim).
                info = clients[sensor.device_id].publish(
                    topic_for(sensor.device_id), json.dumps(reading), qos=1
                )
                last_info[sensor.device_id] = info
                tag = "  << DEMO: eşik aşımı" if spike else ""
                print(
                    f"[{sensor.device_id}] {reading['temperature']:6.2f} °C  "
                    f"{reading['humidity']:6.2f} %  seq={reading['seq']}{tag}",
                    flush=True,
                )

            # Döngü süresini hesaba katarak sabit aralık korunur.
            stop.wait(max(0.0, args.interval - (time.time() - tick)))
    finally:
        for device_id, client in clients.items():
            # Son QoS 1 mesajının broker tarafından onaylanması kısa süre beklenir.
            info = last_info.get(device_id)
            if info is not None:
                try:
                    info.wait_for_publish(timeout=3)
                except (RuntimeError, ValueError):
                    pass  # bağlantı hiç kurulamadıysa beklenecek bir şey yok
            client.disconnect()
            client.loop_stop()
    print(f"Durdu. Broker tarafından onaylanan mesaj: {stats.acked}", flush=True)
    return stats.acked


def main() -> None:
    args = parse_args()
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    run(args, stop)


if __name__ == "__main__":
    main()
