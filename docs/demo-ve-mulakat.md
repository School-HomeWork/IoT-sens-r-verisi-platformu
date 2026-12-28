# Demo videosu ve mülakat hazırlığı

Bu dosya teslim için bir çalışma notudur: video akışı, teslim kontrol listesi ve mülakatta gelebilecek sorular.

## 1. Teslim kontrol listesi

- [ ] AWS hesabında bütçe uyarısı var (kurulum betiği oluşturur; Billing → Budgets'tan doğrulayın)
- [ ] Depo GitHub'da, bağlantı danışmanla paylaşıldı
- [ ] Sistem AWS'de çalıştırıldı, pano veri gösteriyor
- [ ] Uyarı e-postası geldi
- [ ] `docs/screenshots/` altındaki 10 görüntü eklendi
- [ ] README'deki `[AWS kurulumundan sonra]` alanları (AWS ölçümleri, harcama) dolduruldu
- [ ] README'deki yapay zekâ kullanım beyanı kendi katkınızla tamamlandı
- [ ] Rapor PDF olarak LMS'e yüklendi
- [ ] 8–10 dakikalık video kendi sesinizle kaydedildi
- [ ] `./scripts/cleanup.sh` çalıştırıldı, kaynaklar silindi

## 2. Video akışı (8–10 dakika)

Video kendi sesinizle anlatılmalı ve kodun bir bölümü açıklanmalıdır. Kayıttan önce sistemi kurun, simülatörü `--spike-after 90` ile başlatmaya hazır tutun ve e-posta kutunuzu açık bırakın.

| Süre | Ekran | Anlatılacak |
|---|---|---|
| 0:00–0:45 | README başlığı ve mimari diyagram | Kendinizi tanıtın. Projenin amacı: sensör verisini MQTT ile buluta almak, saklamak, canlı göstermek, eşikte uyarmak. |
| 0:45–2:00 | Mimari diyagram | Veri yolunu soldan sağa anlatın: simülatör → IoT Core → Kural 1 → Lambda → InfluxDB → Grafana. Sonra uyarı yolunu: Kural 2 → Lambda → DynamoDB + SNS. İki yolun bağımsız olduğunu söyleyin. |
| 2:00–3:00 | AWS konsolu: CloudFormation yığını, IoT Core Things ve Rules | Altyapının koddan kurulduğunu gösterin. Bir cihazın sertifikasını ve politikasını açın. |
| 3:00–4:30 | CloudShell: simülatörü başlatın; Grafana panosu | Cihazların bağlandığını ve değerlerin aktığını gösterin. Panodaki panelleri tek tek açıklayın; cihaz seçicisini kullanın. |
| 4:30–6:30 | Kod: `functions/ingest/app.py` ve `functions/alert/app.py` | **Kod açıklaması.** `to_line_protocol`: doğrulama ve neden `device_id`'nin konudan alındığı. `claim_alert_slot`: koşullu yazma ile bekleme süresi ve neden atomik olduğu. |
| 6:30–8:00 | Grafana + e-posta kutusu | 90. saniyede `dev-02` eşiği aşar: panoda kırmızıya dönüşü, eşik çizgisini ve gelen e-postayı gösterin. 60 saniyede yalnızca bir e-posta geldiğini vurgulayın. |
| 8:00–9:00 | README güvenlik ve maliyet bölümleri | Cihaz başına sertifika, en az yetki, kapalı portlar. Maliyetin çoğunun EC2 olduğunu ve bütçe uyarısını anlatın. |
| 9:00–9:30 | Terminal: `./scripts/cleanup.sh` | Kaynakların silindiğini gösterin. Sınırlamalardan birini ve nasıl geliştirileceğini söyleyin. |

### Yerel modla kayıt (AWS kurulumu yapılmadan)

AWS hesabının doğrulaması sürerken video yerel sistemle çekilebilir. Kayıttan önce `docker-compose --profile local up -d` ile sistemi yeniden başlatın; `dev-02` başlangıçtan 90 saniye sonra 60 saniyeliğine eşiği aşar.

| Süre | Ekran | Anlatılacak |
|---|---|---|
| 0:00–0:45 | README başlığı ve mimari diyagram | Kendinizi tanıtın, projenin amacını söyleyin. AWS kurulumunun hesap doğrulamasını beklediğini, videonun yerel modu gösterdiğini baştan belirtin. |
| 0:45–2:15 | Mimari diyagram | AWS mimarisini anlatın; ardından yerel modda hangi parçanın neyin yerini tuttuğunu söyleyin: Mosquitto ↔ IoT Core, `local/bridge.py` ↔ IoT kuralları, InfluxDB ve Grafana aynı. |
| 2:15–3:00 | Terminal: `docker-compose ps`, `docker-compose logs -f simulator` | Beş konteyneri ve cihazların yayın yaptığını gösterin. |
| 3:00–4:30 | Grafana panosu (`http://localhost:3000`) | Panelleri tek tek açıklayın; cihaz seçicisini kullanın. |
| 4:30–6:30 | Kod: `functions/ingest/app.py`, `functions/alert/app.py`, `infra/template.yaml` içindeki iki kural | **Kod açıklaması.** `to_line_protocol` doğrulaması; `claim_alert_slot` koşullu yazması; kuralların SQL'i. |
| 6:30–8:00 | Grafana + `docker-compose logs bridge` | Eşik aşımını panoda ve köprü kaydındaki tek `UYARI:` satırında gösterin. |
| 8:00–9:00 | README bölüm 10.2 ve `pytest` çıktısı | Ölçümleri (kayıp, gecikme) ve 43 testin geçtiğini gösterin. |
| 9:00–9:45 | README güvenlik ve maliyet bölümleri | Cihaz başına sertifika, en az yetki, tahmini maliyet; AWS'ye kurulunca yapılacaklar. |

## 3. Olası mülakat soruları

**Neden AWS IoT Core? Kendi MQTT broker'ınızı kursaydınız?**
Yönetilen servis olduğu için sunucu, TLS sertifikası ve ölçekleme ile uğraşmıyorum. Cihaz başına sertifika ve politika hazır geliyor. Kural motoru mesajı SQL ile filtreleyip doğrudan Lambda'ya veriyor. Mosquitto'yu EC2'ye kursaydım bunların hepsini kendim yönetirdim ve broker tek hata noktası olurdu.

**MQTT neden HTTP yerine?**
Hafif bir yayınla/abone ol protokolü; başlığı küçük, bağlantı sürekli açık kalıyor, düşük güçlü cihazlar için tasarlanmış. QoS seviyeleri ile teslim garantisi veriyor. Cihaz ile veriyi işleyen taraf birbirini tanımak zorunda değil.

**QoS 1 ne demek, neden onu seçtiniz?**
"En az bir kez" teslim: broker mesajı PUBACK ile onaylayana kadar istemci yeniden gönderir. QoS 0'da ağ kesintisinde veri kaybolur. IoT Core QoS 2'yi desteklemez. QoS 1'in bedeli olası tekrar mesajdır; InfluxDB'de aynı zaman damgası ve aynı tag'lerle gelen nokta öncekinin üzerine yazıldığı için tekrar sorun yaratmaz.

**Neden InfluxDB? DynamoDB'de tutamaz mıydınız?**
Veri zaman damgalı ve sürekli ekleniyor; sorgular hep "son 15 dakika, 10 saniyelik ortalama" biçiminde. Zaman serisi veritabanı bunun için tasarlanmış: zaman aralığı sorguları, pencereli toplama, otomatik saklama süresi var. DynamoDB'de bu toplamaları uygulama tarafında yapmam gerekirdi. DynamoDB'yi yalnızca uyarı durumu gibi anahtar–değer işi için kullandım.

**InfluxDB'de tag ile field farkı nedir?**
Tag'ler indekslenir ve filtreleme/gruplama için kullanılır (`device_id`, `location`). Field'lar ölçülen değerlerdir ve indekslenmez (`temperature`, `humidity`). Sürekli değişen bir değeri tag yaparsam indeks şişer.

**Araya neden Lambda koydunuz?**
IoT Core'un InfluxDB'ye doğrudan yazan bir eylemi yok. Lambda aynı zamanda veriyi doğruluyor: bozuk veya aralık dışı değerler veritabanına girmiyor.

**`ingest` Lambda'sı neden VPC içinde, `alert` neden dışında?**
`ingest`, InfluxDB'nin özel IP adresine ulaşmak zorunda; port internete kapalı. `alert` ise DynamoDB ve SNS'in genel uç noktalarına gidiyor. VPC içine alsaydım internete çıkmak için NAT Gateway ya da VPC uç noktaları gerekirdi; ikisi de ek maliyet.

**EC2 çökerse ne olur?**
Tek hata noktası. Yazmalar başarısız olur, Lambda iki kez yeniden dener, sonra o aralıktaki veri kaybolur; pano açılmaz. Uyarı e-postaları etkilenmez çünkü uyarı yolu EC2'ye bağlı değil. Sunucu yeniden başlarsa konteynerler kendiliğinden açılır ve diskteki veri durur. Çözüm: araya SQS kuyruğu koymak ve yönetilen bir veritabanı ya da düzenli yedek kullanmak.

**Aynı cihaz için neden her mesajda e-posta gitmiyor?**
DynamoDB'ye koşullu yazma yapıyorum: "son uyarı yoksa ya da 5 dakikadan eskiyse yaz". Yazma başarılıysa e-posta gidiyor. Denetim ve yazma tek atomik işlem olduğu için aynı anda çalışan iki Lambda kopyası çift e-posta gönderemez.

**Bir cihaz başka bir cihazın adına veri gönderebilir mi?**
Hayır. IoT politikası cihazın yalnızca kendi adıyla bağlanmasına ve yalnızca kendi konusuna yayın yapmasına izin veriyor. Ayrıca `device_id` mesajın içinden değil konudan alınıyor.

**Cihazın özel anahtarı çalınırsa?**
O cihazın sertifikasını IoT Core'da pasif yapar veya iptal ederim; diğer cihazlar etkilenmez. Ortak parola kullansaydım hepsini değiştirmem gerekirdi.

**Parolaları nerede tutuyorsunuz?**
Depoda yok. Kurulum betiği rastgele üretiyor, CloudFormation'a `NoEcho` parametre olarak veriyor. Eksik yanı: token Lambda ortam değişkeninde ve EC2 başlangıç betiğinde duruyor. Üretimde Secrets Manager kullanırdım.

**1.000 cihaza çıksa ne değişir?**
IoT Core ve Lambda kendiliğinden ölçeklenir. Darboğaz tek EC2 üzerindeki InfluxDB olur. Mesaj başına Lambda çağrısı yerine SQS veya Kinesis ile toplu yazmaya geçerdim, veritabanını daha büyük ya da yönetilen bir örneğe taşırdım.

**Maliyetin en büyük kalemi ne?**
Sürekli çalışan EC2, genel IP adresi ve disk; toplamın yaklaşık dörtte üçü. Mesaj başına ücretlenen IoT Core ve Lambda'nın payı küçük.

**Neden CloudFormation?**
Kurulum tekrarlanabilir ve belgelenmiş oluyor; konsoldan elle tıklayarak kurulan bir şeyi unutmak kolay. Proje bitince tek komutla her şeyi silebiliyorum, bu da beklenmedik maliyeti önlüyor.

**Yerel mod ne işe yarıyor?**
Bulut hesabı olmadan geliştirme ve test. Mosquitto IoT Core'un, köprü de IoT kurallarının yerini alıyor. Köprü, AWS'de çalışan `ingest` kodunun aynısını çağırdığı için test edilen kod ile buluttaki kod aynı.
