"""Lambda: eşik aşıldığında e-posta uyarısı gönderir.

Tetikleyici: IoT kuralı `iot_sensor_threshold_alert`

    SELECT temperature, humidity, ts, topic(2) AS device_id
    FROM 'sensors/+/telemetry'
    WHERE temperature > 30 OR humidity > 80

Eşik karşılaştırmasını IoT kuralının WHERE koşulu yapar; bu fonksiyon yalnızca
eşiği aşan mesajlar için çalışır. Görevi "uyarı fırtınasını" önlemektir:
sıcaklık yüksek kaldığı sürece her 5 saniyede bir e-posta gitmesin diye
cihaz başına son uyarı zamanı DynamoDB'de tutulur ve bekleme süresi
(varsayılan 5 dakika) dolmadan yeni e-posta gönderilmez.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

# boto3 Lambda çalışma ortamında hazır gelir. İstemciler ilk çağrıda
# oluşturulur; testlerde bu değişkenlere sahte nesneler atanır.
dynamodb = None
sns = None


def _clients():
    global dynamodb, sns
    if dynamodb is None or sns is None:
        import boto3

        dynamodb = dynamodb or boto3.client("dynamodb")
        sns = sns or boto3.client("sns")
    return dynamodb, sns


def _settings() -> dict:
    return {
        "table": os.environ["ALERT_TABLE"],
        "topic_arn": os.environ["ALERT_TOPIC_ARN"],
        "temp_max": float(os.environ.get("TEMP_THRESHOLD", "30")),
        "hum_max": float(os.environ.get("HUMIDITY_THRESHOLD", "80")),
        "cooldown_s": int(os.environ.get("ALERT_COOLDOWN_SECONDS", "300")),
    }


def breaches(event: dict, cfg: dict) -> list[str]:
    """Aşılan eşiklerin okunabilir listesini döndürür."""
    found = []
    temperature, humidity = event.get("temperature"), event.get("humidity")
    if _is_number(temperature) and temperature > cfg["temp_max"]:
        found.append(f"Sıcaklık {temperature:.1f} °C (eşik {cfg['temp_max']:g} °C)")
    if _is_number(humidity) and humidity > cfg["hum_max"]:
        found.append(f"Nem %{humidity:.1f} (eşik %{cfg['hum_max']:g})")
    return found


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def claim_alert_slot(db, cfg: dict, device_id: str, event: dict, now_s: int) -> bool:
    """Bu cihaz için şimdi uyarı gönderilebilir mi?

    Koşullu güncelleme kullanılır: kayıt yoksa ya da son uyarı bekleme
    süresinden eskiyse güncelleme başarılı olur (True). Aksi halde DynamoDB
    ConditionalCheckFailedException döndürür (False). Kontrol ve yazma tek
    işlemde yapıldığı için aynı anda çalışan iki Lambda çift e-posta gönderemez.
    """
    try:
        db.update_item(
            TableName=cfg["table"],
            Key={"deviceId": {"S": device_id}},
            UpdateExpression=(
                "SET lastAlertAt = :now, lastTemperature = :t, lastHumidity = :h, "
                "alertCount = if_not_exists(alertCount, :zero) + :one"
            ),
            ConditionExpression="attribute_not_exists(lastAlertAt) OR lastAlertAt < :cutoff",
            ExpressionAttributeValues={
                ":now": {"N": str(now_s)},
                ":cutoff": {"N": str(now_s - cfg["cooldown_s"])},
                ":t": {"N": str(event.get("temperature", 0))},
                ":h": {"N": str(event.get("humidity", 0))},
                ":zero": {"N": "0"},
                ":one": {"N": "1"},
            },
        )
        return True
    except Exception as exc:  # botocore.exceptions.ClientError
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if code == "ConditionalCheckFailedException":
            return False
        raise


def release_alert_slot(db, cfg: dict, device_id: str, now_s: int) -> None:
    """E-posta gönderilemediyse bekleme süresini geri alır.

    Aksi halde Lambda'nın yeniden denemeleri "bekleme süresi dolmadı" diye
    atlanır ve uyarı hiç gitmezdi. Yalnızca bu çağrının aldığı kayıt geri
    alınır (lastAlertAt = :now koşulu).
    """
    try:
        db.update_item(
            TableName=cfg["table"],
            Key={"deviceId": {"S": device_id}},
            UpdateExpression="SET lastAlertAt = :zero",
            ConditionExpression="lastAlertAt = :now",
            ExpressionAttributeValues={":zero": {"N": "0"}, ":now": {"N": str(now_s)}},
        )
    except Exception as exc:  # geri alma başarısızsa asıl hatayı gizleme
        print(json.dumps({"level": "WARN", "msg": "bekleme süresi geri alınamadı", "error": str(exc)}, ensure_ascii=False))


def lambda_handler(event, context=None):
    cfg = _settings()
    device_id = str(event.get("device_id", "bilinmeyen"))

    found = breaches(event, cfg)
    if not found:
        # Kuralın WHERE koşulu bunu zaten eler; yine de savunma amaçlı kontrol.
        return {"alerted": False, "reason": "eşik aşılmadı"}

    db, notifier = _clients()
    now_s = int(time.time())
    if not claim_alert_slot(db, cfg, device_id, event, now_s):
        print(json.dumps({"level": "INFO", "msg": "bekleme süresi dolmadı, uyarı atlandı", "device_id": device_id}, ensure_ascii=False))
        return {"alerted": False, "reason": "bekleme süresi"}

    when = datetime.fromtimestamp(now_s, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    message = "\n".join(
        [
            f"Cihaz: {device_id}",
            f"Zaman: {when}",
            "",
            *[f"- {line}" for line in found],
            "",
            f"Aynı cihaz için {cfg['cooldown_s'] // 60} dakika boyunca yeni uyarı gönderilmeyecek.",
        ]
    )
    try:
        notifier.publish(
            TopicArn=cfg["topic_arn"],
            # Konu satırı bilerek yalnızca ASCII: e-posta istemcilerinde ve SNS
            # doğrulamasında Türkçe karakter kaynaklı sorun yaşanmaz.
            Subject=f"IoT uyari: {device_id} esik asimi"[:100],
            Message=message,
        )
    except Exception:
        release_alert_slot(db, cfg, device_id, now_s)
        raise  # Lambda eşzamansız çağrıyı yeniden dener
    print(json.dumps({"level": "INFO", "msg": "uyarı gönderildi", "device_id": device_id, "breaches": found}, ensure_ascii=False))
    return {"alerted": True, "breaches": found}
