"""
MODUL 7 - Raporlama
===================
Tespit edilen iliskileri odevde istenen tablo formatinda konsola yazdirir,
CSV ve cok sayfali Excel (.xlsx) dosyalarina aktarir.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .m2_metadata import (DatabaseMetadata, metadata_to_dataframe,
                          tables_to_dataframe)
from .m4_discovery import DiscoveryResult, Relationship
from .m6_graph_sql import (GraphAnalysis, generate_schema_sql,
                           graph_metrics_to_dataframe)


def relationships_to_dataframe(relationships: list[Relationship]) -> pd.DataFrame:
    """Iliski listesini odevdeki tablo formatinda DataFrame'e cevirir."""
    rows = []
    for r in relationships:
        rows.append({
            "Kaynak tablo": r.parent_table,
            "Kaynak kolon": ", ".join(r.parent_columns),
            "Hedef tablo": r.child_table,
            "Hedef kolon": ", ".join(r.child_columns),
            "İlişki": r.relationship,
            "Güven": f"%{r.confidence:.1f}",
            "Güven (sayı)": r.confidence,
            "Eşleşme (%)": "-" if r.match_rate is None else f"%{r.match_rate * 100:.1f}",
            "Kapsama (%)": "-" if r.coverage is None else f"%{r.coverage * 100:.1f}",
            "Jaccard (%)": f"%{r.jaccard * 100:.1f}",
            "Ortak değer": r.common_count,
            "Yetim değer": r.orphan_count,
            "Durum": "Tanımlı (FK)" if r.defined else "Keşfedilen",
            "Sınıflandırma": r.certainty,
            "Karar": r.decision,
            "Açıklama": r.explanation(),
        })
    return pd.DataFrame(rows)


def orphans_to_dataframe(relationships: list[Relationship]) -> pd.DataFrame:
    """Yetim (orphan) deger iceren iliskileri listeler."""
    rows = []
    for r in relationships:
        if r.orphan_count > 0:
            rows.append({
                "Kaynak tablo": r.parent_table,
                "Kaynak kolon": ", ".join(r.parent_columns),
                "Hedef tablo": r.child_table,
                "Hedef kolon": ", ".join(r.child_columns),
                "Yetim benzersiz değer": r.orphan_count,
                "Örnek yetim değerler": ", ".join(map(str, r.orphan_samples)),
            })
    return pd.DataFrame(rows)


def print_console_report(meta: DatabaseMetadata, result: DiscoveryResult,
                         graph: GraphAnalysis | None = None) -> None:
    """Analiz sonuclarini duzenli tablo olarak terminale yazdirir."""
    print("=" * 78)
    print(f"VERITABANI ILISKI KESFI RAPORU  ({Path(meta.path).name or meta.path} | {meta.dialect.upper()})")
    print("=" * 78)
    print(f"Tablo sayisi: {len(meta.tables)} | Toplam kolon: {result.stats.get('Toplam kolon')} "
          f"| Anahtar adayi: {result.stats.get('Anahtar adayı kolon')}")
    print(f"Olasi cift: {result.stats.get('Olası kolon çifti')} "
          f"-> On eleme sonrasi karsilastirilan: {result.stats.get('Karşılaştırılan çift')} "
          f"(Eleme: %{result.stats.get('Ön eleme oranı (%)', 0):.1f})")

    if meta.warnings:
        print("\nUyarilar:")
        for w in meta.warnings:
            print(f"  * {w}")

    df = relationships_to_dataframe(result.relationships)
    if df.empty:
        print("\nHic iliski tespit edilmedi.")
        return

    cols = ["Kaynak tablo", "Kaynak kolon", "Hedef tablo", "Hedef kolon",
            "İlişki", "Güven", "Eşleşme (%)", "Yetim değer", "Sınıflandırma"]
    print("\nTespit Edilen Iliskiler:")
    print(df[cols].to_string(index=False))

    if graph is not None:
        print("\nNetworkX Graf Analizi Ozeti:")
        print(f"  * Merkez (hub) tablolar : {', '.join(graph.hub_tables) or '-'}")
        print(f"  * Izole tablolar        : {', '.join(graph.isolated_tables) or '-'}")
        print(f"  * Kendine referanslar   : {', '.join(graph.self_references) or '-'}")
        if graph.longest_join_pair:
            print(f"  * En uzun JOIN yolu     : {graph.longest_join_pair[0]} <-> "
                  f"{graph.longest_join_pair[1]} ({graph.longest_join_hops} adim)")


def _style_worksheet(ws) -> None:
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
    ws.freeze_panes = "A2"

    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col_letter].width = min(48, max(12, max_len + 3))


def export_reports(meta: DatabaseMetadata, result: DiscoveryResult,
                   out_dir: str | Path, graph: GraphAnalysis | None = None,
                   join_pair: tuple[str, str] | None = None) -> dict[str, Path]:
    """CSV, SQL DDL/JOIN ve cok sayfali Excel raporlarini uretir."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    df_rel = relationships_to_dataframe(result.relationships)
    df_all = relationships_to_dataframe(result.evaluations)
    df_tables = tables_to_dataframe(meta)
    df_cols = metadata_to_dataframe(meta)
    df_orphans = orphans_to_dataframe(result.relationships)

    stats_rows = [{"Metrik": "Veritabanı motoru", "Değer": meta.dialect},
                  {"Metrik": "Metadata okuma süresi (sn)", "Değer": str(meta.extract_seconds)}]
    stats_rows += [{"Metrik": k, "Değer": str(v)} for k, v in result.stats.items()
                   if not isinstance(v, dict)]
    for k, v in result.stats.get("Atlanan çiftler", {}).items():
        stats_rows.append({"Metrik": f"Atlanan çift – {k}", "Değer": str(v)})
    for w in meta.warnings:
        stats_rows.append({"Metrik": "Uyarı", "Değer": w})
    df_stats = pd.DataFrame(stats_rows)

    csv_path = out / "iliski_raporu.csv"
    df_rel.to_csv(csv_path, index=False, encoding="utf-8-sig")

    cols_csv_path = out / "kolon_profilleri.csv"
    df_cols.to_csv(cols_csv_path, index=False, encoding="utf-8-sig")

    outputs = {"csv": csv_path, "columns_csv": cols_csv_path}

    if graph is not None:
        sql_path = out / "onerilen_fk_ve_join.sql"
        sql_path.write_text(
            generate_schema_sql(result.relationships, graph, dialect=meta.dialect, join_pair=join_pair),
            encoding="utf-8",
        )
        outputs["sql"] = sql_path

    xlsx_path = out / "analiz_raporu.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df_rel.to_excel(writer, sheet_name="Iliskiler", index=False)
        df_tables.to_excel(writer, sheet_name="Tablolar", index=False)
        df_cols.to_excel(writer, sheet_name="Kolon_Profilleri", index=False)
        if graph is not None:
            graph_metrics_to_dataframe(graph).to_excel(writer, sheet_name="Graf_Analizi", index=False)
        if not df_orphans.empty:
            df_orphans.to_excel(writer, sheet_name="Yetim_Kayitlar", index=False)
        df_all.to_excel(writer, sheet_name="Tum_Degerlendirmeler", index=False)
        df_stats.to_excel(writer, sheet_name="Istatistikler", index=False)

        for sheet_name in writer.sheets:
            _style_worksheet(writer.sheets[sheet_name])

    outputs["xlsx"] = xlsx_path
    return outputs
