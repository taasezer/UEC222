"""
MODUL 1 - Veritabanina baglanma (Coklu Veritabani Destegi)
===========================================================
SQLite, PostgreSQL ve MySQL veritabanlarina SADECE OKUMA (read-only) modunda baglanir.

* Yerel SQLite dosyasi verilirse: ``?mode=ro`` URI + ``PRAGMA query_only = ON``.
* Baglanti URL'si verilirse (``postgresql://...``, ``mysql://...``, ``sqlite:///...``):
  SQLAlchemy motoru uzerinden salt-okunur baglanti acilir.
* Dosya yok / SQLite degil / bozuk / baglanti hatasi gibi durumlar anlamli bir
  ``DatabaseConnectionError`` hatasina donusturulur.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SQLITE_HEADER = b"SQLite format 3\x00"


class DatabaseConnectionError(Exception):
    """Veritabanina baglanilamadiginda firlatilan hata."""


@dataclass
class DatabaseSession:
    """SQLite veya SQLAlchemy (PostgreSQL / MySQL) baglantisini tek arayuzde sarmalar."""
    target: str
    backend: str            # "sqlite" | "sqlalchemy"
    dialect: str            # "sqlite" | "postgresql" | "mysql"
    schema: str | None = None
    raw_conn: sqlite3.Connection | None = None
    engine: Any = None
    sa_conn: Any = None

    @property
    def display_name(self) -> str:
        if self.backend == "sqlite" and not is_database_url(self.target):
            return Path(self.target).name
        parsed = urlparse(self.target)
        db = parsed.path.lstrip("/") or self.target
        return f"{self.dialect}://{db}"


def is_database_url(target: str | Path) -> bool:
    """Verilen hedefin bir veritabani baglanti URL'si olup olmadigini kontrol eder."""
    s = str(target).strip()
    return "://" in s and s.split("://", 1)[0].lower().split("+")[0] in (
        "sqlite", "postgresql", "postgres", "mysql", "mariadb"
    )


def detect_dialect(target: str | Path) -> str:
    """Baglanti hedefinden veritabani motorunu ('sqlite', 'postgresql', 'mysql') belirler."""
    s = str(target).strip()
    if not is_database_url(s):
        return "sqlite"
    scheme = s.split("://", 1)[0].lower().split("+")[0]
    if scheme in ("postgresql", "postgres"):
        return "postgresql"
    if scheme in ("mysql", "mariadb"):
        return "mysql"
    return "sqlite"


def quote_identifier(name: str, dialect: str = "sqlite") -> str:
    """Tablo/kolon adini SQL lehcesine gore guvenli bicimde tirnak icine alir."""
    if dialect == "mysql":
        return "`" + str(name).replace("`", "``") + "`"
    return '"' + str(name).replace('"', '""') + '"'


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Yerel SQLite veritabanina salt-okunur baglanti acar."""
    path = Path(db_path).expanduser()

    if not path.exists():
        raise DatabaseConnectionError(f"Veritabani dosyasi bulunamadi: {path}")
    if path.is_dir():
        raise DatabaseConnectionError(f"Verilen yol bir klasor, dosya degil: {path}")
    if path.stat().st_size == 0:
        raise DatabaseConnectionError(f"Veritabani dosyasi bos (0 bayt): {path}")

    try:
        with open(path, "rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise DatabaseConnectionError(f"Dosya okunamadi: {exc}") from exc
    if header != SQLITE_HEADER:
        raise DatabaseConnectionError(f"Dosya gecerli bir SQLite veritabani degil: {path}")

    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only = ON")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.DatabaseError as exc:
        raise DatabaseConnectionError(f"Veritabani acilamadi veya bozuk: {exc}") from exc
    return conn


def _normalize_sa_url(url: str) -> tuple[str, str]:
    """SQLAlchemy URL'sini normalize eder (postgres:// -> postgresql+psycopg2://, mysql:// -> mysql+pymysql://)."""
    dialect = detect_dialect(url)
    scheme, rest = url.split("://", 1)
    low = scheme.lower()
    if low == "postgres":
        return f"postgresql+psycopg2://{rest}", "postgresql"
    if low == "postgresql":
        return f"postgresql+psycopg2://{rest}", "postgresql"
    if low in ("mysql", "mariadb"):
        return f"mysql+pymysql://{rest}", "mysql"
    return url, dialect


def open_database(target: str | Path, schema: str | None = None) -> DatabaseSession:
    """SQLite dosya yolu veya SQLAlchemy URL'si ile salt-okunur oturum acar."""
    target_str = str(target).strip()
    if not is_database_url(target_str):
        conn = connect_readonly(target_str)
        return DatabaseSession(target=target_str, backend="sqlite", dialect="sqlite",
                               schema=schema, raw_conn=conn)

    try:
        from sqlalchemy import create_engine, text
        from sqlalchemy.exc import SQLAlchemyError
    except ImportError as exc:
        raise DatabaseConnectionError("Coklu veritabani destegi icin 'sqlalchemy' kurulu olmalidir.") from exc

    sa_url, dialect = _normalize_sa_url(target_str)
    connect_args = {}
    exec_opts = {}
    if dialect == "postgresql":
        exec_opts["postgresql_readonly"] = True

    try:
        engine = create_engine(sa_url, connect_args=connect_args, future=True)
        sa_conn = engine.connect()
        if exec_opts:
            sa_conn = sa_conn.execution_options(**exec_opts)
        if dialect == "sqlite":
            sa_conn.execute(text("PRAGMA query_only = ON"))
        elif dialect == "mysql":
            try:
                sa_conn.execute(text("SET SESSION TRANSACTION READ ONLY"))
            except SQLAlchemyError:
                pass
        sa_conn.execute(text("SELECT 1")).fetchone()
    except Exception as exc:
        raise DatabaseConnectionError(f"Veritabani baglantisi kurulamadi ({dialect}): {exc}") from exc

    return DatabaseSession(
        target=target_str,
        backend="sqlalchemy",
        dialect=dialect,
        schema=schema,
        engine=engine,
        sa_conn=sa_conn,
    )


def close_connection(conn: sqlite3.Connection | None) -> None:
    """Baglantiyi guvenli sekilde kapatir (None ise bir sey yapmaz)."""
    if conn is not None:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def close_session(session: DatabaseSession | None) -> None:
    """DatabaseSession nesnesini guvenli sekilde kapatir."""
    if session is None:
        return
    close_connection(session.raw_conn)
    if session.sa_conn is not None:
        try:
            session.sa_conn.close()
        except Exception:
            pass
    if session.engine is not None:
        try:
            session.engine.dispose()
        except Exception:
            pass
