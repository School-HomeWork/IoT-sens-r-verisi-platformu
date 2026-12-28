"""Sanal sıcaklık / nem sensörü modeli.

Gerçek bir sensör yerine, gün içi sıcaklık döngüsünü ve ölçüm gürültüsünü
taklit eden basit bir model kullanılır. Model saf Python'dur (ağ yok), bu
sayede birim testleri hızlı ve tekrarlanabilir çalışır.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

# Fiziksel olarak makul sınırlar; üretilen değerler bu aralığa kırpılır.
TEMP_MIN, TEMP_MAX = -40.0, 85.0
HUM_MIN, HUM_MAX = 0.0, 100.0

SECONDS_PER_DAY = 24 * 60 * 60


@dataclass
class SensorModel:
    """Tek bir cihazın sıcaklık ve nem değerlerini üretir.

    Sıcaklık = taban + günlük sinüs dalgası + yavaş sürüklenme + gürültü.
    Nem, sıcaklıkla ters orantılı hareket eder (hava ısındıkça bağıl nem düşer).
    """

    device_id: str
    location: str = "lab"
    base_temperature: float = 22.0
    base_humidity: float = 50.0
    daily_amplitude: float = 4.0
    noise: float = 0.15
    seed: int | None = None

    _rng: random.Random = field(init=False, repr=False)
    _drift: float = field(default=0.0, init=False, repr=False)
    _seq: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)

    def read(self, now_s: float, spike: bool = False) -> dict:
        """`now_s` anındaki (epoch saniye) ölçümü döndürür.

        `spike=True` ise eşik aşımı demosu için sıcaklık yapay olarak yükseltilir.
        """
        # Günün en sıcak anı 15:00 civarı olacak şekilde faz kaydırılır.
        phase = 2 * math.pi * ((now_s % SECONDS_PER_DAY) / SECONDS_PER_DAY - 0.375)
        daily = self.daily_amplitude * math.sin(phase)

        # Yavaş sürüklenme: sınırlı bir rastgele yürüyüş.
        self._drift = max(-1.5, min(1.5, self._drift + self._rng.gauss(0, 0.03)))

        temperature = self.base_temperature + daily + self._drift + self._rng.gauss(0, self.noise)
        if spike:
            temperature += 12.0 + self._rng.uniform(0, 2.0)

        humidity = (
            self.base_humidity
            - 1.8 * (temperature - self.base_temperature)
            + self._rng.gauss(0, self.noise * 4)
        )

        self._seq += 1
        return {
            "device_id": self.device_id,
            "location": self.location,
            "temperature": round(_clamp(temperature, TEMP_MIN, TEMP_MAX), 2),
            "humidity": round(_clamp(humidity, HUM_MIN, HUM_MAX), 2),
            "ts": int(now_s * 1000),  # cihaz saati, epoch milisaniye
            "seq": self._seq,  # kayıp mesaj tespiti için artan sayaç
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def build_fleet(count: int, seed: int | None = None) -> list[SensorModel]:
    """`count` adet cihaz üretir: dev-01, dev-02, ...

    Her cihaza biraz farklı taban değerleri verilir ki grafiklerde ayrışsınlar.
    """
    locations = ["sera-1", "sera-2", "depo", "ofis", "sunucu-odasi"]
    fleet = []
    for i in range(count):
        fleet.append(
            SensorModel(
                device_id=f"dev-{i + 1:02d}",
                location=locations[i % len(locations)],
                base_temperature=21.0 + 1.5 * (i % 4),
                base_humidity=55.0 - 3.0 * (i % 4),
                seed=None if seed is None else seed + i,
            )
        )
    return fleet


def topic_for(device_id: str) -> str:
    """Bir cihazın telemetri yayınladığı MQTT konusu."""
    return f"sensors/{device_id}/telemetry"
