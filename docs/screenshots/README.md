# Ekran görüntüleri

## Eklenenler (yerel mod, Docker)

| Dosya | İçerik |
|---|---|
| `01-grafana-pano.png` | Grafana panosu, normal değerlerle |
| `02-grafana-esik-asimi.png` | `dev-02` eşiği aşarken pano (kırmızı değer, eşik çizgisinin üstündeki eğri) |

## AWS kurulumundan sonra eklenecekler

Görüntülerde hesap numarası, e-posta adresi, IP adresi ve parola gibi bilgiler görünüyorsa kapatın.

| Dosya | İçerik |
|---|---|
| `03-uyari-eposta.png` | Gelen uyarı e-postası |
| `04-iot-kural.png` | IoT Core → Message routing → Rules → `iot_sensor_threshold_alert` (SQL ifadesi görünecek) |
| `05-cloudformation.png` | CloudFormation yığını, `CREATE_COMPLETE` durumu ve kaynak listesi |
| `06-iot-things.png` | IoT Core → Manage → Things (dev-01, dev-02, dev-03) |
| `07-lambda-monitor.png` | `ingest` fonksiyonunun Monitor sekmesi (çağrı sayısı, süre, hata) |
| `08-harcama-ozeti.png` | Billing sayfası, servis bazında harcama |
| `09-butce-uyarisi.png` | Billing → Budgets, oluşturulan bütçe |
| `10-temizlik.png` | `cleanup.sh` sonrası boş CloudFormation / EC2 sayfası |
