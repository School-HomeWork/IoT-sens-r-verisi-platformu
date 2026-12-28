"""Alert Lambda'sının birim testleri (DynamoDB ve SNS yerine sahte nesneler)."""

import pytest
from conftest import load_module

app = load_module("alert_app", "functions/alert/app.py")


class ConditionalCheckFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeDynamo:
    """update_item'ın koşullu güncelleme davranışını taklit eder."""

    def __init__(self):
        self.items = {}

    def update_item(self, **kw):
        device = kw["Key"]["deviceId"]["S"]
        now = int(kw["ExpressionAttributeValues"][":now"]["N"])
        if kw["ConditionExpression"] == "lastAlertAt = :now":  # bekleme süresini geri alma
            if self.items[device]["lastAlertAt"] != now:
                raise ConditionalCheckFailed()
            self.items[device]["lastAlertAt"] = 0
            return
        cutoff = int(kw["ExpressionAttributeValues"][":cutoff"]["N"])
        assert kw["ConditionExpression"] == "attribute_not_exists(lastAlertAt) OR lastAlertAt < :cutoff"
        item = self.items.get(device)
        if item is not None and not item["lastAlertAt"] < cutoff:
            raise ConditionalCheckFailed()
        self.items[device] = {"lastAlertAt": now, "alertCount": (item or {}).get("alertCount", 0) + 1}


class FakeSns:
    def __init__(self):
        self.published = []

    def publish(self, **kw):
        self.published.append(kw)


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("ALERT_TABLE", "IotAlertState")
    monkeypatch.setenv("ALERT_TOPIC_ARN", "arn:aws:sns:eu-central-1:123456789012:alerts")
    monkeypatch.setenv("TEMP_THRESHOLD", "30")
    monkeypatch.setenv("HUMIDITY_THRESHOLD", "80")
    monkeypatch.setenv("ALERT_COOLDOWN_SECONDS", "300")
    db, sns = FakeDynamo(), FakeSns()
    monkeypatch.setattr(app, "dynamodb", db)
    monkeypatch.setattr(app, "sns", sns)
    return db, sns


HOT = {"device_id": "dev-02", "temperature": 35.26, "humidity": 31.0, "ts": 1}


def test_sends_email_on_temperature_breach(aws):
    db, sns = aws
    result = app.lambda_handler(dict(HOT))
    assert result["alerted"] is True
    (message,) = sns.published
    assert message["TopicArn"].endswith(":alerts")
    assert "dev-02" in message["Subject"] and len(message["Subject"]) <= 100
    assert "Sıcaklık 35.3 °C (eşik 30 °C)" in message["Message"]
    assert "Nem" not in message["Message"]
    assert db.items["dev-02"]["alertCount"] == 1


def test_reports_both_breaches(aws):
    _, sns = aws
    app.lambda_handler({"device_id": "dev-01", "temperature": 31, "humidity": 90})
    body = sns.published[0]["Message"]
    assert "Sıcaklık 31.0 °C" in body and "Nem %90.0 (eşik %80)" in body


def test_cooldown_suppresses_repeated_alerts(aws, monkeypatch):
    _, sns = aws
    clock = {"now": 1_000_000}
    monkeypatch.setattr(app.time, "time", lambda: clock["now"])

    assert app.lambda_handler(dict(HOT))["alerted"] is True
    clock["now"] += 5  # 5 sn sonra aynı cihaz yine sıcak
    assert app.lambda_handler(dict(HOT)) == {"alerted": False, "reason": "bekleme süresi"}
    clock["now"] += 299  # toplam 304 sn: bekleme süresi doldu
    assert app.lambda_handler(dict(HOT))["alerted"] is True
    assert len(sns.published) == 2


def test_cooldown_is_per_device(aws):
    _, sns = aws
    app.lambda_handler(dict(HOT))
    app.lambda_handler({**HOT, "device_id": "dev-03"})
    assert len(sns.published) == 2


def test_no_alert_below_thresholds(aws):
    db, sns = aws
    result = app.lambda_handler({"device_id": "dev-01", "temperature": 30, "humidity": 80})
    assert result["alerted"] is False  # eşik "büyüktür" karşılaştırmasıdır
    assert sns.published == [] and db.items == {}


def test_other_dynamodb_errors_are_not_swallowed(aws, monkeypatch):
    db, sns = aws

    class Throttled(Exception):
        response = {"Error": {"Code": "ProvisionedThroughputExceededException"}}

    def boom(**_):
        raise Throttled()

    monkeypatch.setattr(db, "update_item", boom)
    with pytest.raises(Throttled):
        app.lambda_handler(dict(HOT))
    assert sns.published == []


def test_failed_email_releases_cooldown_so_retry_can_alert(aws):
    db, sns = aws

    class BrokenSns:
        def publish(self, **kw):
            raise RuntimeError("SNS erişilemiyor")

    app.sns = BrokenSns()
    with pytest.raises(RuntimeError):
        app.lambda_handler(dict(HOT))

    # Lambda aynı olayı yeniden dener; bu kez SNS çalışıyor ve uyarı gidiyor.
    app.sns = sns
    assert app.lambda_handler(dict(HOT))["alerted"] is True
    assert len(sns.published) == 1


def test_subject_is_ascii_and_within_sns_limit(aws):
    _, sns = aws
    app.lambda_handler(dict(HOT))
    subject = sns.published[0]["Subject"]
    assert subject.isascii() and len(subject) <= 100 and "\n" not in subject
