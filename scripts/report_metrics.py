#!/usr/bin/env python3
"""Rapor için ölçümler: mesaj sayısı, kayıp oranı ve uçtan uca gecikme.

InfluxDB'den son N dakikanın `seq` ve `latency_ms` alanlarını okur ve cihaz
başına özet tablo basar. Kayıp, cihazın artan sıra numarasındaki (seq)
boşluklardan hesaplanır.

EC2 üzerinde (Session Manager ile bağlanıp):
    cd /opt/iot-sensor-platform && sudo python3 scripts/report_metrics.py --minutes 30

Yalnızca standart kütüphane kullanır. Token .env dosyasından ya da
INFLUX_TOKEN ortam değişkeninden okunur.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import statistics
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

QUERY = """from(bucket: "sensors")
  |> range(start: -{minutes}m)
  |> filter(fn: (r) => r._measurement == "sensor_readings")
  |> filter(fn: (r) => r._field == "seq" or r._field == "latency_ms")
  |> keep(columns: ["_time", "_field", "_value", "device_id"])"""


def read_token() -> str:
    token = os.environ.get("INFLUX_TOKEN")
    if token:
        return token
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            if line.startswith("INFLUX_TOKEN="):
                return line.split("=", 1)[1].strip()
    sys.exit("INFLUX_TOKEN bulunamadı (.env dosyası ya da ortam değişkeni).")


def fetch_csv(url: str, token: str, minutes: int) -> str:
    request = urllib.request.Request(
        f"{url.rstrip('/')}/api/v2/query?org=iot",
        data=QUERY.format(minutes=minutes).encode(),
        method="POST",
        headers={
            "Authorization": f"Token {token}",
            "Content-Type": "application/vnd.flux",
            "Accept": "application/csv",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def parse(csv_text: str) -> dict[str, dict[str, list[int]]]:
    """Flux CSV çıktısını {cihaz: {"seq": [...], "latency_ms": [...]}} yapısına çevirir.

    Flux her tabloyu boş satırla ayırır ve başlık satırını tekrarlar; bu yüzden
    çıktı bloklara bölünerek okunur. '#' ile başlayan açıklama satırları atlanır.
    """
    data: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"seq": [], "latency_ms": []})
    for block in csv_text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith("#")]
        if len(lines) < 2:
            continue
        for row in csv.DictReader(io.StringIO("\n".join(lines))):
            field, device = row.get("_field"), row.get("device_id")
            if field in ("seq", "latency_ms") and device:
                data[device][field].append(int(float(row["_value"])))
    return data


def percentile(values: list[int], q: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def summarize(data: dict[str, dict[str, list[int]]]) -> list[dict]:
    rows = []
    for device in sorted(data):
        seqs, latencies = data[device]["seq"], data[device]["latency_ms"]
        received = len(set(seqs))
        # Simülatör yeniden başlatılırsa seq 1'e döner; o durumda kayıp hesaplanamaz.
        monotonic = seqs == sorted(seqs) and received == len(seqs)
        expected = (max(seqs) - min(seqs) + 1) if seqs and monotonic else None
        rows.append(
            {
                "device": device,
                "received": received,
                "expected": expected,
                "loss_pct": None if not expected else 100.0 * (expected - received) / expected,
                "p50": statistics.median(latencies) if latencies else None,
                "p95": percentile(latencies, 0.95) if latencies else None,
                "max": max(latencies) if latencies else None,
            }
        )
    return rows


def fmt(value, pattern="{:.0f}") -> str:
    return "-" if value is None else pattern.format(value)


def print_markdown(rows: list[dict], minutes: int) -> None:
    print(f"Son {minutes} dakika\n")
    print("| Cihaz | Alınan | Beklenen | Kayıp % | Gecikme p50 (ms) | Gecikme p95 (ms) | En yüksek (ms) |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print(
            f"| {r['device']} | {r['received']} | {fmt(r['expected'])} | {fmt(r['loss_pct'], '{:.2f}')} "
            f"| {fmt(r['p50'])} | {fmt(r['p95'])} | {fmt(r['max'])} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="InfluxDB'den rapor ölçümlerini çıkarır")
    parser.add_argument("--url", default=os.environ.get("INFLUX_URL", "http://localhost:8086"))
    parser.add_argument("--minutes", type=int, default=30)
    args = parser.parse_args()
    rows = summarize(parse(fetch_csv(args.url, read_token(), args.minutes)))
    if not rows:
        sys.exit("Bu aralıkta veri yok.")
    print_markdown(rows, args.minutes)


if __name__ == "__main__":
    main()
