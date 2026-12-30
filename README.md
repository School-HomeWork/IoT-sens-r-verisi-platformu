# IoT Sensör Verisi Platformu

Simüle edilmiş sıcaklık ve nem sensörlerinden gelen verileri MQTT ile buluta alan, zaman serisi veritabanında saklayan, canlı grafiklerle gösteren ve eşik aşıldığında e-posta ile uyaran bir platform.

| | |
|---|---|
| **Ders** | YZM361 Bulut Bilişim — Final Projesi (Proje 26) |
| **Öğrenci** | Ibrahim Ali Mohammed — 9221118096 |
| **Üniversite** | Samsun Üniversitesi |
| **Depo** | <https://github.com/School-HomeWork/IoT-sens-r-verisi-platformu> |
| **Bulut sağlayıcı** | AWS, `eu-north-1` (Stockholm) |
| **Teknolojiler** | MQTT, AWS IoT Core, AWS Lambda, InfluxDB 2, Grafana, DynamoDB, SNS, CloudFormation |

> Bu belge aynı zamanda proje raporudur. Demo videosunun bağlantısı teslim e-postasında verilmiştir.

> **Durum (30.12.2026):** Sistem yerel modda (Docker) uçtan uca çalıştırılmış ve doğrulanmıştır; bu rapordaki pano görüntüleri ve ölçümler o çalıştırmadan alınmıştır. AWS hesabı yeni açıldığı için AWS'nin hesap doğrulaması 30.12.2026 itibarıyla hâlâ sürmektedir (CloudShell bu süre içinde kullanılamıyor). AWS kurulumu doğrulama tamamlanınca yapılacak; AWS'ye ait ölçümler, konsol görüntüleri ve harcama özeti o zaman eklenecektir.

## İçindekiler

1. [Amaç](#1-amaç)
2. [Mimari](#2-mimari)
3. [Kullanılan bulut servisleri](#3-kullanılan-bulut-servisleri)
4. [Depo yapısı](#4-depo-yapısı)
5. [Kurulum](#5-kurulum)
6. [Canlı panel](#6-canlı-panel)
7. [Eşik uyarı kuralı](#7-eşik-uyarı-kuralı)
8. [Güvenlik](#8-güvenlik)
9. [Hata senaryoları](#9-hata-senaryoları)
10. [Testler ve sonuçlar](#10-testler-ve-sonuçlar)
11. [Maliyet](#11-maliyet)
12. [Kaynakların silinmesi](#12-kaynakların-silinmesi)
13. [Sınırlamalar ve geliştirme fikirleri](#13-sınırlamalar-ve-geliştirme-fikirleri)
14. [Kaynaklar](#14-kaynaklar)
15. [Yapay zekâ kullanım beyanı](#15-yapay-zekâ-kullanım-beyanı)

---

## 1. Amaç

Sera, depo veya sunucu odası gibi ortamlarda sıcaklık ve nemin sürekli izlenmesi gerekir. Bu projenin amacı, böyle bir izleme sisteminin bulut tarafını uçtan uca kurmaktır:

- Sensörler (bu projede Python ile simüle edilir) ölçümlerini **MQTT** protokolüyle buluta gönderir.
- Bulut, veriyi **zaman serisi veritabanında** (InfluxDB) saklar.
- **Grafana** panosu veriyi 5 saniyede bir yenilenen canlı grafiklerle gösterir.
- Sıcaklık 30 °C'yi veya nem %80'i aştığında bir **kural** tetiklenir ve e-posta uyarısı gider.

Proje tanımındaki beklenen iki çıktı karşılanır: **canlı panel** ve **eşik aşımında uyarı veren kural**.

Tasarımda üç hedef gözetildi: cihaz kimlik doğrulamasının gerçek bir IoT sistemindeki gibi olması (cihaz başına sertifika), altyapının tek komutla kurulup tek komutla silinebilmesi (kod olarak altyapı) ve maliyetin birkaç dolar düzeyinde kalması.

## 2. Mimari

![Mimari diyagram](docs/mimari.svg)

### 2.1 Veri akışı

```mermaid
sequenceDiagram
    participant C as Cihaz
    participant I as AWS IoT Core
    participant L as Lambda ingest
    participant D as InfluxDB
    participant A as Lambda alert
    participant S as SNS
    participant U as Kullanici
    C->>I: PUBLISH sensors/dev-02/telemetry, QoS 1
    I-->>C: PUBACK
    I->>L: Kural 1, her mesaj
    L->>D: POST /api/v2/write
    opt sicaklik 30 ustu veya nem 80 ustu
        I->>A: Kural 2
        A->>A: DynamoDB kosullu yazma
        A->>S: Publish
        S-->>U: Uyari e-postasi
    end
```

1. **Simülatör** her cihaz için ayrı bir MQTT bağlantısı açar ve 5 saniyede bir ölçüm yayınlar. Bağlantı TLS 1.2+ üzerindendir (port 8883); her cihaz kendi X.509 sertifikasıyla kimliğini kanıtlar.
2. **AWS IoT Core** mesajı alır ve kural motorunda iki kuralı değerlendirir.
3. **Kural 1** her mesajı `ingest` Lambda fonksiyonuna iletir. Fonksiyon değerleri doğrular, InfluxDB *line protocol* biçimine çevirir ve EC2'deki InfluxDB'ye HTTP ile yazar.
4. **Kural 2** yalnızca eşiği aşan mesajları `alert` Lambda fonksiyonuna iletir. Fonksiyon, aynı cihaz için son 5 dakikada uyarı gönderilip gönderilmediğini DynamoDB'de denetler; gönderilmediyse SNS üzerinden e-posta yollar.
5. **Grafana**, InfluxDB'yi Flux sorgularıyla okur ve panoyu 5 saniyede bir yeniler.

İki yol birbirinden bağımsızdır: veritabanı sunucusu (EC2) çökse bile uyarı yolu çalışmaya devam eder.

### 2.2 Mesaj biçimi

Konu: `sensors/<cihaz_adı>/telemetry`

```json
{
  "device_id": "dev-02",
  "location": "sera-2",
  "temperature": 23.41,
  "humidity": 51.87,
  "ts": 1798452000000,
  "seq": 128
}
```

`ts` cihazın ölçüm anıdır (epoch, milisaniye). `seq` cihazın her mesajda bir artırdığı sayaçtır; veritabanındaki boşluklardan mesaj kaybı ölçülür.

### 2.3 Veri modeli (InfluxDB)

| Öğe | Değer |
|---|---|
| Bucket | `sensors` (saklama süresi 30 gün) |
| Measurement | `sensor_readings` |
| Tag'ler (indeksli) | `device_id`, `location` |
| Field'lar | `temperature` (float), `humidity` (float), `latency_ms` (int), `seq` (int) |
| Zaman damgası | cihazın `ts` değeri, milisaniye hassasiyetinde |

Örnek satır:

```
sensor_readings,device_id=dev-02,location=sera-2 temperature=23.41,humidity=51.87,latency_ms=184i,seq=128i 1798452000000
```

`latency_ms`, cihazın ölçüm anı ile Lambda'nın yazma anı arasındaki farktır; uçtan uca gecikmeyi panoda göstermek için saklanır.

### 2.4 Simülatör modeli

Değerler rastgele sayı değildir; [simulator/model.py](simulator/model.py) şu bileşenleri toplar: cihaza özgü taban değer, gün içi sinüs dalgası (en sıcak an 15:00 civarı), yavaş değişen sınırlı rastgele yürüyüş ve küçük ölçüm gürültüsü. Nem, sıcaklıkla ters yönde değişir. `--spike-device` parametresi seçilen cihazın sıcaklığını belirli bir süre 12–14 °C yükselterek uyarı kuralının demosunu yapar.

## 3. Kullanılan bulut servisleri

| Servis | Bu projedeki görevi | Neden bu servis? |
|---|---|---|
| **AWS IoT Core** | MQTT mesaj aracısı, cihaz kimlik doğrulama, kural motoru | Yönetilen servis: broker sunucusu kurmak ve ölçeklemek gerekmez. Cihaz başına sertifika ve politika desteği vardır. Kural motoru SQL ile filtreleme yapıp doğrudan Lambda'yı çağırır. |
| **AWS Lambda** (2 fonksiyon) | Veriyi InfluxDB'ye yazma; uyarı gönderme | Mesaj geldikçe çalışır, boştayken ücret yoktur. Kod yalnızca Python standart kütüphanesi ve `boto3` kullanır, paketleme gerektirmez. |
| **Amazon EC2** (t3.micro) | InfluxDB ve Grafana'yı Docker Compose ile barındırma | Proje tanımı InfluxDB ve Grafana istiyor. İkisini tek küçük sunucuda çalıştırmak, yönetilen sürümlerine (Timestream for InfluxDB, Managed Grafana) göre çok daha ucuzdur. |
| **Amazon DynamoDB** | Her cihazın son uyarı zamanını tutma | Uyarıların tekrarlanmaması için kalıcı durum gerekir. Koşullu yazma (`ConditionExpression`) ile aynı anda çalışan iki Lambda'dan yalnızca biri uyarı gönderir. İsteğe göre ücretlendirme ile maliyeti ihmal edilebilir. |
| **Amazon SNS** | Uyarı e-postası | E-posta aboneliği tek satırla tanımlanır; ileride SMS veya başka bir sistem eklemek kod değişikliği gerektirmez. |
| **Amazon CloudWatch Logs** | Lambda kayıtları ve kural hataları | Hata ayıklama için. Saklama süresi 14 gün ile sınırlandı. |
| **AWS CloudFormation** | Tüm altyapıyı koddan kurma ve silme | Kurulum tekrarlanabilir olur; proje sonunda tek komutla her şey silinir. |
| **AWS IAM** | Roller ve en az yetki politikaları | Her bileşen yalnızca ihtiyacı olan işlemi yapabilir (bkz. [Güvenlik](#8-güvenlik)). |
| **AWS Systems Manager** | EC2'ye SSH'siz bağlanma (Session Manager) | 22 numaralı port açılmaz, anahtar dosyası tutulmaz. |
| **AWS Budgets** | Aylık 5 USD bütçe uyarısı | Beklenmedik maliyete karşı; proje yönergesindeki zorunluluk. |

**Değerlendirilip seçilmeyen seçenekler**

- *Azure IoT Hub:* Proje tanımı ikisinden birine izin veriyor. Derste AWS kullanıldığı için (Lambda, DynamoDB, EC2 laboratuvarları) AWS seçildi.
- *Amazon Timestream for InfluxDB (yönetilen InfluxDB):* Yedekleme ve yüksek erişilebilirlik sağlar, ancak en küçük örneği bile sürekli çalışan ayrı bir veritabanı sunucusudur ve bu projenin bütçesini aşar.
- *IoT Core'un doğrudan Timestream/DynamoDB eylemi:* Lambda'sız daha basit olurdu, ama proje tanımı InfluxDB istiyor ve IoT Core'un InfluxDB eylemi yoktur. Araya Lambda koymak ayrıca veriyi doğrulama imkânı verir.
- *EC2 üzerinde Mosquitto:* Çalışır, ama cihaz kimlik yönetimini, TLS'i ve ölçeklemeyi kendimiz üstlenirdik. Bu depoda yalnızca bulutsuz yerel mod için kullanılır.

## 4. Depo yapısı

```
simulator/        Sensör simülatörü (model.py: değer üretimi, simulator.py: MQTT istemcisi)
functions/ingest/ Lambda: IoT mesajı -> InfluxDB line protocol -> HTTP yazma
functions/alert/  Lambda: eşik denetimi, DynamoDB ile bekleme süresi, SNS e-postası
infra/            CloudFormation şablonu (tüm AWS kaynakları)
scripts/          deploy.sh, provision_devices.sh, cleanup.sh, report_metrics.py, build_report_pdf.py
grafana/          Veri kaynağı ve pano tanımları (otomatik yüklenir)
local/            Bulutsuz yerel mod: Mosquitto ayarı ve IoT kurallarını taklit eden köprü
tests/            Birim testleri ve uçtan uca testler (pytest)
docs/             Mimari diyagram, ekran görüntüleri, demo ve mülakat notları
docker-compose.yml  InfluxDB + Grafana (EC2'de) ve yerel mod servisleri
```

## 5. Kurulum

### 5.1 AWS üzerinde kurulum

**Ön koşullar:** bir AWS hesabı ve bu deponun GitHub'da herkese açık bir kopyası (EC2 açılırken depoyu klonlar). Bilgisayara hiçbir şey kurmak gerekmez; komutlar tarayıcıdaki **AWS CloudShell** içinde çalıştırılır.

1. AWS konsolunda bölgeyi **Stockholm (eu-north-1)** seçin ve CloudShell'i açın. (AWS'nin ücretsiz planı bu hesabı Stockholm bölgesine atadığı için o kullanıldı; betikler CloudShell'in açıldığı bölgeye kurulum yapar, başka bir bölge de seçilebilir.)

2. Depoyu klonlayın:

   ```bash
   git clone https://github.com/School-HomeWork/IoT-sens-r-verisi-platformu.git && cd IoT-sens-r-verisi-platformu
   ```

3. Üç değeri tanımlayın. `MY_IP`, Grafana'ya erişeceğiniz bilgisayarın genel IP adresidir (tarayıcıda `https://checkip.amazonaws.com`); CloudShell'in adresi değildir.

   ```bash
   export ALERT_EMAIL="siz@example.com"
   export MY_IP="85.100.20.30"
   export REPO_URL="https://github.com/School-HomeWork/IoT-sens-r-verisi-platformu.git"
   ```

4. Altyapıyı kurun (yaklaşık 5 dakika):

   ```bash
   ./scripts/deploy.sh
   ```

   Betik; parolaları üretir, Lambda kodunu paketler, CloudFormation yığınını ve bütçe uyarısını oluşturur, sonunda Grafana adresini yazdırır.

5. `ALERT_EMAIL` adresine gelen **Subscription Confirmation** e-postasındaki bağlantıya tıklayın. Onaylanmazsa uyarı e-postaları gelmez.

6. Cihazları kaydedin. Her cihaz için bir *Thing*, sertifika ve özel anahtar oluşturulur:

   ```bash
   ./scripts/provision_devices.sh 3
   ```

7. Betiğin son satırlarında yazdırdığı simülatör komutunu çalıştırın. Örnek:

   ```bash
   pip install --user -r requirements.txt
   python3 simulator/simulator.py --mode aws --host <UÇ_NOKTA>-ats.iot.eu-north-1.amazonaws.com \
       --cert-dir certs --ca certs/AmazonRootCA1.pem --devices 3 \
       --spike-device dev-02 --spike-after 90 --spike-duration 60
   ```

8. Grafana adresini açın (`http://<EC2-DNS>:3000`). Kullanıcı `admin`; parola CloudShell'deki `.deploy-secrets` dosyasında `GRAFANA_ADMIN_PASSWORD` satırındadır. Pano açılış sayfası olarak gelir.

**Sorun giderme**

| Belirti | Bakılacak yer |
|---|---|
| Grafana açılmıyor | Kurulum 3–4 dakika sürer. IP adresiniz değiştiyse `MY_IP` değerini güncelleyip `deploy.sh` betiğini yeniden çalıştırın. EC2'ye Session Manager ile bağlanıp `sudo cat /var/log/iot-setup.log` ve `sudo docker compose -f /opt/iot-sensor-platform/docker-compose.yml ps` çıktısına bakın. |
| Simülatör bağlanamıyor | `certs/dev-01/` altında sertifika var mı? `--host` değeri `provision_devices.sh` çıktısındaki uç nokta mı? Cihaz sayısı, kaydedilen cihaz sayısını aşmamalı. |
| Panoda veri yok | CloudWatch Logs → `/aws/lambda/iot-sensor-platform-ingest` ve `/aws/iot/iot-sensor-platform-rule-errors` kayıt grupları. |
| Uyarı e-postası gelmiyor | SNS aboneliği onaylandı mı? `/aws/lambda/iot-sensor-platform-alert` kayıtlarında `bekleme süresi` yazıyorsa aynı cihaz için 5 dakika dolmamıştır. |

### 5.2 Yerel kurulum (bulut hesabı gerektirmez)

Geliştirme ve deneme için aynı sistem Docker ile yerelde çalışır. IoT Core'un yerini Mosquitto, IoT kuralları ile Lambda'nın yerini `local/bridge.py` alır. Köprü, **AWS'de çalışan `ingest` Lambda kodunun aynısını** çağırır.

```bash
cp .env.example .env
```

`.env` içindeki parola ve token değerlerini değiştirdikten sonra (Docker Desktop ya da `colima` ile):

```bash
docker compose --profile local up --build
```

Pano: <http://localhost:3000>. Simülatör başladıktan 90 saniye sonra `dev-02` eşiği 60 saniye boyunca aşar; köprünün kaydında `UYARI:` satırı görünür.

### 5.3 Testleri çalıştırma

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest tests -q
```

## 6. Canlı panel

Pano [grafana/dashboards/iot-sensors.json](grafana/dashboards/iot-sensors.json) dosyasında tanımlıdır ve Grafana açılırken otomatik yüklenir; elle kurulum yapılmaz. 5 saniyede bir yenilenir. Üstteki **Cihaz** seçicisi ile bir veya birden çok cihaz filtrelenir.

| Panel | Gösterdiği |
|---|---|
| Aktif cihaz | Son 2 dakikada veri gönderen cihaz sayısı |
| Mesaj / dk | Son 1 dakikada veritabanına yazılan ölçüm sayısı |
| Son sıcaklık / Son nem | Her cihazın en güncel değeri; eşik üstünde kırmızıya döner |
| Sıcaklık, Nem (zaman serisi) | Cihaz başına çizgi; kesikli kırmızı çizgi uyarı eşiğidir |
| Uçtan uca gecikme | Ölçüm anından veritabanına yazılana kadar geçen süre (ms) |
| Eşik üstü ölçüm sayısı | Dakika başına 30 °C'yi aşan ölçüm sayısı |
| Son ölçümler | Cihaz, konum, zaman, sıcaklık, nem tablosu |

Sıcaklık panelinin sorgusu (Flux):

```flux
from(bucket: "sensors")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "sensor_readings" and r._field == "temperature")
  |> filter(fn: (r) => r.device_id =~ /^${device:regex}$/)
  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)
```

**Ekran görüntüleri** (yerel modda, 3 sanal cihazla alınmıştır):

Normal durum: bütün değerler eşiğin altında.

![Grafana canlı pano](docs/screenshots/01-grafana-pano.png)

Eşik aşımı: `dev-02` 30 °C eşiğini aşıyor; değer kırmızıya dönüyor, eğri kesikli eşik çizgisinin üstüne çıkıyor.

![Eşik aşımı sırasında pano](docs/screenshots/02-grafana-esik-asimi.png)

## 7. Eşik uyarı kuralı

Uyarı, AWS IoT Core kural motorunda tanımlı bir SQL kuralıdır ([infra/template.yaml](infra/template.yaml), `ThresholdRule`):

```sql
SELECT temperature, humidity, ts, topic(2) AS device_id
FROM 'sensors/+/telemetry'
WHERE temperature > 30 OR humidity > 80
```

Kural yalnızca koşulu sağlayan mesajlarda `alert` Lambda fonksiyonunu çağırır; normal değerlerde fonksiyon hiç çalışmaz.

**Bekleme süresi.** Eşik aşımı sürerken cihaz 5 saniyede bir mesaj gönderir. Her mesajda e-posta atmamak için fonksiyon, DynamoDB'ye koşullu bir yazma yapar ([functions/alert/app.py](functions/alert/app.py)):

```python
ConditionExpression="attribute_not_exists(lastAlertAt) OR lastAlertAt < :cutoff"
```

Yazma başarılıysa bu cihaz için son 5 dakikada uyarı gönderilmemiştir ve e-posta gider. Koşul sağlanmazsa fonksiyon sessizce çıkar. Denetim ile yazma tek bir atomik işlem olduğu için, aynı anda çalışan iki Lambda kopyasından yalnızca biri uyarı gönderir.

**Örnek e-posta**

```
Konu: IoT uyari: dev-02 esik asimi

Cihaz: dev-02
Zaman: 2026-12-28 11:42:05 UTC

- Sıcaklık 35.3 °C (eşik 30 °C)

Aynı cihaz için 5 dakika boyunca yeni uyarı gönderilmeyecek.
```

E-posta gönderimi başarısız olursa fonksiyon bekleme süresi kaydını geri alır ve hata fırlatır; böylece Lambda'nın yeniden denemesi uyarıyı gönderebilir.

Eşikler ve bekleme süresi `deploy.sh` çalıştırılırken `TEMP_THRESHOLD`, `HUMIDITY_THRESHOLD` ve `ALERT_COOLDOWN_SECONDS` ortam değişkenleriyle değiştirilebilir.

**Yerel modda gözlenen davranış.** Yerel modda kuralın yerini köprü alır ve e-posta yerine kayda bir uyarı satırı yazar. `dev-02` 60 saniye boyunca eşiğin üstünde kaldığında (12 ölçüm) yalnızca bir uyarı üretilmiştir:

```
2026-12-28T12:15:13Z UYARI: dev-02 eşiği aştı -> 38.18 °C, %23.68 (bulutta bu noktada SNS e-postası gider)
```

IoT Core kuralının ve gelen e-postanın görüntüleri AWS kurulumundan sonra eklenecektir.

## 8. Güvenlik

| Konu | Uygulama |
|---|---|
| **Cihaz kimliği** | Her cihazın kendi X.509 sertifikası ve özel anahtarı vardır; ortak parola yoktur. Bir cihaz ele geçirilirse yalnızca onun sertifikası iptal edilir. |
| **Cihaz yetkisi** | IoT politikası `${iot:Connection.Thing.ThingName}` değişkenini kullanır: cihaz yalnızca kendi adıyla bağlanabilir ve yalnızca `sensors/<kendi adı>/telemetry` konusuna yayın yapabilir. Abone olma izni yoktur; başka cihazların verisini okuyamaz. |
| **Kimlik sahteciliği** | `device_id`, mesajın içinden değil konudan (`topic(2)`) alınır. Cihaz, mesajın içine başka bir cihazın adını yazsa bile veri kendi adıyla kaydedilir. |
| **Aktarım** | Cihaz ↔ IoT Core arası TLS ile şifrelidir (port 8883). Sunucu kimliği Amazon Root CA ile doğrulanır. |
| **Ağ** | InfluxDB portu (8086) internete kapalıdır; yalnızca `ingest` Lambda'sının güvenlik grubundan erişilir. Grafana portu (3000) yalnızca kurulumda verilen tek IP adresine açıktır. SSH portu (22) hiç açılmaz. |
| **Sunucu erişimi** | EC2'ye Session Manager ile bağlanılır; anahtar dosyası (`.pem`) oluşturulmaz. IMDSv2 zorunludur, disk şifrelidir. |
| **IAM en az yetki** | `alert` Lambda rolü yalnızca tek bir tabloda `dynamodb:UpdateItem` ve tek bir konuda `sns:Publish` yapabilir. `ingest` rolünün hiçbir veri servisine erişimi yoktur. |
| **Gizli bilgiler** | Parolalar `deploy.sh` tarafından rastgele üretilir; depoya girmez (`.gitignore`: `.env`, `.deploy-secrets`, `certs/`, `*.pem`, `*.key`). CloudFormation parametreleri `NoEcho` ile gizlenir. |
| **Girdi doğrulama** | `ingest` fonksiyonu sayısal olmayan, aralık dışı (−40..85 °C, 0..100 %) veya biçimi bozuk verileri reddeder ve kayda yazar; veritabanına ulaşmaz. |

**Bilinen eksikler** (maliyet ve kapsam nedeniyle kabul edildi):

- Grafana'ya **HTTP** ile erişilir; parola şifresiz gider. Erişim tek IP ile sınırlı olsa da üretimde bir yük dengeleyici ve ACM sertifikası ile HTTPS kullanılmalıdır.
- InfluxDB token'ı Lambda ortam değişkeninde ve EC2 başlangıç betiğinde (UserData) durur; bu değerleri hesapta ilgili okuma yetkisi olan herkes görebilir. Üretimde AWS Secrets Manager kullanılmalıdır.
- Lambda ile InfluxDB arasındaki trafik VPC içinde kalır ama HTTP'dir.

## 9. Hata senaryoları

| Çöken bileşen | Ne olur? | Nasıl toparlanır? |
|---|---|---|
| **Cihazın internet bağlantısı** | Yayın durur. İstemci 1–30 saniye aralıklarla yeniden bağlanmayı dener. QoS 1 mesajları istemcinin belleğinde bekler ve bağlantı gelince gönderilir. | Kendiliğinden. Simülatör süreci kapanırsa bellekteki mesajlar kaybolur. |
| **`ingest` Lambda hatası** | IoT kuralı Lambda'yı eşzamansız çağırır; hata olursa Lambda servisi aynı mesajı iki kez daha dener. | Kısa süreli hatalarda veri kaybı olmaz. |
| **EC2 / InfluxDB** | Sistemin tek hata noktasıdır. Yazmalar başarısız olur; yeniden denemeler de tükenince o aralıktaki veri kaybolur. Pano açılmaz. **Uyarı e-postaları çalışmaya devam eder**, çünkü uyarı yolu EC2'ye bağlı değildir. | Sunucu yeniden başlarsa Docker servisleri otomatik açılır (`restart: unless-stopped`); disk üzerindeki veri korunur. Sunucu silinirse veri de silinir. |
| **Grafana** | Yalnızca görselleştirme durur; veri toplanmaya ve uyarılar gitmeye devam eder. | Konteyner otomatik yeniden başlar. Pano tanımı depoda olduğu için kaybolmaz. |
| **`alert` Lambda / SNS** | Uyarı gecikir; veri akışı etkilenmez. | E-posta gönderilemezse bekleme süresi kaydı geri alınır ve Lambda iki kez yeniden dener. Eşik aşımı sürüyorsa sonraki mesaj da uyarıyı yeniden tetikler. |
| **IoT Core** | Bölgesel, yönetilen ve birden çok erişilebilirlik alanına yayılmış bir servistir. Erişilemezse cihazlar yeniden bağlanana kadar mesajları bellekte tutar. | AWS tarafından. |
| **Bozuk veri gönderen cihaz** | Mesaj reddedilir ve kaydedilir; diğer cihazlar etkilenmez. | — |

## 10. Testler ve sonuçlar

### 10.1 Otomatik testler (yerelde doğrulandı)

`pytest` ile **43 test** çalışır ve hepsi geçer (yaklaşık 11 saniye).

| Dosya | Kapsam |
|---|---|
| `tests/test_model.py` | Değerlerin fiziksel aralıkta kalması, tohumla tekrarlanabilirlik, sıra numarası, demo sıçramasının eşiği aşması |
| `tests/test_ingest.py` | Line protocol çıktısı, geçersiz verinin reddi, HTTP yazma isteği, InfluxDB hatasında yeniden deneme için hata fırlatma |
| `tests/test_alert.py` | Eşik mesajı, bekleme süresi, cihaz başına ayrı bekleme, eşik altında uyarı olmaması, e-posta hatasında bekleme süresinin geri alınması |
| `tests/test_e2e_local.py` | Simülatör → gerçek MQTT broker → köprü → `ingest` Lambda kodu → sahte InfluxDB |
| `tests/test_tls_mode.py` | Simülatörün AWS modu: cihaz sertifikasıyla karşılıklı TLS; sertifikasız istemcinin reddi |
| `tests/test_report_metrics.py` | Kayıp ve gecikme ölçüm betiği |

Uçtan uca test 3 cihazla 0,2 saniye aralıkla 2,5 saniye yayın yapar ve şunları doğrular: broker'ın onayladığı her mesaj veritabanına yazılmıştır, hiçbir cihazın sıra numarasında boşluk yoktur (mesaj kaybı yok) ve eşiği aşan tek cihaz için tam olarak bir uyarı üretilmiştir.

CloudFormation şablonu `cfn-lint` ile `eu-north-1` bölgesi için denetlenmiştir; paketlenmiş şablonda hata veya uyarı yoktur.

### 10.2 Yerel çalıştırma sonuçları (Docker)

Sistem 28.12.2026 tarihinde yerel modda çalıştırıldı: Mosquitto, köprü, InfluxDB 2.7, Grafana 11.4 ve 3 cihazlı simülatör (5 saniye aralık). Aşağıdaki tablo, 10 dakikalık kesintisiz bir pencere için `python3 scripts/report_metrics.py --minutes 10` komutunun çıktısıdır.

| Cihaz | Alınan | Beklenen | Kayıp % | Gecikme p50 (ms) | Gecikme p95 (ms) | En yüksek (ms) |
|---|---|---|---|---|---|---|
| dev-01 | 120 | 120 | 0,00 | 2 | 11 | 26 |
| dev-02 | 120 | 120 | 0,00 | 8 | 19 | 46 |
| dev-03 | 120 | 120 | 0,00 | 9 | 24 | 49 |

Gözlemler:

- **Mesaj kaybı yok:** 360 mesajın tamamı veritabanına yazıldı; hiçbir cihazın sıra numarasında boşluk yok. Çalıştırmanın tamamında köprü 525 ölçüm yazdı, hiçbirini reddetmedi.
- **Gecikme:** Ölçüm anından veritabanına yazmaya kadar geçen süre ortanca 2–9 ms, en yüksek 49 ms. Bu değerler aynı makinedeki yerel ağ içindir; AWS'de internet üzerinden TLS bağlantısı ve Lambda çağrısı ekleneceği için daha yüksek olması beklenir.
- **Uyarı kuralı:** `dev-02` 60 saniye boyunca (12 ölçüm) eşiğin üstünde kaldı ve tam olarak bir uyarı üretildi; bekleme süresi çalışıyor.
- **Uzun çalışma (30.12.2026):** Konteynerler iki gün açık bırakıldı. Bu sürede cihaz başına 12.122, toplam 36.366 mesaj yazıldı; sıra numaralarında boşluk yok (kayıp %0), köprü hiçbir mesajı reddetmedi. Bilgisayar uykudayken yayın durduğu için süre kesintisiz değildir.
- **Pano:** Veri kaynağı ve pano elle kurulum yapılmadan otomatik yüklendi; panellerin tamamı veri gösterdi (bkz. [Canlı panel](#6-canlı-panel)).
- **Bellek kullanımı:** InfluxDB yaklaşık 88 MB, Grafana yaklaşık 93 MB. İkisi birlikte 1 GB bellekli bir t3.micro sunucuya sığar.

### 10.3 AWS üzerindeki ölçümler

> AWS hesabının doğrulaması sürdüğü için bu bölüm henüz doldurulamamıştır. Tablo, AWS kurulumundan sonra EC2 üzerinde `sudo python3 scripts/report_metrics.py --minutes 30` komutunun çıktısıyla doldurulacaktır.

| Ölçüm | Değer |
|---|---|
| Test süresi ve cihaz sayısı | `[AWS kurulumundan sonra]` |
| Gönderilen / veritabanına yazılan mesaj | `[AWS kurulumundan sonra]` |
| Mesaj kaybı (%) | `[AWS kurulumundan sonra]` |
| Uçtan uca gecikme, ortanca / p95 (ms) | `[AWS kurulumundan sonra]` |
| Eşik aşımından e-postanın gelmesine kadar geçen süre | `[AWS kurulumundan sonra]` |
| 60 saniyelik eşik aşımında gelen e-posta sayısı (beklenen: 1) | `[AWS kurulumundan sonra]` |

Konsol ekran görüntüleri (CloudFormation yığını, IoT Core cihazları, Lambda izleme grafikleri) AWS kurulumundan sonra eklenecektir; liste [docs/screenshots/README.md](docs/screenshots/README.md) dosyasındadır.

## 11. Maliyet

Aşağıdaki fiyatlar yaklaşık liste fiyatlarıdır ve bölgeye, tarihe ve hesabın ücretsiz kullanım haklarına göre değişir; kesin değer için [AWS Pricing Calculator](https://calculator.aws/) kullanılmalıdır. Hesap 3 cihaz ve 5 saniyelik aralık içindir (saatte 2.160, ayda yaklaşık 1,56 milyon mesaj). Ücretsiz kullanım hakları hesaba katılmamıştır.

| Kalem | Birim fiyat (yaklaşık) | 3 günlük demo | 30 gün kesintisiz |
|---|---|---|---|
| EC2 t3.micro | 0,011 USD / saat | 0,79 | 7,92 |
| Genel IPv4 adresi | 0,005 USD / saat | 0,36 | 3,60 |
| EBS gp3, 16 GB | 0,10 USD / GB-ay | 0,16 | 1,60 |
| IoT Core mesajlaşma | 1,00 USD / milyon mesaj | 0,16 | 1,56 |
| IoT Core bağlantı | 0,08 USD / milyon dakika | < 0,01 | 0,01 |
| IoT Core kurallar | 0,15 USD / milyon tetikleme + 0,15 USD / milyon eylem | 0,05 | 0,47 |
| Lambda (128 MB, ~100 ms varsayımı) | 0,20 USD / milyon istek + süre | 0,06 | 0,63 |
| DynamoDB, SNS, CloudWatch Logs | kullanım çok düşük | < 0,05 | < 0,50 |
| **Toplam (yaklaşık)** | | **≈ 1,6 USD** | **≈ 16 USD** |

Maliyetin yaklaşık dörtte üçü sürekli çalışan sunucudan (EC2 + IP adresi + disk) gelir; mesaj başına ücretlenen sunucusuz bileşenlerin payı küçüktür.

**Maliyeti düşürmek için alınan önlemler**

- Kurulum betiği, aylık 5 USD sınırının %80'ine ulaşıldığında e-posta gönderen bir **AWS Budgets** uyarısı oluşturur.
- InfluxDB ve Grafana tek bir t3.micro üzerinde çalışır; yönetilen sürümleri kullanılmadı.
- CloudWatch kayıtları 14 gün, InfluxDB verisi 30 gün saklanır.
- NAT Gateway kullanılmadı: `ingest` Lambda'sı VPC içinde yalnızca InfluxDB ile konuşur, internete çıkması gerekmez.
- Proje bitince `scripts/cleanup.sh` tüm kaynakları siler.

**Gerçekleşen harcama**

Bu raporun yazıldığı tarihte (28.12.2026) AWS'de henüz kaynak oluşturulmamıştır; harcama 0 USD'dir. Hesap AWS'nin ücretsiz planındadır (100 USD kredi; bu planda karttan ücret çekilmez). AWS kurulumu yapıldıktan sonra bu bölüm Billing sayfasındaki gerçek değerlerle güncellenecektir.

| | |
|---|---|
| Kaynakların çalıştığı süre | `[AWS kurulumundan sonra]` |
| Toplam harcama | `[AWS kurulumundan sonra]` |

## 12. Kaynakların silinmesi

```bash
./scripts/cleanup.sh
```

Betik onay ister, ardından sırasıyla cihaz sertifikalarını ve *Thing* kayıtlarını, CloudFormation yığınını (EC2, Lambda, IoT kuralları, DynamoDB, SNS, kayıt grupları), Lambda paketlerinin durduğu S3 kovasını ve bütçe uyarısını siler. Sıra önemlidir: IoT politikası bir sertifikaya bağlıyken silinemez.

Betik bittikten sonra konsolda EC2, IoT Core, Lambda ve CloudFormation sayfalarının boş olduğu kontrol edilmelidir.

Yerel modda çalışan konteynerleri ve verilerini silmek için: `docker compose --profile local down -v`

## 13. Sınırlamalar ve geliştirme fikirleri

- **Tek sunucu:** InfluxDB tek hata noktasıdır ve yedeği alınmaz. Üretimde yönetilen bir zaman serisi veritabanı veya düzenli EBS anlık görüntüleri kullanılmalıdır.
- **Tampon yok:** Veritabanı uzun süre kapalı kalırsa o aralıktaki veri kaybolur. IoT kuralı ile Lambda arasına bir SQS kuyruğu ve başarısız mesajlar için ölü mektup kuyruğu (DLQ) eklenebilir.
- **Mesaj başına bir Lambda çağrısı:** Cihaz sayısı arttığında mesajları toplu yazmak (SQS toplu tetikleme veya Kinesis) daha ucuz olur.
- **HTTPS ve gizli bilgi yönetimi:** bkz. [Güvenlik](#8-güvenlik).
- **Uyarı kapanışı:** Değer normale döndüğünde "düzeldi" bildirimi gönderilmez.
- **Cihaz yaşam döngüsü:** Sertifika yenileme ve toplu cihaz kaydı (fleet provisioning) kapsam dışıdır.

## 14. Kaynaklar

- AWS IoT Core Geliştirici Kılavuzu — kurallar ve SQL başvurusu: <https://docs.aws.amazon.com/iot/latest/developerguide/iot-rules.html>
- AWS IoT Core politika değişkenleri: <https://docs.aws.amazon.com/iot/latest/developerguide/thing-policy-variables.html>
- AWS IoT Core fiyatlandırma: <https://aws.amazon.com/iot-core/pricing/>
- Amazon EC2 isteğe bağlı fiyatlandırma: <https://aws.amazon.com/ec2/pricing/on-demand/>
- AWS Lambda eşzamansız çağrı ve yeniden deneme: <https://docs.aws.amazon.com/lambda/latest/dg/invocation-async.html>
- InfluxDB v2 yazma API'si ve line protocol: <https://docs.influxdata.com/influxdb/v2/write-data/>
- Grafana provisioning: <https://grafana.com/docs/grafana/latest/administration/provisioning/>
- Eclipse Paho MQTT Python istemcisi: <https://eclipse.dev/paho/files/paho.mqtt.python/html/>
- YZM361 Bulut Bilişim ders notları ve laboratuvar örnekleri (Lambda, DynamoDB, EC2)

## 15. Yapay zekâ kullanım beyanı

Bu projede yapay zekâ aracı olarak **Anthropic Claude (Claude Code)** kullanılmıştır.

**Yapay zekâ ile üretilenler:** mimari tasarım önerisi; simülatör, Lambda fonksiyonları ve yerel köprünün kaynak kodu; CloudFormation şablonu ve kurulum/temizlik betikleri; Grafana pano tanımı; otomatik testler; mimari diyagram, bu raporun taslağı, demo videosunun görüntüleri ve anlatım metni. Bölüm 10.2'deki yerel çalıştırma, ölçümler ve pano ekran görüntüleri de yapay zekâ aracı tarafından alınmıştır.

**Öğrencinin kendi yaptıkları:** GitHub deposunun açılması; AWS hesabının açılması ve konsola giriş; AWS hesap doğrulaması beklenirken yerel modla ara teslim yapılması kararı; yerel çalıştırma için gereken araçların kendi bilgisayarıma kurulmasının onaylanması; demo videosunun kendi sesimle anlatımı ve projenin teslimi.

Kodun, testlerin, altyapı tanımının ve rapor metninin büyük bölümü yapay zekâ aracıyla üretilmiştir; bunu açıkça belirtiyorum. Projenin içeriğinden ve doğruluğundan ben sorumluyum.
