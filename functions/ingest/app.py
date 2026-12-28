"""Lambda: IoT Core'dan gelen telemetriyi InfluxDB'ye yazar.

Tetikleyici: IoT kuralı `iot_sensor_telemetry_to_influx`

    SELECT *, topic(2) AS device_id, timestamp() AS received_at
    FROM 'sensors/+/telemetry'

Kural her MQTT mesajı için bu fonksiyonu çağırır. Fonksiyon mesajı doğrular,
InfluxDB "line protocol" satırına çevirir ve HTTP API ile yazar.

Yalnızca standart kütüphane kullanılır (urllib); bu sayede Lambda'ya ek
paket yüklemek gerekmez. Aynı kod yerel modda `local/bridge.py` tarafından da
çağrılır, yani yerelde test edilen kod ile bulutta çalışan kod aynıdır.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

MEASUREMENT = "sensor_readings"

# Sensörün fiziksel sınırları; dışındaki değerler bozuk veri sayılıp reddedilir.
LIMITS = {"temperature": (-40.0, 85.0), "humidity": (0.0, 100.0)}

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class InvalidReading(ValueError):
    """Mesaj beklenen biçimde değil; yeniden denemek işe yaramaz."""


def _config() -> dict:
    return {
        "url": os.environ["INFLUX_URL"].rstrip("/"),
        "org": os.environ["INFLUX_ORG"],
        "bucket": os.environ["INFLUX_BUCKET"],
        "token": os.environ["INFLUX_TOKEN"],
        "timeout": float(os.environ.get("INFLUX_TIMEOUT", "5")),
    }


def _number(event: dict, name: str) -> float:
    value = event.get(name)
    # bool, int'in alt sınıfıdır; True/False sayı olarak kabul edilmemeli.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidReading(f"'{name}' sayı olmalı: {value!r}")
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        raise InvalidReading(f"'{name}' sonlu bir sayı olmalı")
    low, high = LIMITS[name]
    if not low <= value <= high:
        raise InvalidReading(f"'{name}' aralık dışında ({low}..{high}): {value}")
    return value


def _escape_tag(value: str) -> str:
    """Line protocol etiket değerlerinde virgül, eşittir ve boşluk kaçırılır."""
    return value.replace("\\", "\\\\").replace(",", "\\,").replace("=", "\\=").replace(" ", "\\ ")


def to_line_protocol(event: dict, now_ms: int | None = None) -> str:
    """Bir IoT kuralı olayını InfluxDB line protocol satırına çevirir.

    Örnek çıktı:
        sensor_readings,device_id=dev-01,location=sera-1 temperature=23.4,humidity=51.2,latency_ms=180i 1767000000000
    """
    if not isinstance(event, dict):
        raise InvalidReading("olay bir JSON nesnesi olmalı")

    # device_id, payload'dan değil MQTT konusundan (topic(2)) gelir. Cihaz kendi
    # konusundan başka yere yayın yapamadığı için başka cihaz gibi davranamaz.
    device_id = event.get("device_id")
    if not isinstance(device_id, str) or not DEVICE_ID_RE.match(device_id):
        raise InvalidReading(f"geçersiz device_id: {device_id!r}")

    temperature = _number(event, "temperature")
    humidity = _number(event, "humidity")

    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    ts = event.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts <= 0:
        ts = event.get("received_at") or now_ms  # cihaz saat göndermediyse bulut saati
    ts = int(ts)

    tags = [f"device_id={_escape_tag(device_id)}"]
    location = event.get("location")
    if isinstance(location, str) and location.strip():
        tags.append(f"location={_escape_tag(location.strip()[:64])}")

    fields = [f"temperature={temperature}", f"humidity={humidity}"]

    # Uçtan uca gecikme: cihazın ölçüm anı ile Lambda'nın yazma anı arasındaki fark.
    latency = now_ms - ts
    if 0 <= latency < 3_600_000:  # saat hatası varsa anlamsız değerleri yazma
        fields.append(f"latency_ms={latency}i")

    seq = event.get("seq")
    if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0:
        fields.append(f"seq={seq}i")

    return f"{MEASUREMENT},{','.join(tags)} {','.join(fields)} {ts}"


def write_to_influx(line: str, cfg: dict) -> None:
    query = urllib.parse.urlencode({"org": cfg["org"], "bucket": cfg["bucket"], "precision": "ms"})
    request = urllib.request.Request(
        f"{cfg['url']}/api/v2/write?{query}",
        data=line.encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Token {cfg['token']}",
            "Content-Type": "text/plain; charset=utf-8",
        },
    )
    # Başarılı yazmada InfluxDB 204 döner. 4xx/5xx durumunda urlopen HTTPError
    # fırlatır; hata yukarı taşınır. IoT kuralı Lambda'yı asenkron çağırdığı için
    # Lambda servisi başarısız çağrıyı kendiliğinden iki kez daha dener.
    with urllib.request.urlopen(request, timeout=cfg["timeout"]) as response:
        response.read()


def lambda_handler(event, context=None):
    try:
        line = to_line_protocol(event)
    except InvalidReading as exc:
        # Bozuk mesaj yeniden denense de düzelmez: logla ve bırak.
        print(json.dumps({"level": "WARN", "msg": "geçersiz ölçüm reddedildi", "reason": str(exc)}, ensure_ascii=False))
        return {"written": 0, "error": str(exc)}

    try:
        write_to_influx(line, _config())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        print(json.dumps({"level": "ERROR", "msg": "InfluxDB yazma hatası", "status": exc.code, "body": body}, ensure_ascii=False))
        raise
    return {"written": 1}
