# UEC222 — Python ile Veritabanı İlişki Keşfi ve Görselleştirme Aracı

**Öğrenci:** Taha Sezer (`240609065`)  
**Ders:** UEC222 — Python ile Algoritma ve Programlamaya Giriş (2026 Güz)  
**Öğretim Görevlisi:** Dr. Sabri Mumcu  

---

## Proje Özeti

Bu proje; **SQLite, PostgreSQL ve MySQL** veritabanlarına **salt-okunur (read-only)** bağlanarak yalnızca şemada tanımlı `Primary Key` / `Foreign Key` kısıtlarını okumakla kalmayan, aynı zamanda kolonların gerçek veri içeriklerini analiz ederek **veritabanında açıkça tanımlanmamış olası ilişkileri** (`1:1`, `1:N`, `N:M adayı`) otomatik keşfeden modüler bir Python aracıdır.

### Öne Çıkan Özellikler
* **Çoklu Veritabanı Desteği:** Yerel SQLite (`?mode=ro` + `PRAGMA query_only = ON`) ve `SQLAlchemy` üzerinden **PostgreSQL** (`psycopg2`) ile **MySQL** (`pymysql`) desteği.
* **Akıllı Keşif ve Eş Anlamlılık:** İsimleri farklı olsa bile aynı varlıkları tutan kolonları (`Customers.CustomerID` ↔ `Orders.ClientNumber`, `Invoices.BuyerID`, `Cities.Code` ↔ `Customers.CityCode`), kendine referansları (`Employees.EmployeeID` → `Employees.ManagerID`) ve **bileşik anahtarları** (isim ve veri tabanlı 2 aşamalı eşleşme) tespit eder.
* **Performans Ön Elemesi ve Yanlış Pozitif Filtresi:** Tip uyumluluğu, `[min, max]` aralık örtüşmesi ve büyük kolonlarda deterministik örneklem kontrolü ile test veritabanında olası çiftlerin **%85,6'sını** (`666 → 96`) ön eler; ölçüm kolonlarını (`Quantity`, `UserLevel`) ve tesadüfi ardışık ID çakışmalarını (`AuditLog.LogID`) eler.
* **NetworkX Graf Analizi ve Otomatik SQL Üretimi:** Merkez (hub) ve izole tabloları bulur, iki tablo arasındaki en kısa çok-tablolu `JOIN` sorgusunu ve `ALTER TABLE ... ADD CONSTRAINT ... FOREIGN KEY` önerilerini yetim (orphan) kayıt uyarılarıyla birlikte üretir.
* **Çoklu Görselleştirme ve Raporlama:** `SVG`, `PNG`, **tıklanabilir İnteraktif HTML ERD**, `PyVis` etkileşimli ağ grafiği, `Graphviz (.dot)`, `Mermaid (.mmd)`, `CSV`, `SQL` ve çok sayfalı `Excel (.xlsx)`.

---

## Otomatik Üretilen İlişki Diyagramı (ERD)

Uygulama tarafından `data/test_veritabani.db` üzerinden otomatik üretilen diyagramda **düz mavi çizgiler** şemada tanımlı Foreign Key ilişkilerini, **kesikli yeşil çizgiler** ise veri analiziyle keşfedilen olası ilişkileri gösterir:

![Veritabanı İlişki Diyagramı (ERD)](cikti/erd.png)

* **Vektörel SVG:** [`cikti/erd.svg`](cikti/erd.svg)
* **Tıklanabilir İnteraktif ERD (Tablo/Skor İnceleme):** [`cikti/erd_interaktif.html`](cikti/erd_interaktif.html)
* **PyVis Etkileşimli Ağ Grafiği:** [`cikti/iliski_agi_pyvis.html`](cikti/iliski_agi_pyvis.html)
* **Mermaid & Graphviz Kaynakları:** [`cikti/erd.mmd`](cikti/erd.mmd) · [`cikti/erd.dot`](cikti/erd.dot)

---

## Örnek Analiz Sonuçları (`test_veritabani.db`)

**13 tablo / 52 kolon** üzerinde yapılan analizde `ArchiveNotes` boş tablo uyarısı verilmiş, `666` olası kolon çiftinden `96` tanesi karşılaştırılmış ve **12 gerçek ilişki** (4 tanımlı + 8 keşfedilen) tespit edilmiştir:

| Kaynak Tablo | Kaynak Kolon | Hedef Tablo | Hedef Kolon | Tür | Güven | Eşleşme | Yetim | Sınıflandırma |
|---|---|---|---|---|---|---|---|---|
| `Categories` | `CategoryID` | `Products` | `CategoryID` | `1:N` | `%100.0` | `%100.0` | `0` | Kesin (tanımlı FK) |
| `Employees` | `EmployeeID` | `Orders` | `EmployeeID` | `1:N` | `%100.0` | `%100.0` | `0` | Kesin (tanımlı FK) |
| `Orders` | `OrderID` | `OrderDetails` | `OrderID` | `1:N` | `%100.0` | `%100.0` | `0` | Kesin (tanımlı FK) |
| `OrderDetails` | `OrderID, ProductID` | `Shipments` | `OrderID, ProductID` | `1:N` | `%100.0` | `%100.0` | `0` | Kesin (tanımlı FK) |
| `Employees` | `EmployeeID` | `EmployeeDetails` | `EmployeeID` | `1:1` | `%92.0` | `%100.0` | `0` | Olası – güçlü |
| `Orders` | `OrderID` | `Invoices` | `OrderID` | `1:1` | `%92.0` | `%100.0` | `0` | Olası – güçlü |
| `Products` | `ProductID` | `OrderDetails` | `ProductID` | `1:N` | `%92.0` | `%100.0` | `0` | Olası – güçlü |
| `OrderDetails` | `OrderID, ProductID` | `Returns` | `OrderID, ProductID` | `1:1` | `%92.0` | `%100.0` | `0` | Olası – güçlü |
| `Cities` | `Code` | `Customers` | `CityCode` | `1:N` | `%90.0` | `%100.0` | `0` | Olası – güçlü |
| `Customers` | `CustomerID` | `Orders` | `ClientNumber` | `1:N` | `%90.0` | `%100.0` | `0` | Olası – güçlü |
| `Customers` | `CustomerID` | `Invoices` | `BuyerID` | `1:N` | `%88.7` | `%97.7` | `1` | Olası – güçlü |
| `Employees` | `EmployeeID` | `Employees` | `ManagerID` | `1:N` | `%80.0` | `%100.0` | `0` | Olası – güçlü |

### NetworkX Graf Özeti ve Otomatik Üretilen SQL Örneği
* **Merkez (Hub) Tablolar:** `Orders`, `OrderDetails`, `Customers`
* **İzole Tablolar:** `ArchiveNotes`, `AuditLog`
* **Otomatik `JOIN` Yolu (`Cities → Shipments`, 4 adım)** — [`cikti/onerilen_fk_ve_join.sql`](cikti/onerilen_fk_ve_join.sql):

```sql
SELECT *
FROM "Cities"
INNER JOIN "Customers" ON "Cities"."Code" = "Customers"."CityCode"
INNER JOIN "Orders" ON "Customers"."CustomerID" = "Orders"."ClientNumber"
INNER JOIN "OrderDetails" ON "Orders"."OrderID" = "OrderDetails"."OrderID"
INNER JOIN "Shipments" ON "OrderDetails"."OrderID" = "Shipments"."OrderID"
                      AND "OrderDetails"."ProductID" = "Shipments"."ProductID"
LIMIT 50;
```

---

## İkinci Alan Örneği (`universite_ornek.db`)

Tek bir şemaya bağımlı olmadığını göstermek için 8 tablolu **Üniversite Bilgi Sistemi** (`data/universite_ornek.db`) üzerinde de test edilmiştir (%77,6 ön eleme, 9/9 gerçek ilişki, 0 yanlış pozitif):

![Üniversite Örnek ERD](cikti_universite/erd.png)

---

## Güven Skoru Ölçütleri (0–100)

| Ölçüt | Ağırlık |
|---|---|
| Ortak değerlerin kapsama oranı | **35** |
| Kolon isimlerinin benzerliği (eş anlamlılar dâhil) | **20** |
| PK / FK / UNIQUE tanımları | **20** |
| Kolonların benzersizlik durumu | **15** |
| Veri tiplerinin uyumluluğu | **10** |

*Yanlış pozitifleri önlemek için az ortak değer, düşük kapsama, bağımsız otomatik artan PK çakışması, ölçüm kolonları, isim uyumsuzluğu, düşük kardinalite ve küçük ardışık diziler için ceza puanları uygulanır.*

---

## Klasör Yapısı

```text
UEC222/
├── main.py                      # Çoklu DB CLI giriş noktası
├── create_test_db.py            # 13 tablolu tekrar üretilebilir test veritabanı oluşturucu
├── generate_report_docx.py      # Proje raporunu Word (.docx) olarak üreten betik
├── requirements.txt             # Gerekli Python paketleri
├── README.md
├── LICENSE
├── PROJE_RAPORU.md              # Teknik rapor, yapay zekâ kullanım ve yorum raporu
├── PROJE_RAPORU.docx            # Word formatında proje raporu (ERD görseli ekli)
├── iliski_kesfi/                # Modüler analiz paketi
│   ├── __init__.py
│   ├── m1_connection.py         # MODÜL 1: Salt-okunur SQLite / PostgreSQL / MySQL bağlantısı
│   ├── m2_metadata.py           # MODÜL 2: PRAGMA + SQLAlchemy inspect() ve Pandas profilleri
│   ├── m3_comparison.py         # MODÜL 3: Örneklem ön elemesi, isin(), Jaccard, yetim kayıt ve merge()
│   ├── m4_discovery.py          # MODÜL 4: İlişki keşfi, 2 aşamalı bileşik anahtar ve alternatif eleme
│   ├── m5_scoring.py            # MODÜL 5: 1:1/1:N sınıflandırma, güven skoru ve yanlış pozitif filtreleri
│   ├── m6_erd.py                # MODÜL 6A: SVG, PNG, İnteraktif HTML, PyVis, Graphviz, Mermaid ERD
│   ├── m6_graph_sql.py          # MODÜL 6B: NetworkX graf analizi ve DDL / JOIN SQL üretimi
│   └── m7_reporting.py          # MODÜL 7: Konsol tablosu, CSV, SQL ve 7 sayfaya kadar Excel raporu
├── data/
│   ├── test_veritabani.db       # 13 tablolu E-Ticaret test veritabanı
│   └── universite_ornek.db      # 8 tablolu Üniversite Bilgi Sistemi test veritabanı
├── cikti/                       # E-Ticaret diyagram, SQL ve rapor çıktıları
│   ├── erd.png
│   ├── erd.svg
│   ├── erd_interaktif.html
│   ├── iliski_agi_pyvis.html
│   ├── erd.dot
│   ├── erd.mmd
│   ├── iliski_raporu.csv
│   ├── kolon_profilleri.csv
│   ├── onerilen_fk_ve_join.sql
│   └── analiz_raporu.xlsx
├── cikti_universite/            # Üniversite veritabanı çıktıları
└── tests/
    └── test_iliski_kesfi.py     # Pytest birim ve entegrasyon testleri (12/12)
```

---

## Kurulum ve Çalıştırma

```bash
pip install -r requirements.txt
python create_test_db.py
python main.py
```

Farklı veritabanları ve özel `JOIN` yolu için:

```bash
python main.py --db data/test_veritabani.db --join-from Cities --join-to Shipments
python main.py --db postgresql://kullanici:sifre@localhost:5432/veritabani --schema public
python main.py --db mysql://kullanici:sifre@localhost:3306/veritabani
```

Otomatik testleri çalıştırmak için:

```bash
python -m pytest -v
```

---

## Dokümantasyon
* Detaylı algoritma açıklamaları, yapay zekâ kullanım beyanı ve değerlendirme yorumları için: [`PROJE_RAPORU.md`](PROJE_RAPORU.md) · [`PROJE_RAPORU.docx`](PROJE_RAPORU.docx)
