"""
UEC222 - Python ile Algoritma ve Programlamaya Giris - Donem Proje Odevi
Ogrenci : Taha Sezer (240609065)

Test veritabani olusturucu
--------------------------
Iliski kesfi algoritmasini gosterebilmek icin 13 tablolu ornek bir SQLite
veritabani uretir. Veritabaninda bilerek:

  * TANIMLI iliskiler (FOREIGN KEY kisiti olan),
  * TANIMSIZ ama veride var olan iliskiler (kesfedilmesi gereken),
  * Farkli isimli ama ayni degerleri tasiyan kolonlar (ClientNumber, BuyerID, Code),
  * Bilesik (composite) anahtarlar (tanimli ve tanimsiz),
  * Kendine referans (Employees.ManagerID),
  * Yanlis pozitif tuzaklari (1..N ardisik ID cakismalari, Quantity, UserLevel),
  * NULL degerler, yetim (orphan) kayit ve BOS tablo
bulunur.

Kullanim:
    python create_test_db.py                 -> data/test_veritabani.db
    python create_test_db.py baska_yol.db
"""

from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

SEED = 240609065  # ogrenci numarasi -> her calistirmada ayni veri

SCHEMA = """
CREATE TABLE Cities (
    Code        TEXT PRIMARY KEY,
    CityName    TEXT NOT NULL,
    Region      TEXT
);

CREATE TABLE Customers (
    CustomerID  INTEGER PRIMARY KEY,
    Name        TEXT NOT NULL,
    Email       TEXT,
    CityCode    TEXT                -- TANIMSIZ iliski -> Cities.Code
);

CREATE TABLE Employees (
    EmployeeID  INTEGER PRIMARY KEY,
    FirstName   TEXT NOT NULL,
    LastName    TEXT NOT NULL,
    Title       TEXT,
    ManagerID   INTEGER             -- TANIMSIZ kendine referans -> Employees.EmployeeID
);

CREATE TABLE EmployeeDetails (
    EmployeeID  INTEGER PRIMARY KEY, -- TANIMSIZ 1:1 -> Employees.EmployeeID
    Address     TEXT,
    Phone       TEXT,
    BirthYear   INTEGER
);

CREATE TABLE Categories (
    CategoryID   INTEGER PRIMARY KEY,
    CategoryName TEXT NOT NULL
);

CREATE TABLE Products (
    ProductID   INTEGER PRIMARY KEY,
    ProductName TEXT NOT NULL,
    CategoryID  INTEGER REFERENCES Categories(CategoryID),   -- TANIMLI FK
    UnitPrice   REAL,
    Stock       INTEGER
);

CREATE TABLE Orders (
    OrderID      INTEGER PRIMARY KEY,
    ClientNumber INTEGER,            -- TANIMSIZ -> Customers.CustomerID (farkli isim!)
    EmployeeID   INTEGER REFERENCES Employees(EmployeeID),  -- TANIMLI FK
    OrderDate    TEXT
);

CREATE TABLE OrderDetails (
    OrderID    INTEGER NOT NULL REFERENCES Orders(OrderID), -- TANIMLI FK
    ProductID  INTEGER NOT NULL,     -- TANIMSIZ -> Products.ProductID
    Quantity   INTEGER,              -- tuzak: 1..10 degerleri ID'lerle cakisir
    UnitPrice  REAL,
    PRIMARY KEY (OrderID, ProductID) -- bilesik PK
);

CREATE TABLE Invoices (
    InvoiceID   INTEGER PRIMARY KEY,
    OrderID     INTEGER,             -- TANIMSIZ 1:1 -> Orders.OrderID
    BuyerID     INTEGER,             -- TANIMSIZ -> Customers.CustomerID (NULL + yetim kayit)
    Amount      REAL,
    InvoiceDate TEXT
);

CREATE TABLE Shipments (
    ShipmentID  INTEGER PRIMARY KEY,
    OrderID     INTEGER,
    ProductID   INTEGER,
    Carrier     TEXT,
    ShipDate    TEXT,
    FOREIGN KEY (OrderID, ProductID) REFERENCES OrderDetails(OrderID, ProductID) -- TANIMLI bilesik FK
);

CREATE TABLE Returns (
    ReturnID    INTEGER PRIMARY KEY,
    OrderID     INTEGER,             -- TANIMSIZ bilesik iliski -> OrderDetails(OrderID, ProductID)
    ProductID   INTEGER,
    Reason      TEXT,
    ReturnDate  TEXT
);

CREATE TABLE AuditLog (
    LogID       INTEGER PRIMARY KEY, -- tuzak: 1..40 ardisik, EmployeeID/CategoryID ile cakisir
    UserLevel   INTEGER,             -- tuzak: 1..5 dusuk kardinalite
    Action      TEXT,
    CreatedAt   TEXT
);

CREATE TABLE ArchiveNotes (          -- BOS tablo (hata yonetimi testi)
    NoteID      INTEGER PRIMARY KEY,
    Content     TEXT
);
"""

FIRST_NAMES = ["Ali", "Ayse", "Mehmet", "Fatma", "Mustafa", "Zeynep", "Emre", "Elif",
               "Burak", "Merve", "Can", "Selin", "Hakan", "Esra", "Kerem", "Tuba",
               "Onur", "Nisanur", "Deniz", "Gizem"]
LAST_NAMES = ["Yilmaz", "Kaya", "Demir", "Sahin", "Celik", "Yildiz", "Aydin", "Ozturk",
              "Arslan", "Dogan", "Kilic", "Aslan", "Cetin", "Kara", "Koc"]
CITIES = [("IST", "Istanbul", "Marmara"), ("ANK", "Ankara", "Ic Anadolu"),
          ("IZM", "Izmir", "Ege"), ("BRS", "Bursa", "Marmara"),
          ("ANT", "Antalya", "Akdeniz"), ("KON", "Konya", "Ic Anadolu"),
          ("ADN", "Adana", "Akdeniz"), ("TRB", "Trabzon", "Karadeniz")]
CATEGORIES = ["Elektronik", "Kitap", "Giyim", "Ev & Yasam", "Spor", "Kirtasiye"]
PRODUCTS = ["Kulaklik", "Klavye", "Mouse", "Monitor", "Roman", "Ders Kitabi", "Sozluk",
            "Tisort", "Mont", "Ayakkabi", "Kupa", "Lamba", "Yastik", "Top", "Raket",
            "Mat", "Defter", "Kalem Seti", "Canta", "Ajanda"]
TITLES = ["Genel Mudur", "Satis Muduru", "Lojistik Muduru", "Satis Temsilcisi",
          "Depo Sorumlusu", "Muhasebe Uzmani"]
CARRIERS = ["Yurtici", "Aras", "MNG", "PTT"]
REASONS = ["Hasarli urun", "Yanlis urun", "Vazgecildi", "Beden uymadi"]


def _d(start: date, offset: int) -> str:
    return (start + timedelta(days=offset)).isoformat()


def build_database(path: str | Path) -> Path:
    """Test veritabanini (yeniden) olusturur ve yolunu dondurur."""
    rnd = random.Random(SEED)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        cur = conn.cursor()

        # --- Cities -------------------------------------------------------
        cur.executemany("INSERT INTO Cities VALUES (?,?,?)", CITIES)

        # --- Customers (1001..1030) ----------------------------------------
        customers = []
        for i in range(30):
            cid = 1001 + i
            name = f"{FIRST_NAMES[i % 20]} {LAST_NAMES[(i * 7) % 15]}"
            email = None if i % 9 == 4 else f"musteri{cid}@ornek.com"   # bazi NULL
            city = None if i % 11 == 7 else CITIES[rnd.randrange(len(CITIES))][0]
            customers.append((cid, name, email, city))
        cur.executemany("INSERT INTO Customers VALUES (?,?,?,?)", customers)

        # --- Employees (1..10) + ManagerID -----------------------------------
        managers = {1: None, 2: 1, 3: 1}
        employees = []
        for eid in range(1, 11):
            mgr = managers.get(eid, 2 if eid % 2 == 0 else 3)
            title = TITLES[0] if eid == 1 else (TITLES[1] if eid == 2 else
                    TITLES[2] if eid == 3 else TITLES[3 + eid % 3])
            employees.append((eid, FIRST_NAMES[(eid * 3) % 20],
                              LAST_NAMES[(eid * 5) % 15], title, mgr))
        cur.executemany("INSERT INTO Employees VALUES (?,?,?,?,?)", employees)

        # --- EmployeeDetails (sadece 1..8 -> 1:1, her calisanin detayi yok) ---
        details = [(eid, f"{CITIES[eid % 8][1]} Mah. No:{eid * 3}",
                    f"0555 000 {eid:04d}", 1975 + eid * 2) for eid in range(1, 9)]
        cur.executemany("INSERT INTO EmployeeDetails VALUES (?,?,?,?)", details)

        # --- Categories (1..6) ------------------------------------------------
        cur.executemany("INSERT INTO Categories VALUES (?,?)",
                        [(i + 1, c) for i, c in enumerate(CATEGORIES)])

        # --- Products (501..520) ----------------------------------------------
        products = []
        for i, pname in enumerate(PRODUCTS):
            products.append((501 + i, pname, (i // 4) % 6 + 1 if i < 16 else 6 - (i % 2),
                             round(rnd.uniform(15, 2500), 2), rnd.randint(0, 200)))
        cur.executemany("INSERT INTO Products VALUES (?,?,?,?,?)", products)
        price = {p[0]: p[3] for p in products}

        # --- Orders (10001..10060): 25 farkli musteri siparis veriyor ------------
        active_customers = [c[0] for c in customers[:25]]
        start = date(2026, 1, 1)
        orders = []
        for i in range(60):
            oid = 10001 + i
            client = active_customers[i % 25] if i < 50 else rnd.choice(active_customers[:10])
            emp = None if i % 17 == 5 else rnd.choice([4, 5, 6, 7, 8, 9, 10])  # bazi NULL
            orders.append((oid, client, emp, _d(start, i * 3)))
        cur.executemany("INSERT INTO Orders VALUES (?,?,?,?)", orders)

        # --- OrderDetails (bilesik PK) ----------------------------------------
        order_details = []
        product_ids = [p[0] for p in products]
        for oid, *_ in orders:
            for pid in rnd.sample(product_ids, rnd.randint(1, 4)):
                order_details.append((oid, pid, rnd.randint(1, 10), price[pid]))
        cur.executemany("INSERT INTO OrderDetails VALUES (?,?,?,?)", order_details)

        # --- Invoices: 45 siparis faturalanmis (1:1), BuyerID'de NULL + yetim ---
        invoices = []
        for i, (oid, client, _emp, odate) in enumerate(orders[:45]):
            buyer = client
            if i in (7, 31):
                buyer = None            # NULL degerler
            if i == 40:
                buyer = 1999            # yetim kayit (Customers'ta yok)
            total = round(sum(q * up for (o, _p, q, up) in order_details if o == oid), 2)
            invoices.append((90001 + i, oid, buyer, total, odate))
        cur.executemany("INSERT INTO Invoices VALUES (?,?,?,?,?)", invoices)

        # --- Shipments (tanimli bilesik FK) ------------------------------------
        shipped = [od for od in order_details if rnd.random() < 0.7]
        shipped += shipped[:6]          # bazi satirlar iki parca halinde gonderilmis -> 1:N
        shipments = [(80001 + i, o, p, rnd.choice(CARRIERS), None)
                     for i, (o, p, _q, _u) in enumerate(shipped)]
        odate = {o[0]: date.fromisoformat(o[3]) for o in orders}
        shipments = [(sid, o, p, c, (odate[o] + timedelta(days=2)).isoformat())
                     for (sid, o, p, c, _x) in shipments]
        cur.executemany("INSERT INTO Shipments VALUES (?,?,?,?,?)", shipments)

        # --- Returns (tanimsiz bilesik iliski) ----------------------------------
        returned = rnd.sample(order_details, 12)
        returns = [(70001 + i, o, p, rnd.choice(REASONS),
                    (odate[o] + timedelta(days=10)).isoformat())
                   for i, (o, p, _q, _u) in enumerate(returned)]
        cur.executemany("INSERT INTO Returns VALUES (?,?,?,?,?)", returns)

        # --- AuditLog (yanlis pozitif tuzaklari) ---------------------------------
        actions = ["LOGIN", "LOGOUT", "UPDATE", "DELETE", "EXPORT"]
        audit = [(i, rnd.randint(1, 5), rnd.choice(actions),
                  f"2026-02-{(i % 28) + 1:02d} 10:{i % 60:02d}:00") for i in range(1, 41)]
        cur.executemany("INSERT INTO AuditLog VALUES (?,?,?,?)", audit)

        # ArchiveNotes bos birakilir.
        conn.commit()
    finally:
        conn.close()
    return path


UNIVERSITY_SCHEMA = """
CREATE TABLE Faculties (
    FacultyCode TEXT PRIMARY KEY,
    FacultyName TEXT NOT NULL
);

CREATE TABLE Departments (
    DeptCode    TEXT PRIMARY KEY,
    DeptName    TEXT NOT NULL,
    FacultyRef  TEXT REFERENCES Faculties(FacultyCode)  -- TANIMLI FK
);

CREATE TABLE Instructors (
    InstructorID INTEGER PRIMARY KEY,
    FullName     TEXT NOT NULL,
    DeptCode     TEXT                                   -- TANIMSIZ -> Departments.DeptCode
);

CREATE TABLE Students (
    StudentID   INTEGER PRIMARY KEY,
    FullName    TEXT NOT NULL,
    DeptCode    TEXT REFERENCES Departments(DeptCode),  -- TANIMLI FK
    AdvisorID   INTEGER,                                -- TANIMSIZ -> Instructors.InstructorID
    EnrollmentYear INTEGER                              -- tuzak: yil (olcum)
);

CREATE TABLE StudentProfiles (
    StudentID   INTEGER PRIMARY KEY,                    -- TANIMSIZ 1:1 -> Students.StudentID
    Email       TEXT,
    City        TEXT,
    GPA         REAL
);

CREATE TABLE Courses (
    CourseCode  TEXT PRIMARY KEY,
    CourseTitle TEXT NOT NULL,
    DeptCode    TEXT,                                   -- TANIMSIZ -> Departments.DeptCode
    Credits     INTEGER                                 -- tuzak: 2..5 kucuk ardisik degerler
);

CREATE TABLE Enrollments (
    StudentID   INTEGER NOT NULL,                       -- TANIMSIZ -> Students.StudentID
    CourseCode  TEXT NOT NULL,                          -- TANIMSIZ -> Courses.CourseCode
    SemesterNo  INTEGER,                                -- tuzak: 1..8
    GradePoint  REAL,
    PRIMARY KEY (StudentID, CourseCode)
);

CREATE TABLE LibraryLoans (
    LoanID      INTEGER PRIMARY KEY,
    BorrowerID  INTEGER,                                -- TANIMSIZ -> Students.StudentID (es anlamli degilse? Pupil/Student!)
    BookTitle   TEXT,
    LoanDate    TEXT
);
"""


def build_university_database(path: str | Path) -> Path:
    """Ikinci bir gercekci alan senaryosu: Universite Bilgi Sistemi (8 tablo)."""
    rnd = random.Random(SEED + 1)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    conn = sqlite3.connect(path)
    try:
        conn.executescript(UNIVERSITY_SCHEMA)
        cur = conn.cursor()

        faculties = [("MUH", "Muhendislik Fakultesi"), ("FEN", "Fen Fakultesi"),
                     ("IKT", "Iktisadi ve Idari Bilimler"), ("TIP", "Tip Fakultesi")]
        cur.executemany("INSERT INTO Faculties VALUES (?,?)", faculties)

        depts = [("BM", "Bilgisayar Muhendisligi", "MUH"), ("YM", "Yazilim Muhendisligi", "MUH"),
                 ("EE", "Elektrik-Elektronik Muh.", "MUH"), ("EM", "Endustri Muhendisligi", "MUH"),
                 ("KM", "Kimya", "FEN"), ("MAT", "Matematik", "FEN"),
                 ("ISL", "Isletme", "IKT"), ("IKT", "Iktisat", "IKT")]
        cur.executemany("INSERT INTO Departments VALUES (?,?,?)", depts)

        instructors = [(201 + i, f"Dr. {FIRST_NAMES[i % 20]} {LAST_NAMES[(i * 3) % 15]}",
                        depts[i % len(depts)][0]) for i in range(16)]
        cur.executemany("INSERT INTO Instructors VALUES (?,?,?)", instructors)

        students = []
        profiles = []
        for i in range(45):
            sid = 240609001 + i
            dept = depts[i % len(depts)][0]
            adv = instructors[i % len(instructors)][0]
            name = f"{FIRST_NAMES[i % 20]} {LAST_NAMES[(i * 5) % 15]}"
            students.append((sid, name, dept, adv, 2023 + (i % 4)))
            if i < 40:
                profiles.append((sid, f"ogr{sid}@uni.edu.tr", CITIES[i % len(CITIES)][1],
                                 round(rnd.uniform(2.0, 4.0), 2)))
        cur.executemany("INSERT INTO Students VALUES (?,?,?,?,?)", students)
        cur.executemany("INSERT INTO StudentProfiles VALUES (?,?,?,?)", profiles)

        courses = [
            ("UEC222", "Python ile Algoritma ve Programlamaya Giris", "BM", 4),
            ("BM101", "Programlamaya Giris", "BM", 4),
            ("BM204", "Veritabani Yonetim Sistemleri", "BM", 4),
            ("YM102", "Nesne Yonelimli Programlama", "YM", 4),
            ("YM205", "Yazilim Mimarisi", "YM", 3),
            ("EE101", "Devre Analizi", "EE", 4),
            ("EM201", "Yoneylem Arastirmasi", "EM", 3),
            ("MAT101", "Lineer Cebir", "MAT", 4),
            ("KM101", "Genel Kimya", "KM", 3),
            ("ISL101", "Yonetim ve Organizasyon", "ISL", 3),
        ]
        cur.executemany("INSERT INTO Courses VALUES (?,?,?,?)", courses)

        enrollments = []
        for sid, *_ in students:
            for ccode, *_ in rnd.sample(courses, rnd.randint(3, 5)):
                enrollments.append((sid, ccode, rnd.randint(1, 6), round(rnd.uniform(1.5, 4.0), 2)))
        cur.executemany("INSERT INTO Enrollments VALUES (?,?,?,?)", enrollments)

        loans = []
        for i in range(30):
            sid = students[i % 25][0]
            loans.append((5001 + i, sid, f"Ders Kitabi #{i + 1}", _d(date(2026, 10, 1), i * 2)))
        cur.executemany("INSERT INTO LibraryLoans VALUES (?,?,?,?)", loans)

        conn.commit()
    finally:
        conn.close()
    return path


if __name__ == "__main__":
    if len(sys.argv) > 1:
        out = build_database(sys.argv[1])
        print(f"Test veritabani olusturuldu: {out}")
    else:
        base = Path(__file__).parent / "data"
        print(f"Test veritabani olusturuldu: {build_database(base / 'test_veritabani.db')}")
        print(f"Ikinci test veritabani olusturuldu: {build_university_database(base / 'universite_ornek.db')}")
