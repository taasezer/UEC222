"""
MODUL 2 - Metadata cikarma
==========================
SQLite PRAGMA komutlari ve Pandas kullanilarak su bilgiler otomatik elde edilir:

1. Tum tablolarin isimleri                     (sqlite_master)
2. Kolon isimleri ve veri tipleri              (PRAGMA table_info)
3. Tablolardaki toplam kayit sayilari          (SELECT COUNT(*))
4. Primary Key / Foreign Key / UNIQUE tanimlari (PRAGMA table_info,
                                                 foreign_key_list, index_list)
5. Her kolondaki NULL ve benzersiz deger sayisi (pandas isna().sum(), nunique())

Ayrica her kolon icin karsilastirma modulunde kullanilacak bir "profil"
(deger turu, min/max, normalize edilmis degerler, ardisik sayi olup olmadigi)
hazirlanir. Boylece degerler bir kez hesaplanir, tum kolon ciftlerinde
tekrar tekrar kullanilir (performans).
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .m1_connection import DatabaseSession, quote_identifier

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$")
INT_TEXT_RE = re.compile(r"^-?\d+$")


# --------------------------------------------------------------------------- #
# Veri yapilari
# --------------------------------------------------------------------------- #
@dataclass
class ForeignKey:
    """Veritabaninda TANIMLI bir Foreign Key (tek veya bilesik)."""
    child_table: str
    child_columns: tuple[str, ...]
    parent_table: str
    parent_columns: tuple[str, ...]

    @property
    def is_composite(self) -> bool:
        return len(self.child_columns) > 1


@dataclass
class ColumnInfo:
    """Bir kolonun metadata + veri profili."""
    table: str
    name: str
    declared_type: str
    affinity: str                 # INTEGER / TEXT / REAL / NUMERIC / BLOB
    notnull: bool
    pk_index: int                 # 0: PK degil, 1..n: PK icindeki sirasi
    row_count: int = 0
    null_count: int = 0
    non_null_count: int = 0
    distinct_count: int = 0
    is_unique: bool = False       # NULL olmayan degerlerin hepsi farkli mi?
    value_kind: str = "empty"     # integer / integer_text / real / text / date / blob / mixed / empty
    min_value: object = None
    max_value: object = None
    avg_length: float = 0.0
    space_ratio: float = 0.0      # metinlerde bosluk iceren deger orani
    dense_small_sequence: bool = False  # 1..n gibi kucuk ardisik tamsayilar mi?
    has_unique_index: bool = False
    values: pd.Series | None = field(default=None, repr=False)  # normalize edilmis, NULL'suz

    @property
    def is_pk(self) -> bool:
        return self.pk_index > 0

    @property
    def has_duplicates(self) -> bool:
        return self.non_null_count > 0 and not self.is_unique

    @property
    def ref(self) -> str:
        return f"{self.table}.{self.name}"


@dataclass
class TableInfo:
    name: str
    row_count: int
    columns: list[ColumnInfo]
    pk_columns: list[str]
    foreign_keys: list[ForeignKey]
    unique_constraints: list[tuple[str, ...]]
    dataframe: pd.DataFrame | None = field(default=None, repr=False)

    @property
    def is_empty(self) -> bool:
        return self.row_count == 0

    @property
    def has_composite_pk(self) -> bool:
        return len(self.pk_columns) > 1

    def column(self, name: str) -> ColumnInfo:
        for c in self.columns:
            if c.name.lower() == name.lower():
                return c
        raise KeyError(f"{self.name} tablosunda {name} kolonu yok")


@dataclass
class DatabaseMetadata:
    path: str
    tables: dict[str, TableInfo]
    warnings: list[str] = field(default_factory=list)
    dialect: str = "sqlite"
    extract_seconds: float = 0.0

    def column(self, table: str, column: str) -> ColumnInfo:
        return self.tables[table].column(column)

    @property
    def all_columns(self) -> list[ColumnInfo]:
        return [c for t in self.tables.values() for c in t.columns]

    @property
    def foreign_keys(self) -> list[ForeignKey]:
        return [fk for t in self.tables.values() for fk in t.foreign_keys]


# --------------------------------------------------------------------------- #
# Yardimci fonksiyonlar
# --------------------------------------------------------------------------- #
def type_affinity(declared_type: str | None) -> str:
    """SQLite / PostgreSQL / MySQL veri tiplerini ortak yakinlik sinifina esler."""
    t = (declared_type or "").upper()
    if any(k in t for k in ("INT", "SERIAL")):
        return "INTEGER"
    if any(k in t for k in ("CHAR", "CLOB", "TEXT", "UUID", "ENUM", "SET")):
        return "TEXT"
    if t == "" or any(k in t for k in ("BLOB", "BYTEA", "BINARY")):
        return "BLOB"
    if any(k in t for k in ("REAL", "FLOA", "DOUB")):
        return "REAL"
    return "NUMERIC"


def list_tables(conn: sqlite3.Connection) -> list[str]:
    """Kullanici tablolarinin isimlerini dondurur (sqlite_ ic tablolari haric)."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def get_row_count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {quote_identifier(table)}").fetchone()[0]


def get_columns(conn: sqlite3.Connection, table: str) -> list[dict]:
    """PRAGMA table_info -> kolon adi, tip, NOT NULL, PK sirasi."""
    rows = conn.execute(f"PRAGMA table_info({quote_identifier(table)})").fetchall()
    return [{"name": r[1], "type": r[2] or "", "notnull": bool(r[3]), "pk": int(r[5])}
            for r in rows]


def get_foreign_keys(conn: sqlite3.Connection, table: str,
                     pk_lookup: dict[str, list[str]]) -> list[ForeignKey]:
    """PRAGMA foreign_key_list -> tanimli FK'lar (bilesik FK'lar gruplanir)."""
    rows = conn.execute(f"PRAGMA foreign_key_list({quote_identifier(table)})").fetchall()
    groups: dict[int, list] = {}
    for r in rows:
        # r: id, seq, table, from, to, on_update, on_delete, match
        groups.setdefault(r[0], []).append(r)
    fks = []
    for _id, items in sorted(groups.items()):
        items.sort(key=lambda r: r[1])
        parent = items[0][2]
        child_cols = tuple(r[3] for r in items)
        parent_cols = tuple(r[4] for r in items)
        if any(c is None for c in parent_cols):
            # "REFERENCES Tablo" seklinde kolon verilmemisse hedef, tablonun PK'sidir.
            parent_cols = tuple(pk_lookup.get(parent, [None] * len(items)))
        # Hedef tablo adini gercek yazimina esitle (buyuk/kucuk harf farki olabilir)
        for real in pk_lookup:
            if real.lower() == str(parent).lower():
                parent = real
        fks.append(ForeignKey(table, child_cols, parent, tuple(parent_cols)))
    return fks


def get_unique_constraints(conn: sqlite3.Connection, table: str) -> list[tuple[str, ...]]:
    """UNIQUE kisitlari ve UNIQUE index'ler (PK haric)."""
    result = []
    for r in conn.execute(f"PRAGMA index_list({quote_identifier(table)})").fetchall():
        # r: seq, name, unique, origin, partial
        name, unique, origin = r[1], r[2], r[3]
        if unique and origin != "pk":
            cols = conn.execute(f"PRAGMA index_info({quote_identifier(name)})").fetchall()
            result.append(tuple(c[2] for c in cols))
    return result


def load_table_data(conn: sqlite3.Connection, table: str,
                    max_rows: int | None = None) -> pd.DataFrame:
    """Tabloyu pandas DataFrame'e aktarir (pd.read_sql_query)."""
    sql = f"SELECT * FROM {quote_identifier(table)}"
    if max_rows:
        sql += f" LIMIT {int(max_rows)}"
    return pd.read_sql_query(sql, conn)


def _normalize_values(series: pd.Series) -> tuple[pd.Series, str]:
    """NULL'suz degerleri karsilastirilabilir bicime getirir ve deger turunu bulur.

    * 1001.0 gibi tam sayi degerli float'lar -> int
    * '1001' gibi sadece rakam iceren metinler -> int  (tur: integer_text)
    * metinlerin basindaki/sonundaki bosluklar silinir
    """
    s = series.dropna()
    if s.empty:
        return s, "empty"

    types = {type(v) for v in s}
    if types <= {bytes, bytearray, memoryview}:
        return s, "blob"

    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in s) or \
            pd.api.types.is_numeric_dtype(s):
        num = pd.to_numeric(s, errors="coerce").dropna()
        if len(num) == len(s) and (num % 1 == 0).all():
            return num.astype("int64"), "integer"
        return num.astype(float), "real"

    if types <= {str}:
        stripped = s.str.strip()
        if stripped.str.match(INT_TEXT_RE).all():
            return stripped.astype("int64"), "integer_text"
        if stripped.str.match(ISO_DATE_RE).mean() >= 0.9:
            return stripped, "date"
        return stripped, "text"

    # Karisik tipler (SQLite dinamik tiplidir): hepsini metin olarak karsilastir
    return s.astype(str).str.strip(), "mixed"


def profile_column(table: str, meta_row: dict, df: pd.DataFrame | None,
                   row_count: int, unique_single: set[str]) -> ColumnInfo:
    """Bir kolonun metadata + istatistik profilini olusturur (pandas ile)."""
    col = ColumnInfo(
        table=table,
        name=meta_row["name"],
        declared_type=meta_row["type"],
        affinity=type_affinity(meta_row["type"]),
        notnull=meta_row["notnull"],
        pk_index=meta_row["pk"],
        row_count=row_count,
        has_unique_index=meta_row["name"].lower() in unique_single,
    )
    if df is None or df.empty or col.name not in df.columns:
        return col

    series = df[col.name]
    col.null_count = int(series.isna().sum())          # NULL sayisi
    values, kind = _normalize_values(series)
    col.values = values.reset_index(drop=True)
    col.value_kind = kind
    col.non_null_count = int(len(values))
    col.distinct_count = int(values.nunique())          # benzersiz deger sayisi
    col.is_unique = col.non_null_count > 0 and not values.duplicated().any()

    if kind in ("integer", "integer_text", "real"):
        col.min_value, col.max_value = values.min(), values.max()
        if kind != "real" and col.distinct_count > 0:
            span = int(col.max_value) - int(col.min_value) + 1
            col.dense_small_sequence = (int(col.min_value) <= 10 and
                                        span <= 1.25 * col.distinct_count)
    elif kind in ("text", "date", "mixed"):
        lengths = values.astype(str).str.len()
        col.avg_length = float(lengths.mean())
        col.space_ratio = float(values.astype(str).str.contains(" ").mean())
        col.min_value, col.max_value = values.min(), values.max()
    return col


# --------------------------------------------------------------------------- #
# Ana fonksiyon (SQLite + SQLAlchemy coklu veritabani)
# --------------------------------------------------------------------------- #
def _extract_sqlite(conn: sqlite3.Connection, db_path: str | Path,
                    max_rows: int | None, started: float) -> DatabaseMetadata:
    warnings: list[str] = []
    table_names = list_tables(conn)
    if not table_names:
        warnings.append("Veritabaninda hic tablo bulunamadi.")

    raw_columns = {t: get_columns(conn, t) for t in table_names}
    pk_lookup = {t: [c["name"] for c in sorted(cols, key=lambda c: c["pk"]) if c["pk"] > 0]
                 for t, cols in raw_columns.items()}

    tables: dict[str, TableInfo] = {}
    for t in table_names:
        try:
            row_count = get_row_count(conn, t)
            fks = get_foreign_keys(conn, t, pk_lookup)
            uniques = get_unique_constraints(conn, t)
            df = load_table_data(conn, t, max_rows) if row_count else None
        except (sqlite3.Error, pd.errors.DatabaseError) as exc:
            warnings.append(f"{t} tablosu okunamadi, atlandi: {exc}")
            continue

        if row_count == 0:
            warnings.append(f"{t} tablosu bos (0 kayit); veri karsilastirmasina katilmayacak.")
        if max_rows and row_count > max_rows:
            warnings.append(f"{t}: {row_count} kaydin yalnizca ilk {max_rows} tanesi analiz edildi.")

        unique_single = {u[0].lower() for u in uniques if len(u) == 1}
        cols = [profile_column(t, c, df, row_count, unique_single) for c in raw_columns[t]]
        for fk in fks:
            if fk.parent_table not in raw_columns:
                warnings.append(f"{t} tablosundaki FK, var olmayan {fk.parent_table} tablosunu gosteriyor.")
        tables[t] = TableInfo(t, row_count, cols, pk_lookup[t], fks, uniques, df)

    return DatabaseMetadata(str(db_path), tables, warnings, dialect="sqlite",
                            extract_seconds=round(time.perf_counter() - started, 4))


def _extract_sqlalchemy(session: DatabaseSession, db_path: str | Path,
                        max_rows: int | None, schema: str | None,
                        started: float) -> DatabaseMetadata:
    from sqlalchemy import inspect, text

    insp = inspect(session.engine)
    target_schema = schema or session.schema
    if target_schema is None and session.dialect == "postgresql":
        target_schema = "public"

    table_names = sorted(t for t in insp.get_table_names(schema=target_schema)
                         if not t.startswith("sqlite_"))
    warnings: list[str] = []
    if not table_names:
        warnings.append("Veritabaninda hic tablo bulunamadi.")

    raw_columns: dict[str, list[dict]] = {}
    pk_lookup: dict[str, list[str]] = {}
    for t in table_names:
        pk_info = insp.get_pk_constraint(t, schema=target_schema) or {}
        pk_cols = list(pk_info.get("constrained_columns") or [])
        pk_pos = {name.lower(): idx + 1 for idx, name in enumerate(pk_cols)}
        pk_lookup[t] = pk_cols
        cols_meta = []
        for c in insp.get_columns(t, schema=target_schema):
            cols_meta.append({
                "name": c["name"],
                "type": str(c.get("type") or ""),
                "notnull": not bool(c.get("nullable", True)),
                "pk": pk_pos.get(c["name"].lower(), 0),
            })
        raw_columns[t] = cols_meta

    tables: dict[str, TableInfo] = {}
    for t in table_names:
        q_table = quote_identifier(t, session.dialect)
        if target_schema:
            q_full = f"{quote_identifier(target_schema, session.dialect)}.{q_table}"
        else:
            q_full = q_table

        try:
            row_count = int(session.sa_conn.execute(text(f"SELECT COUNT(*) FROM {q_full}")).scalar() or 0)
            fks: list[ForeignKey] = []
            for fk in insp.get_foreign_keys(t, schema=target_schema):
                parent = fk.get("referred_table")
                child_cols = tuple(fk.get("constrained_columns") or [])
                parent_cols = tuple(fk.get("referred_columns") or [])
                for real in pk_lookup:
                    if parent and real.lower() == parent.lower():
                        parent = real
                if parent and child_cols:
                    fks.append(ForeignKey(t, child_cols, parent, parent_cols))

            uniques: list[tuple[str, ...]] = []
            for uq in insp.get_unique_constraints(t, schema=target_schema):
                ucols = tuple(uq.get("column_names") or [])
                if ucols:
                    uniques.append(ucols)
            for ix in insp.get_indexes(t, schema=target_schema):
                if ix.get("unique"):
                    icols = tuple(ix.get("column_names") or [])
                    if icols and icols not in uniques:
                        uniques.append(icols)

            if row_count:
                sql = f"SELECT * FROM {q_full}"
                if max_rows:
                    sql += f" LIMIT {int(max_rows)}"
                df = pd.read_sql_query(text(sql), session.sa_conn)
            else:
                df = None
        except Exception as exc:
            warnings.append(f"{t} tablosu okunamadi, atlandi: {exc}")
            continue

        if row_count == 0:
            warnings.append(f"{t} tablosu bos (0 kayit); veri karsilastirmasina katilmayacak.")
        if max_rows and row_count > max_rows:
            warnings.append(f"{t}: {row_count} kaydin yalnizca ilk {max_rows} tanesi analiz edildi.")

        unique_single = {u[0].lower() for u in uniques if len(u) == 1}
        cols = [profile_column(t, c, df, row_count, unique_single) for c in raw_columns[t]]
        for fk in fks:
            if fk.parent_table not in raw_columns:
                warnings.append(f"{t} tablosundaki FK, var olmayan {fk.parent_table} tablosunu gosteriyor.")
        tables[t] = TableInfo(t, row_count, cols, pk_lookup[t], fks, uniques, df)

    return DatabaseMetadata(str(db_path or session.display_name), tables, warnings,
                            dialect=session.dialect,
                            extract_seconds=round(time.perf_counter() - started, 4))


def extract_metadata(conn_or_session: sqlite3.Connection | DatabaseSession,
                     db_path: str | Path = "",
                     max_rows: int | None = None,
                     schema: str | None = None) -> DatabaseMetadata:
    """SQLite veya SQLAlchemy (PostgreSQL/MySQL) baglantisindan metadata cikarir."""
    started = time.perf_counter()
    if isinstance(conn_or_session, DatabaseSession):
        if conn_or_session.backend == "sqlite" and conn_or_session.raw_conn is not None:
            return _extract_sqlite(conn_or_session.raw_conn,
                                   db_path or conn_or_session.target, max_rows, started)
        return _extract_sqlalchemy(conn_or_session, db_path or conn_or_session.target,
                                   max_rows, schema, started)
    return _extract_sqlite(conn_or_session, db_path, max_rows, started)


def metadata_to_dataframe(meta: DatabaseMetadata) -> pd.DataFrame:
    """Kolon bazli metadata raporunu DataFrame olarak dondurur."""
    fk_cols = {}
    for fk in meta.foreign_keys:
        for c, p in zip(fk.child_columns, fk.parent_columns):
            fk_cols[(fk.child_table, c)] = f"{fk.parent_table}.{p}"
    rows = []
    for t in meta.tables.values():
        for c in t.columns:
            rows.append({
                "Tablo": t.name,
                "Tablo kayit sayisi": t.row_count,
                "Kolon": c.name,
                "Veri tipi": c.declared_type or "(yok)",
                "Tip yakinligi": c.affinity,
                "Gercek deger turu": c.value_kind,
                "PK": "Evet" if c.is_pk else "",
                "FK (tanimli)": fk_cols.get((t.name, c.name), ""),
                "NOT NULL": "Evet" if c.notnull else "",
                "NULL sayisi": c.null_count,
                "Benzersiz deger sayisi": c.distinct_count,
                "Tekrarli deger var mi": "Evet" if c.has_duplicates else "Hayir",
                "Min": c.min_value,
                "Max": c.max_value,
            })
    return pd.DataFrame(rows)


def tables_to_dataframe(meta: DatabaseMetadata) -> pd.DataFrame:
    rows = []
    for t in meta.tables.values():
        rows.append({
            "Tablo": t.name,
            "Kayit sayisi": t.row_count,
            "Kolon sayisi": len(t.columns),
            "Primary Key": ", ".join(t.pk_columns) or "(yok)",
            "Foreign Key'ler": "; ".join(
                f"({', '.join(fk.child_columns)}) -> {fk.parent_table}({', '.join(map(str, fk.parent_columns))})"
                for fk in t.foreign_keys) or "",
            "UNIQUE kisitlari": "; ".join(", ".join(u) for u in t.unique_constraints),
        })
    return pd.DataFrame(rows)
