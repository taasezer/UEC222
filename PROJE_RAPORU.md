# UEC222 — Python ile Algoritma ve Programlamaya Giriş Dönem Proje Raporu

**Proje Adı:** Python ile Veritabanı İlişki Keşfi ve Görselleştirme Aracı Geliştirme  
**Öğrenci Adı Soyadı:** Taha Sezer  
**Öğrenci Numarası:** 240609065  
**Ders:** UEC222 — Python ile Algoritma ve Programlamaya Giriş (2026 Güz)  
**Öğretim Görevlisi:** Dr. Sabri Mumcu  
**Tarih:** 14 Aralık 2026  

---

## 1. Projenin Amacı ve Kapsamı

İlişkisel veritabanlarında tablolar arasındaki bağlar ideal olarak `Primary Key (PK)` ve `Foreign Key (FK)` kısıtlarıyla açıkça tanımlanır. Ancak gerçek işletme veritabanlarında veya zamanla büyüyen sistemlerde pek çok ilişki FK kısıtı konulmadan yalnızca uygulama katmanında yaşatılır (örneğin `Customers.CustomerID` ile `Orders.ClientNumber`).

Bu projede, verilen bir **SQLite, PostgreSQL veya MySQL** veritabanını **değiştirmeden (salt-okunur / read-only)** analiz ederek:
1. Veritabanındaki tüm tablo, kolon, veri tipi, kayıt sayısı, `NULL` ve benzersiz değer sayılarını çıkaran,
2. Veri tipi uyumlu kolon çiftlerini Pandas kullanarak karşılaştıran (büyük kolonlarda deterministik örneklem ön elemesi ile),
3. Tanımlı FK'ların yanı sıra veriden **tanımsız olası ilişkileri** (farklı isimli kolonlar, kendine referanslar ve isimleri farklı olsa bile veri kapsamasından yakalanan bileşik anahtarlar dâhil) keşfeden,
4. İlişkileri `1:1`, `1:N` ve `N:M adayı` olarak sınıflandırıp `0–100` arası **güven skoru** hesaplayan, yetim (orphan) kayıtları ve Jaccard benzerliğini raporlayan,
5. **NetworkX** ile merkezilik/hub analizi yapıp iki tablo arası en kısa `JOIN` yolunu ve otomatik `ALTER TABLE ... ADD FOREIGN KEY` / `SELECT ... JOIN` SQL kodlarını üreten,
6. Sonuçları hem statik (**SVG, PNG, Graphviz `.dot`, Mermaid `.mmd`**) hem **interaktif HTML ERD / PyVis ağ grafiği** olarak görselleştiren,
7. Tablo, **CSV**, **SQL** ve çok sayfalı **Excel (`.xlsx`)** raporu üreten modüler bir Python uygulaması geliştirilmiştir.

---

## 2. Sistem Mimarisi ve Modüller

Uygulama `iliski_kesfi/` paketi altında ödevdeki 7 modülle birebir örtüşen modüler bir yapıda tasarlanmıştır:

| Modül | Dosya | Görev |
|---|---|---|
| **MODÜL 1** | `iliski_kesfi/m1_connection.py` | Çoklu veritabanı bağlantısı: yerel SQLite (`?mode=ro` + `PRAGMA query_only`) ve PostgreSQL/MySQL (`SQLAlchemy` salt-okunur oturumu) |
| **MODÜL 2** | `iliski_kesfi/m2_metadata.py` | SQLite `PRAGMA` ve `SQLAlchemy inspect()` ile şema çıkarımı; Pandas ile kolon profilleri (`NULL`, benzersizlik, min/max) |
| **MODÜL 3** | `iliski_kesfi/m3_comparison.py` | Tip uyumluluğu, anahtar elemesi, büyük kolonlarda örneklem ön elemesi, `isin()`, Jaccard, yetim kayıt tespiti ve `merge()` |
| **MODÜL 4** | `iliski_kesfi/m4_discovery.py` | Çok aşamalı performans ön elemesi, tekli/bileşik (isim + veri tabanlı)/kendine-referans keşfi, `analyze_relationship()` |
| **MODÜL 5** | `iliski_kesfi/m5_scoring.py` | `1:1` / `1:N` / `N:M adayı` sınıflandırması, 5 ölçütlü güven skoru, eş anlamlı isim analizi ve yanlış pozitif cezaları |
| **MODÜL 6A** | `iliski_kesfi/m6_erd.py` | Katmanlı ERD yerleşimi, SVG, PNG (Pillow), İnteraktif HTML (tıklanabilir tablo ve kenarlar), PyVis HTML, Graphviz `.dot` ve Mermaid `.mmd` |
| **MODÜL 6B** | `iliski_kesfi/m6_graph_sql.py` | NetworkX graf analizi (hub/izole/kök/yaprak tablolar, en kısa `JOIN` yolu) ve otomatik `ALTER TABLE` / `JOIN` SQL üretimi |
| **MODÜL 7** | `iliski_kesfi/m7_reporting.py` | Konsol tablo çıktısı, UTF-8 BOM CSV, SQL raporu ve biçimlendirilmiş 7 sayfaya kadar Excel (`analiz_raporu.xlsx`) |
| **Giriş** | `main.py` | Çoklu DB CLI arayüzü (`--db`, `--schema`, `--out`, `--max-rows`, `--join-from`, `--join-to`, `--quiet`) |

---

## 3. Kullanılan Algoritmalar ve Veri Karşılaştırma Yöntemleri

### 3.1. Salt-Okunur Bağlantı ve Hata Yönetimi (`m1_connection.py`)
* Bağlantı açılmadan önce dosyanın varlığı, klasör olmadığı, boyutunun 0 bayt olmadığı ve ilk 16 baytının `"SQLite format 3\x00"` başlığıyla eşleştiği kontrol edilir.
* SQLite bağlantısı `file:...?mode=ro` URI parametresiyle açılır ve ek güvence olarak `PRAGMA query_only = ON` çalıştırılır. Testlerde `INSERT` denemesinin `sqlite3.OperationalError` ile engellendiği doğrulanmıştır.
* Tablo ve kolon isimleri `quote_identifier()` ile çift tırnak içinde kaçışlanarak SQL sözdizimi hataları önlenir.

### 3.2. Metadata Çıkarma ve Kolon Profilleme (`m2_metadata.py`)
* Tablo listesi `sqlite_master` üzerinden (`sqlite_%` iç tabloları hariç) alınır.
* Her tablo için `PRAGMA table_info`, `PRAGMA foreign_key_list` ve `PRAGMA index_list` sorgulanarak PK, FK (bileşik FK'lar `id` ve `seq` alanlarıyla gruplanarak) ve `UNIQUE` kısıtları çıkarılır.
* Tablo verileri `pd.read_sql_query()` ile DataFrame'e aktarılır. Boş tablolar (`row_count == 0`, örn. `ArchiveNotes`) hata vermeden uyarı listesine eklenir ve veri karşılaştırmasının dışında bırakılır.
* Kolon değerleri `_normalize_values()` ile temizlenir: `NULL` değerler `dropna()` ile ayrılır, `1001.0` gibi tam sayı değerli `float` veriler `int64`'e, yalnızca rakamlardan oluşan metinler `integer_text` olarak tamsayıya dönüştürülür, metinlerin baş/son boşlukları kırpılır.

### 3.3. Performans Ön Elemesi ve Veri Karşılaştırma (`m3_comparison.py`, `m4_discovery.py`)
Tüm kolon çiftlerini doğrudan karşılaştırmak büyük veritabanlarında $O(N^2)$ maliyete yol açar. Bu nedenle çok aşamalı bir ön eleme uygulanır:
1. **Anahtar adayı elemesi (`is_key_candidate`):** Boş kolonlar, ondalıklı ölçüm değerleri (`REAL`), tarih/zaman (`date`), `BLOB`, tek bir sabit değer içeren kolonlar ve uzun/boşluklu serbest metinler (isim, adres, açıklama) aday havuzundan çıkarılır.
2. **Çift bazlı ön eleme:**
   * Aynı tablo içindeki kolonlar yalnızca biri tekil PK diğeri değilse (kendine referans adayı, örn. `Employees.EmployeeID` – `Employees.ManagerID`) karşılaştırılır.
   * Veri tipleri uyumsuz çiftler (`int` vs `text`) elenir.
   * Sayısal kolonlarda `[min, max]` değer aralıkları örtüşmeyen çiftler elenir.
   * İki kolon da tekrarlıysa (`N:M` adayı), yalnızca isim benzerliği yüksek (`>= 0.80`) olanlar karşılaştırılır.
* Test veritabanında bu ön eleme sayesinde **52 kolondan 37 anahtar adayı** seçilmiş, **666 olası kolon çiftinden yalnızca 96 tanesi** gerçek veri karşılaştırmasına girmiştir (%85,6 eleme oranı).

Karşılaştırmada her aday çifti için:
* Benzersiz değer kümeleri üzerinden `ua.isin(ub)` ile **ortak değer sayısı** ve **kapsama oranı** (`coverage = ortak_deger / child_benzersiz_sayisi`),
* Tüm `NULL` olmayan satırlar üzerinden `va.isin(ub).mean()` ile **satır eşleşme oranı** (`match_rate`),
* Bileşik anahtarlar için ise `drop_duplicates()` ve `merge(..., how="left", indicator=True)` ile **tuple bazlı kapsama ve eşleşme** hesaplanır.

### 3.4. İlişki Türü Belirleme Kuralları (`m5_scoring.py`)
Ödev dokümanındaki kural tablosu `classify_relationship()` fonksiyonunda birebir uygulanmıştır:

| Koşul | Atanan İlişki Türü |
|---|---|
| Her iki kolonda da değerler benzersiz (`is_unique=True`) ve ortak değer mevcut | `1:1` |
| Bir kolonda değerler benzersiz, diğerinde tekrarlı değerler bulunuyor | `1:N` (benzersiz taraf kaynak/parent) |
| Her iki kolonda da tekrarlı değerler bulunuyor | `N:M adayı` |
| Ortak değer bulunmuyor (`common_count == 0`) | `İlişki tespit edilmedi` |

Ayrıca aynı tablolar arasında birden fazla ortak kolon varsa, `N:M` adaylarının ortak bir üst tabloya bağlı **dolaylı ilişki** olup olmadığı (`DECISION_INDIRECT`) ve bileşik anahtarlar tarafından kapsanan tekli adayların (`DECISION_ALTERNATIVE`) ayrımı `m4_discovery._decide()` içinde yapılır.

### 3.5. Güven Skoru Algoritması ve Yanlış Pozitif Analizi (`m5_scoring.py`)
Her ilişki adayı 5 ana ölçüte göre toplam **100 puan** üzerinden değerlendirilir:

| Ölçüt | Ağırlık | Açıklama |
|---|---|---|
| Ortak değerlerin kapsama oranı | **35** | Çocuk (N) kolondaki benzersiz değerlerin kaynak (1) kolonda bulunma oranı |
| Kolon isimlerinin benzerliği | **20** | Tam eşleşme (1.0), eş anlamlı token sözlüğü (`Customer`~`Client`~`Buyer`, `Code`~`CityCode` -> 0.90) ve `SequenceMatcher`/Jaccard |
| Veri tiplerinin uyumluluğu | **10** | Aynı tip (`1.0`), uyumlu (`0.9`), sayı–sayısal metin (`0.7`) |
| Kolonların benzersizlik durumu | **15** | `1:1` veya `1:N` yapısında kaynak benzersizse tam puan (kaynakta `NULL` varsa `-5`) |
| PK / FK / UNIQUE tanımları | **20** | Tanımlı FK (`20`), tekil PK (`12`), `UNIQUE` index (`10`), yalnızca veride benzersiz (`4`) |

Ortak değer içermesine rağmen gerçekte ilişkili olmayan tesadüfi çakışmaları (yanlış pozitifleri) elemek için şu ceza kuralları uygulanır:
* **Çok az ortak değer (`<3` ise `-20`, `<5` ise `-10`)**,
* **Düşük kapsama (`<%80` ise `-15`):** Çok sayıda yetim (orphan) kayıt varsa,
* **Bağımsız otomatik artan PK çakışması (`-25`):** İki tablonun kendi `1..N` PK'ları isim benzerliği olmadan örtüşüyorsa (örn. `AuditLog.LogID` vs `Employees.EmployeeID`),
* **Ölçüm kolonu cezası (`-25`):** `Quantity`, `Amount`, `Price`, `Level`, `Year` gibi anahtar olmayan sayısal kolonlar,
* **İsim uyumsuzluğu cezası (`-20`):** İsim benzerliği `< 0.4` ve kolon adı hedef tabloyu çağrıştırmıyorsa,
* **Düşük kardinalite (`<=5` farklı değer ve anahtar eki yoksa `-10`)**,
* **Küçük ardışık sayı dizileri (`1..n` örtüşmesi `-10`)**.

Sınıflandırma eşikleri:
* Veritabanında tanımlı FK: **`Kesin (tanımlı FK)`**
* Tanımsız ve skor `>= 75`: **`Olası – güçlü`**
* Tanımsız ve `50 <= skor < 75`: **`Olası – zayıf`**
* Skor `< 50`: **`Reddedildi`**

---

## 4. Test Veritabanı Tasarımı ve Elde Edilen Sonuçların Yorumlanması

`create_test_db.py` ile sabit rastgele tohum (`SEED = 240609065`) kullanılarak **13 tablo ve 52 kolondan** oluşan tekrar üretilebilir bir e-ticaret veritabanı (`data/test_veritabani.db`) oluşturulmuştur. Veritabanında özellikle şu senaryolar test edilmiştir:

* **Tanımlı FK'lar (4 adet):** `Categories -> Products`, `Employees -> Orders`, `Orders -> OrderDetails`, `OrderDetails -> Shipments` (bileşik FK).
* **Tanımsız gizli ilişkiler (8 adet):** Farklı isimli kolonlar (`Customers.CustomerID -> Orders.ClientNumber`, `Customers.CustomerID -> Invoices.BuyerID`, `Cities.Code -> Customers.CityCode`), `1:1` ilişkiler (`Employees -> EmployeeDetails`, `Orders -> Invoices`), bileşik ilişki (`OrderDetails -> Returns`), kendine referans (`Employees.EmployeeID -> Employees.ManagerID`), `Products -> OrderDetails`.
* **Zorlayıcı kenar durumları:** `Invoices.BuyerID` içinde `NULL` ve yetim kayıt (`1999`), `ArchiveNotes` boş tablosu, `AuditLog.LogID` (`1..40`), `AuditLog.UserLevel` (`1..5`) ve `OrderDetails.Quantity` (`1..10`) yanlış pozitif tuzakları.

### Tespit Edilen İlişkiler ve Neden Kesin/Olası Değerlendirildikleri

| Kaynak Tablo.Kolon | Hedef Tablo.Kolon | Tür | Güven | Eşleşme | Sınıflandırma ve Değerlendirme Gerekçesi |
|---|---|---|---|---|---|
| `Categories.CategoryID` | `Products.CategoryID` | `1:N` | `%100.0` | `%100.0` | **Kesin:** Şemada FK olarak tanımlı ve verideki tüm kayıtlar eşleşiyor. |
| `Employees.EmployeeID` | `Orders.EmployeeID` | `1:N` | `%100.0` | `%100.0` | **Kesin:** Şemada FK olarak tanımlı; `Orders.EmployeeID` içindeki NULL dışı tüm değerler geçerli. |
| `Orders.OrderID` | `OrderDetails.OrderID` | `1:N` | `%100.0` | `%100.0` | **Kesin:** Şemada FK olarak tanımlı ve %100 kapsama var. |
| `OrderDetails.(OrderID, ProductID)` | `Shipments.(OrderID, ProductID)` | `1:N` | `%100.0` | `%100.0` | **Kesin:** Şemada bileşik FK olarak tanımlı; kısmi gönderiler nedeniyle 1:N ilişkisi doğrulandı. |
| `Employees.EmployeeID` | `EmployeeDetails.EmployeeID` | `1:1` | `%92.0` | `%100.0` | **Olası – güçlü:** FK kısıtı yok; ancak iki kolonda da değerler benzersiz, isimler birebir aynı ve detay kayıtlarının %100'ü çalışanlarda mevcut. |
| `Orders.OrderID` | `Invoices.OrderID` | `1:1` | `%92.0` | `%100.0` | **Olası – güçlü:** FK kısıtı yok; faturalanan 45 siparişin tamamı `Orders` içinde benzersiz şekilde eşleşiyor. |
| `Products.ProductID` | `OrderDetails.ProductID` | `1:N` | `%92.0` | `%100.0` | **Olası – güçlü:** Şemada yalnızca `OrderID` FK yapılmış, `ProductID` unutulmuş; veri içeriği %100 eşleşiyor. |
| `OrderDetails.(OrderID, ProductID)` | `Returns.(OrderID, ProductID)` | `1:1` | `%92.0` | `%100.0` | **Olası – güçlü:** İade tablosundaki `(OrderID, ProductID)` ikililerinin %100'ü `OrderDetails` bileşik PK'sı ile örtüşüyor. |
| `Cities.Code` | `Customers.CityCode` | `1:N` | `%90.0` | `%100.0` | **Olası – güçlü:** İsimler farklı olmasına rağmen `Code` genel eki tablo adı (`Cities`) ile eşleştirildi ve şehir kodlarının %100'ü örtüştü. |
| `Customers.CustomerID` | `Orders.ClientNumber` | `1:N` | `%90.0` | `%100.0` | **Olası – güçlü:** İsimler tamamen farklı (`CustomerID` vs `ClientNumber`), ancak `Client`~`Customer` eş anlamlılık sözlüğü ve %100 veri kapsama ile keşfedildi. |
| `Customers.CustomerID` | `Invoices.BuyerID` | `1:N` | `%88.7` | `%97.7` | **Olası – güçlü:** `BuyerID` içinde `NULL` ve 1 adet yetim kayıt (`1999`) bulunmasına rağmen %96 kapsama ve eş anlamlı isim nedeniyle güçlü aday olarak yakalandı. |
| `Employees.EmployeeID` | `Employees.ManagerID` | `1:N` | `%80.0` | `%100.0` | **Olası – güçlü:** Aynı tablo içinde kendine referans (self-join); az sayıda yönetici (3 farklı değer) nedeniyle `-10` ceza alsa da %80 skorla korundu. |

**Yanlış Pozitiflerin Elenmesi:** `AuditLog.LogID` (`1..40`), `OrderDetails.Quantity` (`1..10`) ve `AuditLog.UserLevel` (`1..5`) kolonları değer olarak `Employees.EmployeeID` veya `Categories.CategoryID` ile %100 örtüşmesine rağmen ölçüm/bağımsız PK/isim uyumsuzluğu cezaları nedeniyle `Reddedildi` sınıfına düşerek rapora ve ERD'ye yanlış ilişki olarak girmemiştir.

### İkinci Alan Doğrulaması: Üniversite Bilgi Sistemi (`universite_ornek.db`)
Algoritmanın tek bir şemaya bağlı kalmadığını göstermek amacıyla `create_test_db.py` içine **8 tablo ve 29 kolondan** oluşan ikinci bir veritabanı (`data/universite_ornek.db`: `Faculties`, `Departments`, `Instructors`, `Students`, `StudentProfiles`, `Courses`, `Enrollments`, `LibraryLoans`) eklenmiştir. Uygulama burada da `210` olası çiftten `47` tanesini karşılaştırarak (%77,6 eleme) **2 tanımlı FK ve 7 tanımsız gizli ilişkiyi** (`StudentProfiles.StudentID` 1:1, `Students.AdvisorID`, `LibraryLoans.BorrowerID`, `Enrollments` vb.) sıfır yanlış pozitif ile tespit etmiş, `Credits`, `SemesterNo` ve `EnrollmentYear` tuzak kolonlarını elemiştir (çıktılar: `cikti_universite/`).

---

## 5. Görselleştirme ve Raporlama Çıktıları

Uygulama çalıştırıldığında `cikti/` klasörüne aşağıdaki dosyaları otomatik olarak üretir:
* **`erd.svg` ve `erd.png`:** Her tablonun ayrı kutu olarak çizildiği; PK/FK etiketlerinin, kolon isimlerinin ve veri tiplerinin gösterildiği; tanımlı FK'ların **düz mavi çizgi**, keşfedilen ilişkilerin **kesikli yeşil çizgi** ile ayırt edildiği yüksek çözünürlüklü ERD diyagramları.
* **`erd_interaktif.html` (Bonus):** Tarayıcıda açılabilen, tablo kutularının sürüklenebildiği, **bir tabloya tıklandığında kolon istatistiklerini (`NULL`, benzersizlik, tip), bir ilişki çizgisine tıklandığında ise güven skoru dökümünü, Jaccard/yetim bilgisini ve cezaları gösteren; ayrıca Genel Özet panelinde NetworkX hub/izole tablo özetini ve kopyalanabilir `ALTER TABLE` / `JOIN` SQL kodlarını sunan** etkileşimli ERD.
* **`iliski_agi_pyvis.html`:** PyVis kütüphanesiyle oluşturulmuş fizik tabanlı etkileşimli ağ grafiği.
* **`erd.dot` ve `erd.mmd`:** Graphviz ve Mermaid (`erDiagram` / `graph TD`) kaynak dosyaları.
* **`iliski_raporu.csv`, `kolon_profilleri.csv`, `onerilen_fk_ve_join.sql` ve `analiz_raporu.xlsx`:** Tespit edilen ilişkileri, Jaccard ve yetim kayıt sayılarını, NetworkX graf metriklerini (`Graf_Analizi`, `Yetim_Kayitlar`), tüm tablo/kolon profillerini, elenen değerlendirmeleri ve keşfedilen ilişkiler için otomatik `ALTER TABLE` / `INNER JOIN` SQL kodlarını içeren çıktı dosyaları.

### Doğrulama Testleri
`tests/test_iliski_kesfi.py` dosyasında bağlantı hataları, salt-okunur mod zorunluluğu, SQLAlchemy çoklu veritabanı adaptörü, PostgreSQL/MySQL URL normalizasyonu ve SQL lehçe biçimlendirmesi, boş tablo uyarısı, sınıflandırma, isim benzerliği, isimleri farklı bileşik anahtar keşfi, yetim değer tespiti, büyük kolon örneklem ön elemesi, NetworkX graf/JOIN yolu analizi, ikinci alan veritabanı (`universite_ornek.db`) ve tüm çıktı dosyalarının üretimini kapsayan **12 adet `pytest` testi** yazılmış ve tümü başarıyla geçmiştir (`12 passed`). (Not: PostgreSQL ve MySQL bağlantılarında yerel çalışan sunucu bulunmadığı için motor/lehçe/hata yönetimi testleri yapılmış, SQLAlchemy `inspect()` akışı `sqlite:///` üzerinden doğrulanmıştır.)

---

## 6. Yapay Zekâ Kullanımı ve Alıntı Referansı

### 6.1. Kullanılan Yapay Zekâ Araçları ve Özellikleri
Bu proje ödevinin geliştirilmesinde **Google Antigravity** geliştirme ortamı içerisindeki yapay zekâ kodlama asistanı (**Claude Opus 5.5 (High)** ve **Gemini 4 Hydrogen (High)** modelleri) kullanılmıştır.
* **Özellikler:** Doğrudan çalışma alanındaki dosyaları okuyabilme, Python kodu yazma ve düzenleme, terminal üzerinden kod ve test çalıştırma, PDF gereksinimlerini analiz etme ve üretilen PNG diyagram çıktısını görsel olarak inceleyip yerleşim hatalarını düzeltebilme.

### 6.2. Kullanılan Yöntemler ve Prompt Stratejisi
* **Adım adım modüler geliştirme:** Ödev PDF'indeki gereksinimler analiz edilerek doğrudan 7 modüllü (`m1_connection` – `m7_reporting`) bir paket mimarisi planlandı ve her modül tek sorumluluk ilkesiyle oluşturuldu.
* **Kullanılan ana prompt:** *"bu dönem ödevini yapmanı istiyorum ismim Taha Sezer numaram 240609065"*, *"devam et"*, *"daha üst seviye birşey yapsak he ne dersin"* ve *"algoritma ve çoklu vertabanı olsun"* yönlendirmeleri kullanılmıştır.
* **Doğrulama odaklı iterasyon:** İlk çalışan prototipin ürettiği `erd.png` görsel olarak incelendiğinde kenar etiketlerinin yan kutuların üzerine taştığı ve katman atlayan çizgilerin orta kutuları kestiği tespit edilmiş; bunun üzerine katman içi barycenter sıralaması, iki satırlı kompakt kenar etiketleri ve katman atlayan kavisli (arc) çizgi yönlendirmesi uygulanarak diyagram yeniden üretilmiştir.

### 6.3. Alıntı Yapılan Kod Parçaları
Bu projede başka bir öğrenciden veya dış kaynaktan kopyalanmış / alıntılanmış kod parçası **bulunmamaktadır**. Kullanılan tüm harici kütüphaneler (`pandas`, `openpyxl`, `graphviz`, `pyvis`, `networkx`, `sqlalchemy`, `psycopg2-binary`, `pymysql`, `Pillow`, `pytest`, `python-docx`) açık kaynaklı standart Python paketleridir.

---

## 7. Yaşanan Zorluklar, Kolaylıklar ve Edinilen Kazanımlar (Yorum Raporu)

### Yaşanan Zorluklar
1. **Yanlış pozitiflerin (False Positives) ayıklanması:** Sadece `isin()` ile değer eşleşmesine bakıldığında `AuditLog.LogID (1..40)` veya `OrderDetails.Quantity (1..10)` gibi sütunlar `Employees.EmployeeID (1..10)` veya `Categories.CategoryID (1..6)` ile %100 eşleşme veriyordu. Gerçek ilişkiler ile tesadüfi sayı örtüşmelerini ayırmak için ölçüm isim listesi, ardışık küçük dizi kontrolü, isim benzerliği ve bileşik anahtar kapsama önceliği kurallarını tasarlamak projenin en kritik algoritma zorluğu oldu.
2. **Graphviz sistem bağımlılığı:** Windows ortamında `pip install graphviz` tek başına `dot.exe` çalıştırılabilir dosyasını getirmediği ve sistem paket yöneticisi/ağ üzerinden otomatik kurulum başarısız olduğu için, yalnızca `.dot` dosyası üretmekle yetinmeyip saf Python ile bağımsız **SVG (`erd.svg`)** ve **Pillow ile PNG (`erd.png`)** çizim motoru yazılması gerekti. Bu çözüm uygulamanın her bilgisayarda ek kurulum gerektirmeden çalışmasını sağladı.
3. **ERD etiket yerleşimi ve çizgi çakışmaları:** Çok sayıda tablo ve ilişki olduğunda düz çizgiler ve uzun etiketler kutuların üzerine binebiliyordu. Topolojik katmanlama + barycenter sıralaması + kavisli kenar yönlendirmesi bu sorunu çözdü.

### Sağlanan Kolaylıklar
1. **Pandas kütüphanesi:** `pd.read_sql_query()`, `dropna()`, `isna().sum()`, `nunique()`, `duplicated()`, `isin()` ve `merge()` fonksiyonları sayesinde kolon profilleri ve bileşik anahtar karşılaştırmaları çok kısa ve okunaklı kodlarla yazılabildi.
2. **SQLite PRAGMA komutları:** `table_info`, `foreign_key_list` ve `index_list` sorguları şema bilgisini ekstra karmaşık SQL sorguları yazmadan hızlıca elde etmeyi sağladı.

### Edinilen Kazanımlar
* İlişkisel veritabanı tasarımı (`PK`, `FK`, `UNIQUE`, `1:1`, `1:N`, `N:M`, bileşik anahtarlar ve kendine referanslar) konusundaki teorik bilgilerin gerçek veri analiziyle nasıl doğrulandığı kavrandı.
* Büyük bir problemin tek bir dosya yerine 7 bağımsız, test edilebilir modüle bölünmesinin geliştirme ve hata ayıklama hızını nasıl artırdığı deneyimlendi.
* Salt-okunur veritabanı güvenliği, performans ön elemesi, veri temizleme/normalizasyon ve otomatik birim test (`pytest`) yazma alışkanlığı kazanıldı.
