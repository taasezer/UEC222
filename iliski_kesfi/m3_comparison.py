"""
MODUL 3 - Kolon degerlerini karsilastirma
=========================================
Iki kolon icin (odevdeki B maddesi):

1. NULL olmayan degerler elde edilir           -> ColumnInfo.values (dropna ile)
2. Iki kolondaki ortak degerler belirlenir      -> isin() / kume kesisimi
3. Benzersiz degerlerin diger kolonda bulunma
   orani (kapsama) hesaplanir                   -> coverage_a_in_b / coverage_b_in_a
4. Kolonlarin tekrarli deger icerip icermedigi  -> duplicated()
5. Sonuclar M5'te iliski turu ve guven skoru icin kullanilir.

Ayrica karsilastirma oncesi "veri tipi uyumlulugu" ve "kolon anahtar adayi mi"
kontrolleri de bu modulde yer alir.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .m2_metadata import ColumnInfo

# Karsilastirma grubu: ayni gruptaki kolonlar birbiriyle karsilastirilabilir.
KIND_GROUP = {
    "integer": "int",
    "integer_text": "int",
    "text": "text",
}

MAX_KEY_TEXT_LENGTH = 40      # ortalama uzunlugu bundan fazla olan metinler anahtar olamaz
MAX_KEY_SPACE_RATIO = 0.5     # degerlerin yarisindan fazlasi bosluk iceriyorsa serbest metindir


@dataclass
class ComparisonResult:
    """Iki kolonun veri karsilastirma sonucu."""
    a: ColumnInfo
    b: ColumnInfo
    common_count: int
    coverage_a_in_b: float        # A'nin benzersiz degerlerinin B'de bulunma orani (0..1)
    coverage_b_in_a: float
    match_rate_a_in_b: float      # A'nin (NULL olmayan) satirlarinin B'de eslesme orani (0..1)
    match_rate_b_in_a: float
    jaccard: float = 0.0          # |A ∩ B| / |A ∪ B|
    orphan_count_a: int = 0       # A'da olup B'de olmayan benzersiz deger sayisi
    orphan_count_b: int = 0
    orphans_a_sample: list = field(default_factory=list)
    orphans_b_sample: list = field(default_factory=list)
    common_sample: list = field(default_factory=list)

    @property
    def a_unique(self) -> bool:
        return self.a.is_unique

    @property
    def b_unique(self) -> bool:
        return self.b.is_unique

    @property
    def has_common(self) -> bool:
        return self.common_count > 0


def is_key_candidate(col: ColumnInfo) -> tuple[bool, str]:
    """Bir kolonun iliski anahtari olabilecek turde olup olmadigini kontrol eder."""
    if col.non_null_count == 0:
        return False, "kolon bos / tamamen NULL"
    if col.value_kind not in KIND_GROUP:
        reasons = {
            "real": "ondalikli sayi (olcum degeri, anahtar degil)",
            "date": "tarih/zaman degeri",
            "blob": "BLOB veri",
            "mixed": "karisik veri tipleri",
        }
        return False, reasons.get(col.value_kind, col.value_kind)
    if col.distinct_count < 2:
        return False, "tek bir sabit deger iceriyor"
    if col.value_kind == "text":
        if col.avg_length > MAX_KEY_TEXT_LENGTH:
            return False, "uzun serbest metin"
        if col.space_ratio > MAX_KEY_SPACE_RATIO:
            return False, "bosluk iceren serbest metin (isim/aciklama)"
    return True, ""


def type_compatibility(a: ColumnInfo, b: ColumnInfo) -> tuple[float, str]:
    """Veri tipi uyumlulugu skoru (0..1) ve aciklamasi.

    0 donerse kolonlar karsilastirilmaz.
    """
    ga, gb = KIND_GROUP.get(a.value_kind), KIND_GROUP.get(b.value_kind)
    if ga is None or gb is None or ga != gb:
        return 0.0, f"uyumsuz tipler ({a.value_kind} / {b.value_kind})"
    if a.value_kind != b.value_kind:
        return 0.7, "biri sayi, digeri sayisal metin"
    if a.affinity == b.affinity:
        return 1.0, f"ayni tip ({a.affinity})"
    return 0.9, f"uyumlu tipler ({a.affinity} / {b.affinity})"


def ranges_overlap(a: ColumnInfo, b: ColumnInfo) -> bool:
    """Sayisal kolonlarin [min, max] araliklari kesisiyor mu? (hizli on eleme)"""
    if KIND_GROUP.get(a.value_kind) != "int" or KIND_GROUP.get(b.value_kind) != "int":
        return True
    return not (int(a.max_value) < int(b.min_value) or int(b.max_value) < int(a.min_value))


def sample_overlap_exists(a: ColumnInfo, b: ColumnInfo, sample_size: int = 250) -> bool:
    """Buyuk kolonlarda tam karsilastirma oncesi deterministik orneklem ile hizli on eleme."""
    if a.values is None or b.values is None:
        return False
    if a.distinct_count <= 500 and b.distinct_count <= 500:
        return True
    smaller, larger = (a.values, b.values) if a.distinct_count <= b.distinct_count else (b.values, a.values)
    u_small = pd.Series(smaller.unique())
    step = max(1, len(u_small) // sample_size)
    probe = u_small.iloc[::step].head(sample_size)
    return bool(probe.isin(larger).any())


def compare_columns(a: ColumnInfo, b: ColumnInfo) -> ComparisonResult:
    """Iki kolonun degerlerini pandas ile karsilastirir."""
    va = a.values if a.values is not None else pd.Series(dtype=object)
    vb = b.values if b.values is not None else pd.Series(dtype=object)

    ua = pd.Series(va.unique())
    ub = pd.Series(vb.unique())
    common_mask_a = ua.isin(ub)                     # A'nin benzersiz degerleri B'de var mi?
    common_mask_b = ub.isin(ua)
    common_count = int(common_mask_a.sum())

    cov_a = common_count / len(ua) if len(ua) else 0.0
    cov_b = common_count / len(ub) if len(ub) else 0.0
    rate_a = float(va.isin(ub).mean()) if len(va) else 0.0   # satir bazli eslesme
    rate_b = float(vb.isin(ua).mean()) if len(vb) else 0.0
    union_count = len(ua) + len(ub) - common_count
    jaccard = common_count / union_count if union_count else 0.0

    orph_a = ua[~common_mask_a]
    orph_b = ub[~common_mask_b]
    sample = ua[common_mask_a].head(5).tolist()
    return ComparisonResult(
        a, b, common_count, cov_a, cov_b, rate_a, rate_b,
        jaccard=round(jaccard, 4),
        orphan_count_a=int(len(orph_a)),
        orphan_count_b=int(len(orph_b)),
        orphans_a_sample=orph_a.head(10).tolist(),
        orphans_b_sample=orph_b.head(10).tolist(),
        common_sample=sample,
    )


def compare_column_sets(child_df: pd.DataFrame, parent_df: pd.DataFrame,
                        child_cols: list[str], parent_cols: list[str]) -> dict:
    """Bilesik (cok kolonlu) anahtarlar icin tuple bazli karsilastirma (merge ile).

    Donus: kapsama, satir eslesme orani, ortak tuple sayisi, benzersizlik bilgileri.
    """
    c = child_df[child_cols].dropna()
    p = parent_df[parent_cols].dropna()
    p = p.rename(columns=dict(zip(parent_cols, child_cols)))
    # tiplerin esitlenmesi (orn. int / float farki)
    for col in child_cols:
        if pd.api.types.is_numeric_dtype(c[col]) and pd.api.types.is_numeric_dtype(p[col]):
            c[col] = c[col].astype("int64")
            p[col] = p[col].astype("int64")
        else:
            c[col] = c[col].astype(str).str.strip()
            p[col] = p[col].astype(str).str.strip()

    c_unique = c.drop_duplicates()
    p_unique = p.drop_duplicates()
    merged = c_unique.merge(p_unique, on=child_cols, how="left", indicator=True)
    common = int((merged["_merge"] == "both").sum())
    orphan_df = merged[merged["_merge"] == "left_only"][child_cols]
    orphan_samples = [tuple(row) for row in orphan_df.head(10).itertuples(index=False, name=None)]
    row_merged = c.merge(p_unique, on=child_cols, how="left", indicator=True)
    return {
        "common_count": common,
        "coverage": common / len(c_unique) if len(c_unique) else 0.0,
        "match_rate": float((row_merged["_merge"] == "both").mean()) if len(c) else 0.0,
        "child_unique": not c.duplicated().any(),
        "parent_unique": not p.duplicated().any(),
        "child_distinct": len(c_unique),
        "parent_distinct": len(p_unique),
        "orphan_count": int(len(orphan_df)),
        "orphan_samples": orphan_samples,
    }
