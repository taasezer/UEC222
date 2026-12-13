"""
MODUL 6B - NetworkX Graf Analizi ve Otomatik SQL Uretici
========================================================
Odevin 11. sayfasinda onerilen NetworkX kutuphanesini kullanarak tablo agini
algoritmik olarak analiz eder:

* Hub (en merkezi) tablolar, kok/yaprak/izole tablolar, donguler ve kumeler
* Iki tablo arasindaki en kisa JOIN yolu (shortest path)
* Kesfedilen iliskiler icin otomatik ``ALTER TABLE ... ADD FOREIGN KEY`` DDL
  ve yetim (orphan) kayit temizleme uyarilari
* Iki tablo arasinda otomatik cok-tablolu ``SELECT ... JOIN ...`` sorgusu
"""

from __future__ import annotations

from dataclasses import dataclass, field

import networkx as nx
import pandas as pd

from .m1_connection import quote_identifier
from .m2_metadata import DatabaseMetadata
from .m4_discovery import Relationship


@dataclass
class GraphAnalysis:
    directed: nx.DiGraph
    undirected: nx.Graph
    node_metrics: list[dict]
    hub_tables: list[str]
    isolated_tables: list[str]
    self_references: list[str]
    cycles: list[list[str]]
    component_count: int
    longest_join_pair: tuple[str, str] | None = None
    longest_join_hops: int = 0


def analyze_graph(meta: DatabaseMetadata, relationships: list[Relationship]) -> GraphAnalysis:
    """Tablo iliskileri uzerinde NetworkX merkezilik, kume ve yol analizi yapar."""
    G = nx.DiGraph()
    U = nx.Graph()
    for tname, t in meta.tables.items():
        G.add_node(tname, row_count=t.row_count)
        U.add_node(tname, row_count=t.row_count)

    self_refs: list[str] = []
    for r in relationships:
        if not r.drawable:
            continue
        if r.parent_table == r.child_table:
            self_refs.append(f"{r.parent_ref} -> {r.child_ref}")
            continue
        # Ayni iki tablo arasinda birden fazla kenar varsa listeye ekle
        if G.has_edge(r.parent_table, r.child_table):
            G[r.parent_table][r.child_table]["rels"].append(r)
        else:
            G.add_edge(r.parent_table, r.child_table, rel=r, rels=[r])
            U.add_edge(r.parent_table, r.child_table, rel=r)

    deg_cent = nx.degree_centrality(U) if len(U) > 1 else {n: 0.0 for n in U}
    bet_cent = nx.betweenness_centrality(U) if len(U) > 2 else {n: 0.0 for n in U}

    comp_map: dict[str, int] = {}
    components = list(nx.connected_components(U))
    for cid, comp in enumerate(sorted(components, key=len, reverse=True), start=1):
        for n in comp:
            comp_map[n] = cid

    metrics = []
    isolated = []
    for tname in sorted(meta.tables):
        in_d = G.in_degree(tname)
        out_d = G.out_degree(tname)
        tot = U.degree(tname)
        if tot == 0:
            role = "İzole tablo"
            isolated.append(tname)
        elif in_d == 0:
            role = "Kök tablo (Referans)"
        elif out_d == 0:
            role = "Yaprak tablo (Detay)"
        else:
            role = "Köprü / Merkez tablo"

        metrics.append({
            "Tablo": tname,
            "Kayıt sayısı": meta.tables[tname].row_count,
            "Üst tablo sayısı (In)": in_d,
            "Alt tablo sayısı (Out)": out_d,
            "Toplam bağlantı": tot,
            "Derece merkeziliği": round(deg_cent.get(tname, 0.0), 3),
            "Arasındalık (Betweenness)": round(bet_cent.get(tname, 0.0), 3),
            "Küme No": comp_map.get(tname, 0),
            "Graf rolü": role,
        })

    metrics.sort(key=lambda m: (-m["Toplam bağlantı"], -m["Arasındalık (Betweenness)"], m["Tablo"]))
    hub_tables = [m["Tablo"] for m in metrics if m["Toplam bağlantı"] > 0][:3]
    cycles = [c for c in nx.simple_cycles(G) if len(c) > 1]

    # En uzun en-kisa JOIN yolunu bul (ornek sorgu uretimi icin)
    best_pair, best_len = None, 0
    for comp in components:
        if len(comp) < 2:
            continue
        lengths = dict(nx.all_pairs_shortest_path_length(U.subgraph(comp)))
        for src, targets in lengths.items():
            for dst, dist in targets.items():
                if dist > best_len:
                    best_len = dist
                    best_pair = (src, dst)

    return GraphAnalysis(
        directed=G,
        undirected=U,
        node_metrics=metrics,
        hub_tables=hub_tables,
        isolated_tables=isolated,
        self_references=self_refs,
        cycles=cycles,
        component_count=len(components),
        longest_join_pair=best_pair,
        longest_join_hops=best_len,
    )


def graph_metrics_to_dataframe(analysis: GraphAnalysis) -> pd.DataFrame:
    return pd.DataFrame(analysis.node_metrics)


def find_join_path(analysis: GraphAnalysis, source_table: str, target_table: str) -> list[dict] | None:
    """Iki tablo arasindaki en kisa iliski zincirini dondurur."""
    if source_table not in analysis.undirected or target_table not in analysis.undirected:
        return None
    if source_table == target_table:
        return []
    try:
        nodes = nx.shortest_path(analysis.undirected, source_table, target_table)
    except nx.NetworkXNoPath:
        return None

    hops = []
    for u, v in zip(nodes, nodes[1:]):
        rel: Relationship = analysis.undirected[u][v]["rel"]
        if rel.parent_table == u:
            left_cols, right_cols = rel.parent_columns, rel.child_columns
        else:
            left_cols, right_cols = rel.child_columns, rel.parent_columns
        hops.append({
            "left_table": u,
            "left_columns": left_cols,
            "right_table": v,
            "right_columns": right_cols,
            "relationship": rel,
        })
    return hops


def generate_join_sql(analysis: GraphAnalysis, source_table: str, target_table: str,
                      dialect: str = "sqlite") -> str:
    """Verilen iki tablo icin en kisa yolu kullanarak calistirilabilir JOIN sorgusu uretir."""
    hops = find_join_path(analysis, source_table, target_table)
    if hops is None:
        return f"-- {source_table} ile {target_table} arasinda baglanti yolu bulunamadi."
    if not hops:
        q = quote_identifier(source_table, dialect)
        return f"SELECT * FROM {q} LIMIT 50;"

    lines = [
        f"-- En kisa JOIN yolu ({len(hops)} adim): "
        + " -> ".join([hops[0]["left_table"]] + [h["right_table"] for h in hops]),
        "SELECT *",
        f"FROM {quote_identifier(hops[0]['left_table'], dialect)}",
    ]
    for h in hops:
        lt = quote_identifier(h["left_table"], dialect)
        rt = quote_identifier(h["right_table"], dialect)
        conds = [
            f"{lt}.{quote_identifier(lc, dialect)} = {rt}.{quote_identifier(rc, dialect)}"
            for lc, rc in zip(h["left_columns"], h["right_columns"])
        ]
        tag = "tanımlı FK" if h["relationship"].defined else f"keşfedilen %{h['relationship'].confidence:.0f}"
        lines.append(f"INNER JOIN {rt} ON {' AND '.join(conds)}  -- {h['relationship'].relationship} ({tag})")
    lines.append("LIMIT 50;")
    return "\n".join(lines)


def generate_schema_sql(relationships: list[Relationship], analysis: GraphAnalysis,
                        dialect: str = "sqlite",
                        join_pair: tuple[str, str] | None = None) -> str:
    """Kesfedilen iliskiler icin DDL (ALTER TABLE) + yetim kayit denetimi + ornek JOIN uretir."""
    lines = [
        "-- =============================================================================",
        f"-- Otomatik Uretilen FK Onerileri ve JOIN Sorgulari (Lehce: {dialect.upper()})",
        "-- =============================================================================",
        "",
    ]
    if dialect == "sqlite":
        lines += [
            "-- NOT: SQLite mevcut tabloya dogrudan ALTER TABLE ... ADD FOREIGN KEY desteklemez;",
            "-- asagidaki standart SQL ifadeleri PostgreSQL/MySQL icin hazirdir ve SQLite'ta",
            "-- yeni tablo olusturma (CREATE TABLE) tasariminda referans olarak kullanilabilir.",
            "",
        ]

    discovered = [r for r in relationships if r.drawable and not r.defined]
    if not discovered:
        lines.append("-- Kesfedilmis ek iliski bulunamadi.")
    for r in discovered:
        ct = quote_identifier(r.child_table, dialect)
        pt = quote_identifier(r.parent_table, dialect)
        ccols = ", ".join(quote_identifier(c, dialect) for c in r.child_columns)
        pcols = ", ".join(quote_identifier(p, dialect) for p in r.parent_columns)
        fk_name = quote_identifier(f"fk_{r.child_table}_{'_'.join(r.child_columns)}".lower(), dialect)

        lines.append(f"-- [{r.certainty} | Tür: {r.relationship} | Güven: %{r.confidence:.1f}]")
        if r.orphan_count > 0:
            lines.append(
                f"-- UYARI: {r.child_ref} icinde ana tabloda olmayan {r.orphan_count} yetim deger var! "
                f"Ornek: {r.orphan_samples[:5]}"
            )
            if len(r.child_columns) == 1:
                cc = quote_identifier(r.child_columns[0], dialect)
                pc = quote_identifier(r.parent_columns[0], dialect)
                lines.append(
                    f"-- Yetim kayitlari gormek icin: "
                    f"SELECT * FROM {ct} WHERE {cc} IS NOT NULL AND {cc} NOT IN (SELECT {pc} FROM {pt});"
                )
        lines.append(f"ALTER TABLE {ct} ADD CONSTRAINT {fk_name} FOREIGN KEY ({ccols}) REFERENCES {pt} ({pcols});")
        lines.append("")

    pair = join_pair or analysis.longest_join_pair
    if pair:
        lines += [
            "-- =============================================================================",
            "-- NetworkX ile Bulunan En Uzun Cok-Tablolu JOIN Ornegi",
            "-- =============================================================================",
            generate_join_sql(analysis, pair[0], pair[1], dialect=dialect),
            "",
        ]
    return "\n".join(lines)
