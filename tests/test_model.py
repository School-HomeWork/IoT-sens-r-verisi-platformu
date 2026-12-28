"""Sensör modelinin birim testleri."""

from model import HUM_MAX, HUM_MIN, TEMP_MAX, TEMP_MIN, SensorModel, build_fleet, topic_for

NOON = 1_767_000_000.0  # sabit bir epoch zamanı


def test_reading_has_expected_shape():
    reading = SensorModel("dev-01", location="sera-1", seed=1).read(NOON)
    assert set(reading) == {"device_id", "location", "temperature", "humidity", "ts", "seq"}
    assert reading["device_id"] == "dev-01"
    assert reading["location"] == "sera-1"
    assert reading["ts"] == int(NOON * 1000)
    assert reading["seq"] == 1


def test_values_stay_within_physical_limits_over_a_day():
    sensor = SensorModel("dev-01", seed=7)
    for i in range(0, 24 * 3600, 60):
        r = sensor.read(NOON + i, spike=(i % 600 == 0))
        assert TEMP_MIN <= r["temperature"] <= TEMP_MAX
        assert HUM_MIN <= r["humidity"] <= HUM_MAX


def test_sequence_increases_by_one():
    sensor = SensorModel("dev-01", seed=3)
    assert [sensor.read(NOON + i)["seq"] for i in range(5)] == [1, 2, 3, 4, 5]


def test_same_seed_gives_same_values():
    a, b = SensorModel("dev-01", seed=42), SensorModel("dev-01", seed=42)
    assert [a.read(NOON + i) for i in range(10)] == [b.read(NOON + i) for i in range(10)]


def test_spike_pushes_temperature_over_default_threshold():
    normal = SensorModel("dev-01", seed=5).read(NOON)["temperature"]
    spiked = SensorModel("dev-01", seed=5).read(NOON, spike=True)["temperature"]
    assert spiked - normal >= 12
    assert spiked > 30  # varsayılan uyarı eşiği


def test_normal_readings_do_not_cross_default_thresholds():
    """Demo dışında yanlış alarm üretilmemeli."""
    for sensor in build_fleet(5, seed=11):
        for i in range(0, 24 * 3600, 300):
            r = sensor.read(NOON + i)
            assert r["temperature"] <= 30, r
            assert r["humidity"] <= 80, r


def test_fleet_names_and_topics():
    fleet = build_fleet(3, seed=1)
    assert [s.device_id for s in fleet] == ["dev-01", "dev-02", "dev-03"]
    assert topic_for("dev-02") == "sensors/dev-02/telemetry"
