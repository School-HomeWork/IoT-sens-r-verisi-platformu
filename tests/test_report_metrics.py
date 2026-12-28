"""report_metrics.py ayrıştırma ve özet hesaplarının testleri."""

from conftest import load_module

metrics = load_module("report_metrics", "scripts/report_metrics.py")

# Flux'ın /api/v2/query CSV biçimi: tablolar boş satırla ayrılır, başlık tekrarlanır.
CSV = (
    ",result,table,_time,_value,_field,device_id\r\n"
    ",_result,0,2026-12-28T10:00:00Z,150,latency_ms,dev-01\r\n"
    ",_result,0,2026-12-28T10:00:05Z,250,latency_ms,dev-01\r\n"
    ",_result,0,2026-12-28T10:00:10Z,200,latency_ms,dev-01\r\n"
    "\r\n"
    ",result,table,_time,_value,_field,device_id\r\n"
    ",_result,1,2026-12-28T10:00:00Z,1,seq,dev-01\r\n"
    ",_result,1,2026-12-28T10:00:05Z,2,seq,dev-01\r\n"
    ",_result,1,2026-12-28T10:00:10Z,4,seq,dev-01\r\n"
    "\r\n"
    ",result,table,_time,_value,_field,device_id\r\n"
    ",_result,2,2026-12-28T10:00:00Z,7,seq,dev-02\r\n"
    ",_result,2,2026-12-28T10:00:05Z,8,seq,dev-02\r\n"
    "\r\n"
)


def test_parse_groups_values_by_device_and_field():
    data = metrics.parse(CSV)
    assert data["dev-01"] == {"seq": [1, 2, 4], "latency_ms": [150, 250, 200]}
    assert data["dev-02"] == {"seq": [7, 8], "latency_ms": []}


def test_summary_detects_loss_from_sequence_gap():
    first, second = metrics.summarize(metrics.parse(CSV))
    assert (first["device"], first["received"], first["expected"]) == ("dev-01", 3, 4)
    assert first["loss_pct"] == 25.0
    assert (first["p50"], first["p95"], first["max"]) == (200, 250, 250)
    assert (second["received"], second["expected"], second["loss_pct"]) == (2, 2, 0.0)
    assert second["p50"] is None


def test_restarted_simulator_does_not_report_bogus_loss():
    data = {"dev-01": {"seq": [5, 6, 1, 2], "latency_ms": []}}
    (row,) = metrics.summarize(data)
    assert row["expected"] is None and row["loss_pct"] is None


def test_empty_response():
    assert metrics.summarize(metrics.parse("\r\n")) == []
