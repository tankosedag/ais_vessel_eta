# AIS Vessel ETA

Geçmiş AIS seferlerinden bir rota modeli oluşturur. Yeni seferde gemi bir kilometre çizgisini geçtiğinde, geçmiş seferlerin ortalamasına göre ne kadar erken veya geç geldiğini ve tahmini varış saatini hesaplar.

## Nasıl kullanılır?

Python 3.10 veya üzeri gerekir. Komutlar Python’un standart kütüphanesiyle çalışır.

1. Geçmiş AIS kayıtlarını içeren `gecmis_seferler.csv` ile tahmin yapılacak `yeni_sefer.csv` dosyasını Python dosyalarının ve `excel_ais.xlsx` şablonunun bulunduğu klasöre koy.
2. Windows’ta bu klasörü aç. Dosya Gezgini’nin adres çubuğuna `cmd` yazıp Enter’a bas.
3. Aşağıdaki iki komutu sırayla çalıştır. CSV dosyalarının adları farklıysa tırnak içindeki adları değiştir.

```console
python model_egit.py --ais "gecmis_seferler.csv"
python sure_tahmini.py --ais "yeni_sefer.csv"
```

İlk komut geçmiş seferlerden `rota_modeli.json` dosyasını oluşturur. İkinci komut bu modeli okur ve aynı klasöre `tahminler.csv` ile `tahminler.xlsx` dosyalarını yazar.

## AIS kayıtları

CSV’de zaman damgası, enlem ve boylam sütunları bulunmalıdır. Kod `# Timestamp`, `Latitude` ve `Longitude` başlıklarını okuyabilir. `MMSI` kayıtları gemiye göre ayırmak için kullanılır. `SOG` bilgisi varsa liman ziyaretlerinin belirlenmesinde kullanılır. Zaman dilimi yazılmamışsa saatler UTC olarak işlenir.

Geçmiş kayıtlar iki limanı da kapsayan tamamlanmış seferler içermelidir. Her iki yönde tahmin üretmek için geçmiş veride iki yönde de sefer bulunmalıdır. Yeni seferin kaydı kalkış bölgesini ve en az bir kilometre çizgisindeki geçişi içermelidir.

## Süre hesabı

Her seyir yönünde bir geçmiş sefer referans olarak seçilir. Bu iz boyunca her 1.000 metrede bir geçiş çizgisi yerleştirilir. Bir geminin çizgiyi ne zaman geçtiği, çizginin iki yanındaki AIS noktalarından doğrusal enterpolasyonla hesaplanır. Model her çizgi için geçmiş seferlerin ortalama geçiş süresini ve ortalama kalan süresini saklar.

Yeni seferin geçiş süresinden ortalama geçiş süresi çıkarılır. Negatif fark erken, pozitif fark geç geçişi gösterir. Tahmini varış saati, çizginin geçildiği saate ortalama kalan süre eklenerek bulunur.

## Örnek çalışma

Sælvig ↔ Hou hattı için kaynak MMSI `219019887` olan geminin 37 gidiş ve 26 dönüş seferi kullanıldı. MMSI `206060606` olan simülasyon gemisi için iki yönde toplam 40 kilometre geçiş tahmini üretildi.

**Komut satırı.** Örnek dosya adlarıyla modelin oluşturulması ve tahminlerin yazılması.

![Sælvig ve Hou hattı için eğitim ve tahmin komutları](gorseller/cmd_ex.png)

**Excel çıktısı.** Her satır bir kilometre geçişini gösterir. Süre farkı, kalan süre ve tahmini varış saati ayrı sütunlarda yer alır.

![Gidiş ve dönüş yönlerinde 40 kilometre geçişinin Excel tablosu](gorseller/tahminler_xlsx.png)

**QGIS simülasyonu.** Sælvig ile Hou arasındaki seyir izi ve mor kilometre geçiş çizgileri.

![QGIS haritasında Sælvig ve Hou arasındaki rota ve kilometre geçiş çizgileri](gorseller/qgis_rota.png)

## Uygulama dosyaları

| Dosya | Görevi |
|---|---|
| `ais_rota.py` | AIS kayıtlarını okur, seferleri ayırır ve kilometre geçişlerini hesaplar. |
| `model_egit.py` | Geçmiş seferlerden `rota_modeli.json` dosyasını oluşturur. |
| `sure_tahmini.py` | Yeni seferin süre farkını ve varış tahminini hesaplar. |
| `excel_cikti.py` | Tahminleri Excel tablosuna aktarır. |
| `excel_ais.xlsx` | Excel çıktısında kullanılan şablondur. |

##Örnek Çalışma Dosyaları

Bu klasör içinde bulunan dosyalardan "gecmis_seferler.csv" orijinal AIS verileri değildir, sadece kullanılabilirliğini göstermek amacıyla filtrelenmiş ve düşük boyuta sahip filtreli AIS verileridir.
"yeni_sefer.csv" dosyası da yukarda bahsedildiği gibi, bir simülasyon gemisinden oluşturulmuş verilerdir.
