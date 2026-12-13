"""
UEC222 - Python ile Algoritma ve Programlamaya Giris - Donem Proje Odevi
Ogrenci : Taha Sezer (240609065)

Ana calistirma dosyasi (CLI)
----------------------------
Tum modulleri sirayla calistirir:
  1. Veritabanina salt-okunur baglanti (SQLite / PostgreSQL / MySQL)
  2. Metadata ve kolon profili cikarma (m2_metadata)
  3. Kolon karsilastirma (m3_comparison)
  4. Olasi ve bilesik iliskileri kesfetme (m4_discovery)
  5. Iliski turu ve guven skoru hesaplama (m5_scoring)
  6. ERD + NetworkX graf analizi ve SQL DDL/JOIN uretimi (m6_erd, m6_graph_sql)
  7. Tablo, CSV ve cok sayfali Excel raporlari olusturma (m7_reporting)

Ornekler:
    python main.py
    python main.py --db data/test_veritabani.db --out cikti
    python main.py --db postgresql://user:pass@localhost:5432/mydb --schema public
    python main.py --db mysql://user:pass@localhost:3306/mydb --join-from Cities --join-to Shipments
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from iliski_kesfi.m1_connection import (DatabaseConnectionError, close_session,
                                        open_database)
from iliski_kesfi.m2_metadata import extract_metadata
from iliski_kesfi.m4_discovery import discover_relationships
from iliski_kesfi.m6_erd import export_all_diagrams
from iliski_kesfi.m6_graph_sql import analyze_graph, generate_join_sql
from iliski_kesfi.m7_reporting import export_reports, print_console_report


def run_pipeline(db_target: str | Path, out_dir: str | Path,
                 max_rows: int | None = None, schema: str | None = None,
                 join_pair: tuple[str, str] | None = None,
                 quiet: bool = False) -> dict:
    """Tum analiz, graf, gorsellestirme ve raporlama hattini calistirir."""
    session = open_database(db_target, schema=schema)
    try:
        meta = extract_metadata(session, db_path=session.display_name,
                                max_rows=max_rows, schema=schema)
    finally:
        close_session(session)

    result = discover_relationships(meta)
    graph = analyze_graph(meta, result.relationships)
    diagrams = export_all_diagrams(meta, result.relationships, result.evaluations, out_dir)
    reports = export_reports(meta, result, out_dir, graph=graph, join_pair=join_pair)

    if not quiet:
        print_console_report(meta, result, graph=graph)
        if join_pair:
            print(f"\nOzel JOIN Sorgusu ({join_pair[0]} -> {join_pair[1]}):")
            print(generate_join_sql(graph, join_pair[0], join_pair[1], dialect=meta.dialect))
        print("\nOlusturulan dosyalar:")
        for key, path in {**reports, **diagrams}.items():
            print(f"  - {key:17s}: {path}")

    return {
        "metadata": meta,
        "result": result,
        "graph": graph,
        "diagrams": diagrams,
        "reports": reports,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    base = Path(__file__).parent
    parser = argparse.ArgumentParser(
        description="Coklu veritabani iliski kesfi, NetworkX graf analizi ve ERD araci"
    )
    parser.add_argument(
        "--db",
        default=str(base / "data" / "test_veritabani.db"),
        help="SQLite dosya yolu veya PostgreSQL/MySQL URL'si (orn. postgresql://user:pass@host/db)",
    )
    parser.add_argument(
        "--schema",
        default=None,
        help="PostgreSQL / MySQL icin hedef sema adi (varsayilan: PostgreSQL icin public)",
    )
    parser.add_argument(
        "--out",
        default=str(base / "cikti"),
        help="Diyagram ve raporlarin kaydedilecegi klasor (varsayilan: cikti)",
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=None,
        help="Cok buyuk tablolar icin tablo basina en fazla okunacak satir sayisi",
    )
    parser.add_argument("--join-from", default=None, help="Ozel JOIN yolu icin baslangic tablosu")
    parser.add_argument("--join-to", default=None, help="Ozel JOIN yolu icin hedef tablo")
    parser.add_argument("--quiet", action="store_true", help="Konsol ciktisini gizle")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    join_pair = (args.join_from, args.join_to) if (args.join_from and args.join_to) else None
    try:
        run_pipeline(args.db, args.out, max_rows=args.max_rows, schema=args.schema,
                     join_pair=join_pair, quiet=args.quiet)
        return 0
    except DatabaseConnectionError as exc:
        print(f"HATA (Baglanti): {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"HATA (Beklenmeyen): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
