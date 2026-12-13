"""
MODUL 5 - Iliski turunu ve guven skorunu hesaplama
==================================================
* Iliski turu (odevdeki C maddesi kural tablosu):

    | Kosul                                              | Olasi iliski           |
    |----------------------------------------------------|------------------------|
    | Her iki kolonda degerler benzersiz + eslesme var   | 1:1                    |
    | Bir kolonda benzersiz, digerinde tekrarli          | 1:N                    |
    | Her iki kolonda tekrarli degerler                  | N:M adayi              |
    | Ortak deger yok                                    | Iliski tespit edilmedi |

* Guven skoru (0-100, odevdeki D maddesi). Bes olcut agirliklandirilir:

    | Olcut                               | Agirlik |
    |-------------------------------------|---------|
    | Ortak degerlerin kapsama orani      | 35      |
    | Kolon isimlerinin benzerligi        | 20      |
    | Veri tiplerinin uyumlulugu          | 10      |
    | Kolonlarin benzersizlik durumu      | 15      |
    | PK / FK / UNIQUE tanimlarinin varligi| 20      |

  Ardindan "yanlis pozitif" cezalari uygulanir (bonus gorev):
  az kanit, dusuk kapsama, iki bagimsiz otomatik artan PK'nin tesadufi
  cakismasi, olcum kolonlari (Quantity, Stock...), dusuk kardinalite,
  kucuk ardisik sayi dizileri.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .m2_metadata import ColumnInfo

# --------------------------------------------------------------------------- #
# Agirliklar ve esikler
# --------------------------------------------------------------------------- #
W_COVERAGE, W_NAME, W_TYPE, W_UNIQUE, W_KEY = 35, 20, 10, 15, 20

STRONG_THRESHOLD = 75     # >= : "Olasi - guclu"
ACCEPT_THRESHOLD = 50     # >= : "Olasi - zayif", altinda reddedilir

REL_ONE_TO_ONE = "1:1"
REL_ONE_TO_MANY = "1:N"
REL_MANY_TO_MANY = "N:M adayı"
REL_NONE = "İlişki tespit edilmedi"

# --------------------------------------------------------------------------- #
# Isim analizi
# --------------------------------------------------------------------------- #
KEY_TOKENS = {"id", "no", "nr", "num", "number", "code", "key", "ref", "kod",
              "numara", "numarasi", "pk", "fk"}

MEASURE_TOKENS = {"quantity", "qty", "amount", "price", "total", "stock", "count",
                  "year", "age", "level", "score", "rating", "adet", "miktar",
                  "fiyat", "tutar", "salary", "maas", "weight", "balance",
                  "discount", "percent", "yas", "yil", "puan"}

SYNONYMS = {
    "customer": {"client", "buyer", "musteri", "alici", "consumer", "purchaser"},
    "employee": {"staff", "personnel", "personel", "worker", "calisan", "manager",
                 "supervisor", "boss", "yonetici", "seller", "salesperson"},
    "product": {"item", "urun", "article", "sku", "good"},
    "order": {"siparis", "purchase"},
    "category": {"kategori", "group"},
    "supplier": {"vendor", "tedarikci", "provider"},
    "city": {"sehir", "town"},
    "invoice": {"fatura", "bill"},
    "student": {"ogrenci", "pupil"},
}
_CANON = {syn: canon for canon, syns in SYNONYMS.items() for syn in syns}


def singularize(word: str) -> str:
    """Basit Ingilizce tekillestirme: orders->order, cities->city, boxes->box."""
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ses", "xes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def split_tokens(name: str) -> list[str]:
    """'ClientNumber' -> ['client', 'number'];  'customer_id' -> ['customer', 'id']"""
    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+",
                       re.sub(r"[\s_\-\.]+", " ", str(name)))
    return [singularize(p) for p in parts if p]


def canonical_tokens(name: str) -> list[str]:
    return [_CANON.get(t, t) for t in split_tokens(name)]


def is_key_like_name(name: str) -> bool:
    toks = split_tokens(name)
    return bool(toks) and (toks[-1] in KEY_TOKENS or str(name).lower().endswith("id"))


def is_measure_name(name: str) -> bool:
    return any(t in MEASURE_TOKENS for t in split_tokens(name))


def _core(tokens: list[str]) -> list[str]:
    return [t for t in tokens if t not in KEY_TOKENS]


def refers_to_table(column: str, table: str) -> bool:
    """Kolon adi hedef tablonun adini (veya es anlamlisini) iceriyor mu?

    Orders.ClientNumber -> Customers : True  (client ~ customer)
    AuditLog.LogID      -> Employees : False
    """
    return bool(set(_core(canonical_tokens(column))) & set(canonical_tokens(table)))


def name_similarity(col_a: str, table_a: str, col_b: str, table_b: str) -> float:
    """Iki kolon isminin benzerligi (0..1).

    * Ayni isim                                   -> 1.00
    * Es anlamli / anahtar eki farkli             -> 0.90  (ClientNumber ~ CustomerID)
    * Genel 'id'/'code' kolonu + tablo adi uyumu  -> 0.90  (Customers.CityCode ~ Cities.Code)
    * Diger durumlar: SequenceMatcher / Jaccard   -> en fazla 0.80
    """
    na = re.sub(r"[\s_\-]", "", col_a.lower())
    nb = re.sub(r"[\s_\-]", "", col_b.lower())
    if na == nb:
        return 1.0

    core_a = _core(canonical_tokens(col_a))
    core_b = _core(canonical_tokens(col_b))
    # 'id', 'code' gibi genel kolonlar tablonun adini temsil eder
    if not core_a:
        core_a = canonical_tokens(table_a)
    if not core_b:
        core_b = canonical_tokens(table_b)

    if core_a and core_a == core_b:
        return 0.9
    if not core_a or not core_b:
        return 0.0

    sa, sb = set(core_a), set(core_b)
    jaccard = len(sa & sb) / len(sa | sb)
    seq = SequenceMatcher(None, "".join(core_a), "".join(core_b)).ratio()
    return round(0.8 * max(jaccard, seq), 3)


# --------------------------------------------------------------------------- #
# Iliski turu
# --------------------------------------------------------------------------- #
def classify_relationship(a_unique: bool, b_unique: bool, common_count: int) -> str:
    """Odevdeki kural tablosunu birebir uygular."""
    if common_count == 0:
        return REL_NONE
    if a_unique and b_unique:
        return REL_ONE_TO_ONE
    if a_unique or b_unique:
        return REL_ONE_TO_MANY
    return REL_MANY_TO_MANY


def choose_parent(a: ColumnInfo, b: ColumnInfo, cov_a_in_b: float,
                  cov_b_in_a: float, relationship: str) -> str:
    """Iliskinin '1' (kaynak / parent) tarafini secer: 'a' veya 'b'.

    * 1:N  -> benzersiz olan taraf
    * 1:1  -> degerleri digerini kapsayan taraf; esitse PK olan, sonra daha cok
              degeri olan taraf
    * N:M  -> daha cok benzersiz degeri olan taraf (sadece raporlama icin)
    """
    if relationship == REL_ONE_TO_MANY:
        return "a" if a.is_unique else "b"
    if relationship == REL_ONE_TO_ONE:
        if abs(cov_b_in_a - cov_a_in_b) > 1e-9:
            return "a" if cov_b_in_a > cov_a_in_b else "b"
        if a.is_pk != b.is_pk:
            return "a" if a.is_pk else "b"
    return "a" if a.distinct_count >= b.distinct_count else "b"


# --------------------------------------------------------------------------- #
# Guven skoru
# --------------------------------------------------------------------------- #
@dataclass
class ScoreResult:
    score: float
    breakdown: dict = field(default_factory=dict)
    penalties: list[tuple[str, float]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def compute_confidence(parent: ColumnInfo, child: ColumnInfo, relationship: str,
                       coverage: float, name_sim: float, type_score: float,
                       common_count: int, declared_fk: bool,
                       parent_single_pk: bool, child_single_pk: bool) -> ScoreResult:
    """Bir iliski adayina 0-100 arasi guven skoru atar.

    parent / child : '1' ve 'N' taraflari
    coverage       : child'in benzersiz degerlerinin parent'ta bulunma orani (0..1)
    """
    reasons: list[str] = []
    b = {}

    # 1) Kapsama orani
    b["Kapsama"] = W_COVERAGE * coverage
    reasons.append(f"{child.ref} degerlerinin %{coverage * 100:.0f}'i {parent.ref} icinde var")

    # 2) Isim benzerligi
    b["İsim benzerliği"] = W_NAME * name_sim
    if name_sim >= 0.9:
        reasons.append("kolon isimleri ayni/es anlamli")
    elif name_sim < 0.5:
        reasons.append("kolon isimleri benzer degil")

    # 3) Veri tipi uyumu
    b["Veri tipi"] = W_TYPE * type_score

    # 4) Benzersizlik
    if relationship in (REL_ONE_TO_ONE, REL_ONE_TO_MANY):
        uniq = W_UNIQUE
        if parent.null_count > 0:
            uniq -= 5
            reasons.append("kaynak (1) kolonda NULL var")
        b["Benzersizlik"] = uniq
    else:
        b["Benzersizlik"] = 0.0
        reasons.append("iki kolonda da tekrarli degerler var (N:M adayi)")

    # 5) PK / FK / UNIQUE tanimlari
    if declared_fk:
        b["PK/FK tanımı"] = W_KEY
        reasons.append("veritabaninda FOREIGN KEY olarak tanimli")
    elif parent_single_pk:
        b["PK/FK tanımı"] = 12
        reasons.append(f"{parent.ref} tanimli PRIMARY KEY")
    elif parent.has_unique_index:
        b["PK/FK tanımı"] = 10
        reasons.append(f"{parent.ref} UNIQUE kisitina sahip")
    elif parent.is_unique:
        b["PK/FK tanımı"] = 4
    else:
        b["PK/FK tanımı"] = 0.0

    # --- Yanlis pozitif cezalari -------------------------------------------
    penalties: list[tuple[str, float]] = []
    if common_count < 3:
        penalties.append(("Çok az ortak değer (<3)", 20))
    elif common_count < 5:
        penalties.append(("Az ortak değer (<5)", 10))
    if coverage < 0.8:
        penalties.append(("Düşük kapsama (<%80): çok sayıda yetim değer", 15))
    if parent_single_pk and child_single_pk and name_sim < 0.6 and not declared_fk:
        penalties.append(("İki bağımsız otomatik artan PK'nin tesadüfi çakışması", 25))
    if is_measure_name(child.name) or is_measure_name(parent.name):
        penalties.append(("Ölçüm kolonu (miktar/fiyat/stok/yıl/seviye...)", 25))
    if name_sim < 0.4 and not declared_fk and not refers_to_table(child.name, parent.table):
        penalties.append(("İsim uyumsuzluğu: kolon adı hedef tabloyu çağrıştırmıyor", 20))
    if child.distinct_count <= 5 and not is_key_like_name(child.name):
        penalties.append(("Düşük kardinalite (≤5 farklı değer), anahtar ismi değil", 10))
    if (parent.dense_small_sequence and child.dense_small_sequence
            and name_sim < 0.6 and not declared_fk):
        penalties.append(("Küçük ardışık sayı dizileri (1..n) tesadüfen örtüşüyor", 10))

    raw = sum(b.values()) - sum(p for _, p in penalties)
    score = round(max(0.0, min(100.0, raw)), 1)
    return ScoreResult(score, {k: round(v, 1) for k, v in b.items()}, penalties, reasons)


def certainty_label(score: float, declared_fk: bool, match_rate: float | None) -> str:
    """Iliskiyi 'kesin' veya 'olasi' olarak siniflandirir."""
    if declared_fk:
        if match_rate is None or match_rate >= 0.99:
            return "Kesin (tanımlı FK)"
        return "Kesin (tanımlı FK) – veride yetim kayıt var"
    if score >= STRONG_THRESHOLD:
        return "Olası – güçlü"
    if score >= ACCEPT_THRESHOLD:
        return "Olası – zayıf"
    return "Reddedildi"
