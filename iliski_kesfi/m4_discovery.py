"""
MODUL 4 - Olasi iliskileri kesfetme
===================================
Akis:

1. Tanimli FK'lar okunur (kesin iliskiler).
2. Anahtar olabilecek kolonlar secilir (REAL, tarih, serbest metin, bos kolonlar elenir).
3. ON ELEME (performans): ayni gruptaki tipler, ortusen [min, max] araliklari,
   en az bir tarafin benzersiz olmasi (aksi halde isimler cok benzer olmali).
4. Kalan her kolon cifti M3 ile karsilastirilir, M5 ile iliski turu ve
   guven skoru hesaplanir  -> ``analyze_relationship()``
5. Bilesik (cok kolonlu) anahtar iliskileri aranir (bonus).
6. Gereksiz / alternatif adaylar ayiklanir: ayni kolon icin birden fazla
   "ebeveyn" bulunduysa en guclusu secilir; tanimli FK veya bilesik iliski
   kapsamindaki kolonlar icin tek kolonlu adaylar "Alternatif" isaretlenir.
7. N:M adaylari icin "dolayli iliski" kontrolu yapilir (ortak ust tablo).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from itertools import combinations

from . import m5_scoring as sc
from .m2_metadata import ColumnInfo, DatabaseMetadata, ForeignKey
from .m3_comparison import (compare_column_sets, compare_columns, is_key_candidate,
                            ranges_overlap, sample_overlap_exists, type_compatibility)

DECISION_ACCEPTED = "Kabul"
DECISION_ALTERNATIVE = "Alternatif"
DECISION_REJECTED = "Reddedildi"
DECISION_MANY = "N:M adayı"
DECISION_INDIRECT = "Dolaylı"

NM_NAME_THRESHOLD = 0.8     # iki tarafi da tekrarli kolonlar ancak isimler bu kadar benzerse karsilastirilir
COMPOSITE_NAME_THRESHOLD = 0.85


@dataclass
class Relationship:
    parent_table: str
    parent_columns: tuple[str, ...]
    child_table: str
    child_columns: tuple[str, ...]
    relationship: str
    confidence: float
    defined: bool
    match_rate: float | None = None       # child satirlarinin parent'ta eslesme orani (0..1)
    coverage: float | None = None         # child benzersiz degerlerinin kapsama orani (0..1)
    common_count: int = 0
    parent_distinct: int = 0
    child_distinct: int = 0
    name_similarity: float = 0.0
    type_score: float = 0.0
    jaccard: float = 0.0
    orphan_count: int = 0
    orphan_samples: list = field(default_factory=list)
    certainty: str = ""
    decision: str = ""
    breakdown: dict = field(default_factory=dict)
    penalties: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    note: str = ""

    @property
    def is_composite(self) -> bool:
        return len(self.child_columns) > 1

    @property
    def parent_ref(self) -> str:
        return f"{self.parent_table}.{'+'.join(self.parent_columns)}"

    @property
    def child_ref(self) -> str:
        return f"{self.child_table}.{'+'.join(self.child_columns)}"

    @property
    def key(self) -> tuple:
        return (self.parent_table, self.parent_columns, self.child_table, self.child_columns)

    @property
    def drawable(self) -> bool:
        return (self.decision == DECISION_ACCEPTED and
                self.relationship in (sc.REL_ONE_TO_ONE, sc.REL_ONE_TO_MANY))

    def explanation(self) -> str:
        parts = list(self.reasons)
        parts += [f"ceza: {name} (-{pts:g})" for name, pts in self.penalties]
        if self.note:
            parts.append(self.note)
        return "; ".join(parts)

    def to_dict(self) -> dict:
        """Odevde onerilen analyze_relationship() cikti bicimi."""
        return {
            "source_table": self.parent_table,
            "source_column": ", ".join(self.parent_columns),
            "target_table": self.child_table,
            "target_column": ", ".join(self.child_columns),
            "relationship": self.relationship,
            "match_rate": None if self.match_rate is None else round(self.match_rate * 100, 1),
            "coverage": None if self.coverage is None else round(self.coverage * 100, 1),
            "jaccard": round(self.jaccard * 100, 1),
            "orphan_count": self.orphan_count,
            "confidence": self.confidence,
            "defined_in_database": self.defined,
            "certainty": self.certainty,
        }


@dataclass
class DiscoveryResult:
    relationships: list[Relationship]          # raporlanacak iliskiler (Kabul + N:M)
    evaluations: list[Relationship]            # karsilastirilan tum ciftler
    stats: dict


# --------------------------------------------------------------------------- #
# Yardimcilar
# --------------------------------------------------------------------------- #
def _declared_map(meta: DatabaseMetadata) -> dict:
    """(child_table, child_cols) -> ForeignKey"""
    return {(fk.child_table, tuple(fk.child_columns)): fk for fk in meta.foreign_keys}


def _single_pk(meta: DatabaseMetadata, col: ColumnInfo) -> bool:
    pks = meta.tables[col.table].pk_columns
    return len(pks) == 1 and pks[0] == col.name


def _find_declared(declared: dict, child: ColumnInfo, parent: ColumnInfo) -> ForeignKey | None:
    fk = declared.get((child.table, (child.name,)))
    if fk and fk.parent_table == parent.table and \
            tuple(str(p).lower() for p in fk.parent_columns) == (parent.name.lower(),):
        return fk
    return None


# --------------------------------------------------------------------------- #
# Tek kolon cifti analizi
# --------------------------------------------------------------------------- #
def evaluate_pair(meta: DatabaseMetadata, a: ColumnInfo, b: ColumnInfo,
                  declared: dict | None = None) -> Relationship:
    """Iki kolonu karsilastirir, iliski turunu ve guven skorunu hesaplar."""
    declared = _declared_map(meta) if declared is None else declared
    cmp = compare_columns(a, b)
    rel_type = sc.classify_relationship(a.is_unique, b.is_unique, cmp.common_count)

    # Yonelim: tanimli FK varsa onu esas al
    fk_ab, fk_ba = _find_declared(declared, a, b), _find_declared(declared, b, a)
    if fk_ab:
        side = "b"
    elif fk_ba:
        side = "a"
    else:
        side = sc.choose_parent(a, b, cmp.coverage_a_in_b, cmp.coverage_b_in_a, rel_type)
    parent, child = (a, b) if side == "a" else (b, a)
    coverage = cmp.coverage_b_in_a if side == "a" else cmp.coverage_a_in_b
    match_rate = cmp.match_rate_b_in_a if side == "a" else cmp.match_rate_a_in_b
    orphan_count = cmp.orphan_count_b if side == "a" else cmp.orphan_count_a
    orphan_samples = cmp.orphans_b_sample if side == "a" else cmp.orphans_a_sample
    is_declared = bool(fk_ab or fk_ba)

    type_score, type_reason = type_compatibility(a, b)
    name_sim = sc.name_similarity(child.name, child.table, parent.name, parent.table)

    if rel_type == sc.REL_NONE:
        rel = Relationship(parent.table, (parent.name,), child.table, (child.name,), rel_type,
                           0.0, is_declared, match_rate, coverage, 0, parent.distinct_count,
                           child.distinct_count, name_sim, type_score,
                           jaccard=cmp.jaccard, orphan_count=orphan_count, orphan_samples=orphan_samples,
                           decision=DECISION_REJECTED, reasons=["ortak deger yok"])
        rel.certainty = sc.certainty_label(0.0, is_declared, match_rate) if is_declared else "Reddedildi"
        return rel

    res = sc.compute_confidence(parent, child, rel_type, coverage, name_sim, type_score,
                                cmp.common_count, is_declared,
                                _single_pk(meta, parent), _single_pk(meta, child))
    reasons = [type_reason] + res.reasons
    return Relationship(parent.table, (parent.name,), child.table, (child.name,), rel_type,
                        res.score, is_declared, match_rate, coverage, cmp.common_count,
                        parent.distinct_count, child.distinct_count, name_sim, type_score,
                        jaccard=cmp.jaccard, orphan_count=orphan_count, orphan_samples=orphan_samples,
                        certainty=sc.certainty_label(res.score, is_declared, match_rate),
                        breakdown=res.breakdown, penalties=res.penalties, reasons=reasons)


def analyze_relationship(meta: DatabaseMetadata, table_a: str, column_a: str,
                         table_b: str, column_b: str) -> dict:
    """Odevde onerilen fonksiyon: iki tablonun kolonlarini alir, sozluk dondurur.

    >>> analyze_relationship(meta, "Customers", "CustomerID", "Orders", "ClientNumber")
    {'source_table': 'Customers', 'source_column': 'CustomerID',
     'target_table': 'Orders', 'target_column': 'ClientNumber',
     'relationship': '1:N', 'match_rate': 100.0, 'confidence': 90.0, ...}
    """
    a, b = meta.column(table_a, column_a), meta.column(table_b, column_b)
    if type_compatibility(a, b)[0] == 0:
        return {"source_table": table_a, "source_column": column_a,
                "target_table": table_b, "target_column": column_b,
                "relationship": sc.REL_NONE, "match_rate": 0.0, "confidence": 0.0,
                "defined_in_database": False, "certainty": "Tip uyumsuz"}
    return evaluate_pair(meta, a, b).to_dict()


# --------------------------------------------------------------------------- #
# Tanimli FK ve bilesik anahtar analizi
# --------------------------------------------------------------------------- #
def _composite_relationship(meta: DatabaseMetadata, child_table: str, child_cols: list[str],
                            parent_table: str, parent_cols: list[str],
                            declared: bool) -> Relationship | None:
    """Cok kolonlu (veya veri karsilastirmasi yapilamayan) iliskiyi degerlendirir."""
    ct, pt = meta.tables[child_table], meta.tables[parent_table]
    if any(p is None for p in parent_cols):
        # "REFERENCES Tablo" yazilmis ama hedef tabloda PK yok -> SQLite rowid'i kullanir
        return Relationship(parent_table, ("rowid",), child_table, tuple(child_cols),
                            sc.REL_ONE_TO_MANY, float(sc.W_KEY), declared, decision=DECISION_ACCEPTED,
                            certainty=sc.certainty_label(0, True, None),
                            note="Hedef kolon belirtilmemis ve hedef tabloda PK yok (rowid)")
    parent_unique_by_def = (set(c.lower() for c in parent_cols) == set(c.lower() for c in pt.pk_columns)
                            or any(set(u) == set(parent_cols) for u in pt.unique_constraints))
    child_is_own_key = set(child_cols) == set(ct.pk_columns)

    name_sims = [sc.name_similarity(c, child_table, p, parent_table)
                 for c, p in zip(child_cols, parent_cols)]
    type_scores = []
    for c, p in zip(child_cols, parent_cols):
        try:
            type_scores.append(type_compatibility(ct.column(c), pt.column(p))[0])
        except KeyError:
            type_scores.append(0.0)
    name_sim = sum(name_sims) / len(name_sims)
    type_score = sum(type_scores) / len(type_scores)

    # Veri yoksa: yalnizca metadata ile tur belirlenir
    if ct.is_empty or pt.is_empty or ct.dataframe is None or pt.dataframe is None:
        if not declared:
            return None
        rel_type = sc.REL_ONE_TO_ONE if child_is_own_key else sc.REL_ONE_TO_MANY
        return Relationship(parent_table, tuple(parent_cols), child_table, tuple(child_cols),
                            rel_type, round(sc.W_KEY + sc.W_TYPE * type_score + sc.W_NAME * name_sim, 1),
                            True, None, None, 0, 0, 0, name_sim, type_score,
                            certainty=sc.certainty_label(0, True, None),
                            decision=DECISION_ACCEPTED,
                            reasons=["veritabaninda FOREIGN KEY olarak tanimli"],
                            note="Tablolardan en az biri bos: tur metadata'dan cikarildi, veri ile dogrulanamadi")

    stats = compare_column_sets(ct.dataframe, pt.dataframe, list(child_cols), list(parent_cols))
    if stats["common_count"] == 0 and not declared:
        return None
    parent_unique = stats["parent_unique"] or parent_unique_by_def
    rel_type = sc.classify_relationship(parent_unique, stats["child_unique"], stats["common_count"])
    if rel_type == sc.REL_NONE and declared:
        rel_type = sc.REL_ONE_TO_ONE if child_is_own_key else sc.REL_ONE_TO_MANY

    b = {
        "Kapsama": round(sc.W_COVERAGE * stats["coverage"], 1),
        "İsim benzerliği": round(sc.W_NAME * name_sim, 1),
        "Veri tipi": round(sc.W_TYPE * type_score, 1),
        "Benzersizlik": sc.W_UNIQUE if parent_unique else 0.0,
        "PK/FK tanımı": sc.W_KEY if declared else (12 if parent_unique_by_def else (4 if parent_unique else 0)),
    }
    penalties = []
    if stats["common_count"] < 3:
        penalties.append(("Çok az ortak değer (<3)", 20))
    if stats["coverage"] < 0.8:
        penalties.append(("Düşük kapsama (<%80): çok sayıda yetim değer", 15))
    score = round(max(0.0, min(100.0, sum(b.values()) - sum(p for _, p in penalties))), 1)
    reasons = [f"bilesik anahtar ({' + '.join(child_cols)}) tuple karsilastirmasi",
               f"{child_table} tuple'larinin %{stats['coverage'] * 100:.0f}'i {parent_table} icinde var"]
    if declared:
        reasons.append("veritabaninda bilesik FOREIGN KEY olarak tanimli")
    elif parent_unique_by_def:
        reasons.append(f"{parent_table}({', '.join(parent_cols)}) bilesik PRIMARY KEY")
    union_est = stats["child_distinct"] + stats["parent_distinct"] - stats["common_count"]
    jaccard = round(stats["common_count"] / union_est, 4) if union_est else 0.0
    return Relationship(parent_table, tuple(parent_cols), child_table, tuple(child_cols), rel_type,
                        score, declared, stats["match_rate"], stats["coverage"],
                        stats["common_count"], stats["parent_distinct"], stats["child_distinct"],
                        round(name_sim, 3), type_score,
                        jaccard=jaccard,
                        orphan_count=stats.get("orphan_count", 0),
                        orphan_samples=stats.get("orphan_samples", []),
                        certainty=sc.certainty_label(score, declared, stats["match_rate"]),
                        breakdown=b, penalties=penalties, reasons=reasons)


def _match_composite_by_data(ct, pt, key_cols: tuple[str, ...]) -> list[str] | None:
    """Isimler farkli olsa bile veri kapsamasi yuksek kolonlardan bilesik anahtar eslemesi arar."""
    if len(key_cols) > 3:
        return None
    key_info = [pt.column(k) for k in key_cols]
    per_key_candidates: list[list[tuple[float, ColumnInfo]]] = []
    for kcol in key_info:
        opts = []
        for c in ct.columns:
            ok, _ = is_key_candidate(c)
            if not ok or type_compatibility(c, kcol)[0] == 0 or not ranges_overlap(c, kcol):
                continue
            cmp = compare_columns(c, kcol)
            if cmp.coverage_a_in_b >= 0.70 and cmp.common_count >= 3:
                sim = sc.name_similarity(c.name, ct.name, kcol.name, pt.name)
                opts.append((cmp.coverage_a_in_b + 0.3 * sim, c))
        if not opts:
            return None
        opts.sort(key=lambda x: x[0], reverse=True)
        per_key_candidates.append(opts[:3])

    best_map, best_score = None, -1.0
    if len(key_cols) == 2:
        for s1, c1 in per_key_candidates[0]:
            for s2, c2 in per_key_candidates[1]:
                if c1.name != c2.name and (s1 + s2) > best_score:
                    best_score = s1 + s2
                    best_map = [c1.name, c2.name]
    elif len(key_cols) == 3:
        for s1, c1 in per_key_candidates[0]:
            for s2, c2 in per_key_candidates[1]:
                for s3, c3 in per_key_candidates[2]:
                    if len({c1.name, c2.name, c3.name}) == 3 and (s1 + s2 + s3) > best_score:
                        best_score = s1 + s2 + s3
                        best_map = [c1.name, c2.name, c3.name]
    return best_map


def discover_composite_relationships(meta: DatabaseMetadata, declared: dict) -> list[Relationship]:
    """Bilesik PK/UNIQUE anahtarlara sahip tablolara referans veren kolon gruplarini arar.

    Asama 1: Isim benzerligi yuksek kolon eslesmesi.
    Asama 2: Isimler farkliysa veri kapsamasina dayali eslesme.
    """
    found = []
    for pt in meta.tables.values():
        key_sets = ([tuple(pt.pk_columns)] if pt.has_composite_pk else []) + \
                   [u for u in pt.unique_constraints if len(u) > 1]
        if pt.is_empty:
            continue
        for key_cols in key_sets:
            for ct in meta.tables.values():
                if ct.name == pt.name or ct.is_empty:
                    continue
                mapping, used = [], set()
                for k in key_cols:
                    kcol = pt.column(k)
                    best, best_sim = None, 0.0
                    for c in ct.columns:
                        if c.name in used or type_compatibility(c, kcol)[0] == 0:
                            continue
                        sim = sc.name_similarity(c.name, ct.name, k, pt.name)
                        if sim > best_sim:
                            best, best_sim = c, sim
                    if best is None or best_sim < COMPOSITE_NAME_THRESHOLD:
                        mapping = []
                        break
                    mapping.append(best.name)
                    used.add(best.name)

                from_data = False
                if len(mapping) != len(key_cols):
                    data_map = _match_composite_by_data(ct, pt, key_cols)
                    if not data_map:
                        continue
                    mapping = data_map
                    from_data = True

                if (ct.name, tuple(mapping)) in declared:
                    continue
                rel = _composite_relationship(meta, ct.name, mapping, pt.name, list(key_cols), False)
                if rel and (not from_data or (rel.coverage is not None and rel.coverage >= 0.75 and rel.common_count >= 3)):
                    if from_data:
                        rel.reasons.append("bilesik eslesme isim yerine veri kapsamasindan kesfedildi")
                    found.append(rel)
    return found


# --------------------------------------------------------------------------- #
# Ana kesif fonksiyonu
# --------------------------------------------------------------------------- #
def discover_relationships(meta: DatabaseMetadata) -> DiscoveryResult:
    started = time.perf_counter()
    declared = _declared_map(meta)
    stats = {"Toplam kolon": len(meta.all_columns), "Elenen kolonlar": {}, "Atlanan çiftler": {}}

    # 1) Anahtar adayi kolonlar
    candidates: list[ColumnInfo] = []
    for col in meta.all_columns:
        ok, reason = is_key_candidate(col)
        if ok:
            candidates.append(col)
        else:
            stats["Elenen kolonlar"][col.ref] = reason
    stats["Anahtar adayı kolon"] = len(candidates)

    skipped: dict[str, int] = {}

    def skip(reason: str):
        skipped[reason] = skipped.get(reason, 0) + 1

    # 2) On eleme + karsilastirma
    evaluations: list[Relationship] = []
    evaluated_keys = set()
    total_pairs = 0
    for a, b in combinations(candidates, 2):
        total_pairs += 1
        if a.table == b.table:
            pks = meta.tables[a.table].pk_columns
            if not (len(pks) == 1 and ((a.name in pks) != (b.name in pks))):
                skip("Aynı tablo (kendine referans adayı değil)")
                continue
        if type_compatibility(a, b)[0] == 0:
            skip("Veri tipi uyumsuz")
            continue
        if not ranges_overlap(a, b):
            skip("Değer aralıkları örtüşmüyor (min/max)")
            continue
        if not sample_overlap_exists(a, b):
            skip("Büyük kolon örnekleminde ortak değer yok")
            continue
        if not a.is_unique and not b.is_unique:
            if sc.name_similarity(a.name, a.table, b.name, b.table) < NM_NAME_THRESHOLD:
                skip("İki kolon da tekrarlı ve isimler farklı")
                continue
        rel = evaluate_pair(meta, a, b, declared)
        evaluations.append(rel)
        evaluated_keys.add(rel.key)

    stats["Olası kolon çifti"] = total_pairs
    stats["Karşılaştırılan çift"] = len(evaluations)
    stats["Atlanan çiftler"] = skipped

    # 3) Tanimli FK'lar (on elemeye takilmis veya bilesik olanlar dahil)
    for fk in meta.foreign_keys:
        if fk.parent_table not in meta.tables:
            continue
        key = (fk.parent_table, tuple(fk.parent_columns), fk.child_table, tuple(fk.child_columns))
        if key in evaluated_keys:
            continue
        rel = None
        if not fk.is_composite:
            try:
                c = meta.column(fk.child_table, fk.child_columns[0])
                p = meta.column(fk.parent_table, fk.parent_columns[0])
                if c.non_null_count and p.non_null_count:
                    rel = evaluate_pair(meta, c, p, declared)
            except KeyError:
                pass
        if rel is None or rel.relationship == sc.REL_NONE:
            rel = _composite_relationship(meta, fk.child_table, list(fk.child_columns),
                                          fk.parent_table, list(fk.parent_columns), True)
        if rel:
            evaluations.append(rel)

    # 4) Bilesik anahtar kesfi
    composite = discover_composite_relationships(meta, declared)
    evaluations.extend(composite)
    stats["Bileşik anahtar adayı"] = len(composite)

    _decide(evaluations)
    reported = [r for r in evaluations if r.decision in (DECISION_ACCEPTED, DECISION_MANY)]
    reported.sort(key=lambda r: (not r.defined, r.decision != DECISION_ACCEPTED, -r.confidence))
    evaluations.sort(key=lambda r: (not r.defined, -r.confidence))
    elim_rate = (1.0 - stats["Karşılaştırılan çift"] / total_pairs) * 100 if total_pairs else 0.0
    stats["Ön eleme oranı (%)"] = round(elim_rate, 1)
    stats["Keşif süresi (sn)"] = round(time.perf_counter() - started, 4)
    return DiscoveryResult(reported, evaluations, stats)


def _decide(evals: list[Relationship]) -> None:
    """Her degerlendirmeye nihai karar atar (Kabul / Alternatif / Reddedildi / N:M / Dolayli)."""
    accepted_thr = sc.ACCEPT_THRESHOLD

    # a) Ilk karar
    for r in evals:
        if r.defined:
            r.decision = DECISION_ACCEPTED
        elif r.relationship == sc.REL_NONE or r.confidence < accepted_thr:
            r.decision = DECISION_REJECTED
            r.certainty = "Reddedildi"
        elif r.relationship == sc.REL_MANY_TO_MANY:
            r.decision = DECISION_MANY
            r.certainty = "N:M adayı"
        else:
            r.decision = DECISION_ACCEPTED

    # b) Tanimli FK veya kabul edilen bilesik iliski kapsamindaki kolonlar
    covered: dict[tuple, Relationship] = {}
    for r in evals:
        if r.decision == DECISION_ACCEPTED and (r.defined or r.is_composite):
            for c in r.child_columns:
                covered.setdefault((r.child_table, c), r)

    # 1:1 iliskide "cocuk" olan kolonlar (kok varlik olmayanlar)
    child_in_1to1 = {(r.child_table, r.child_columns[0]) for r in evals
                     if r.decision == DECISION_ACCEPTED and not r.is_composite
                     and r.relationship == sc.REL_ONE_TO_ONE}

    groups: dict[tuple, list[Relationship]] = {}
    for r in evals:
        if r.decision != DECISION_ACCEPTED or r.defined or r.is_composite:
            continue
        ck = (r.child_table, r.child_columns[0])
        if ck in covered:
            owner = covered[ck]
            r.decision = DECISION_ALTERNATIVE
            r.note = (f"{r.child_ref} zaten {owner.parent_ref} ile "
                      f"{'tanimli FK' if owner.defined else 'bilesik iliski'} kapsaminda")
            continue
        groups.setdefault(ck, []).append(r)

    for ck, rels in groups.items():
        rels.sort(key=lambda r: (r.confidence,
                                 (r.parent_table, r.parent_columns[0]) not in child_in_1to1,
                                 r.parent_distinct), reverse=True)
        best = rels[0]
        for other in rels[1:]:
            other.decision = DECISION_ALTERNATIVE
            other.note = f"daha guclu aday secildi: {best.parent_ref} (%{best.confidence:g})"

    # c) N:M adaylari: ortak ust tablo uzerinden dolayli mi?
    parents_of: dict[tuple, set] = {}
    for r in evals:
        if r.decision == DECISION_ACCEPTED:
            for c, p in zip(r.child_columns, r.parent_columns):
                parents_of.setdefault((r.child_table, c), set()).add((r.parent_table, p))
    for r in evals:
        if r.decision != DECISION_MANY:
            continue
        x, y = (r.child_table, r.child_columns[0]), (r.parent_table, r.parent_columns[0])
        px, py = parents_of.get(x, set()), parents_of.get(y, set())
        common = px & py
        if common or y in px or x in py:
            r.decision = DECISION_INDIRECT
            r.certainty = "Dolaylı ilişki"
            via = next(iter(common)) if common else (y if y in px else x)
            r.note = f"iki kolon da {via[0]}.{via[1]} kolonuna bagli; dogrudan iliski degil"
