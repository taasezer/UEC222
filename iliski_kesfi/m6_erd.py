"""
MODUL 6 - ERD olusturma (Gorsellestirme)
========================================
Tespit edilen tablo iliskilerini asagidaki kurallara uygun olarak gorsellestirir:

1. Her tablo ayri bir kutu (dugum) olarak gosterilir.
2. Kutularin icinde tablo ismi, kolonlar (PK/FK isaretleriyle) ve veri tipleri yer alir.
3. Iliskili tablolar cizgilerle (baglanti) birbirine baglanir.
4. Cizgilerin uzerinde 1:1 veya 1:N bilgisi, iliskili kolonlar ve guven skoru bulunur.
5. Veritabaninda tanimli iliskiler (duz mavi cizgi) ile veri analizi sonucunda
   kesfedilen olasi iliskiler (kesikli yesil cizgi) gorsel olarak ayirt edilir.
6. SVG, PNG, HTML (interaktif ERD + PyVis), Graphviz (.dot) ve Mermaid (.mmd)
   formatlarinda disari aktarilir.
"""

from __future__ import annotations

import html
import json
import math
import shutil
from collections import defaultdict, deque
from pathlib import Path

from graphviz import Digraph
from PIL import Image, ImageDraw, ImageFont
from pyvis.network import Network

from .m2_metadata import DatabaseMetadata, TableInfo
from .m4_discovery import Relationship
from .m6_graph_sql import analyze_graph, generate_schema_sql

# Renk paleti
COLOR_BG = "#f8fafc"
COLOR_BOX_BG = "#ffffff"
COLOR_BOX_BORDER = "#334155"
COLOR_HEADER_BG = "#1e3a5f"
COLOR_HEADER_TEXT = "#ffffff"
COLOR_ROW_ALT = "#f1f5f9"
COLOR_TEXT = "#0f172a"
COLOR_MUTED = "#64748b"
COLOR_PK_BG = "#fef3c7"
COLOR_PK_FG = "#92400e"
COLOR_FK_BG = "#dbeafe"
COLOR_FK_FG = "#1e40af"
COLOR_DEFINED = "#1d4ed8"      # Tanimli FK -> duz mavi cizgi
COLOR_DISCOVERED = "#0f766e"   # Kesfedilen iliski -> kesikli yesil cizgi


def _fk_column_set(meta: DatabaseMetadata) -> set[tuple[str, str]]:
    """Tanimli FK olan (tablo, kolon) ciftlerini dondurur."""
    res: set[tuple[str, str]] = set()
    for fk in meta.foreign_keys:
        for col in fk.child_columns:
            res.add((fk.child_table, col))
    return res


def _discovered_fk_set(relationships: list[Relationship]) -> set[tuple[str, str]]:
    """Kesfedilmis iliskilerde cocuk (FK adayi) olan kolonlari dondurur."""
    res: set[tuple[str, str]] = set()
    for r in relationships:
        if r.drawable and not r.defined:
            for col in r.child_columns:
                res.add((r.child_table, col))
    return res


def _col_badges(table: TableInfo, col_name: str, is_pk: bool,
                fk_set: set, disc_fk_set: set) -> list[str]:
    badges = []
    if is_pk:
        badges.append("PK")
    if (table.name, col_name) in fk_set:
        badges.append("FK")
    elif (table.name, col_name) in disc_fk_set:
        badges.append("FK?")
    return badges


# --------------------------------------------------------------------------- #
# 1. Graphviz (.dot) ve sistemde dot.exe varsa SVG/PNG
# --------------------------------------------------------------------------- #
def build_graphviz_erd(meta: DatabaseMetadata, relationships: list[Relationship]) -> Digraph:
    """Graphviz Digraph nesnesi olusturur."""
    fk_set = _fk_column_set(meta)
    disc_set = _discovered_fk_set(relationships)

    dot = Digraph("Database_ERD", format="svg")
    dot.attr(rankdir="LR", splines="polyline", nodesep="0.55", ranksep="0.9",
             bgcolor=COLOR_BG, fontname="Segoe UI")
    dot.attr("node", shape="plain", fontname="Segoe UI", fontsize="10")
    dot.attr("edge", fontname="Segoe UI", fontsize="9")

    for tname, table in meta.tables.items():
        rows_html = [
            f'<TR><TD COLSPAN="3" BGCOLOR="{COLOR_HEADER_BG}" ALIGN="LEFT">'
            f'<FONT COLOR="{COLOR_HEADER_TEXT}"><B>{html.escape(tname)}</B> '
            f'({table.row_count} kayıt)</FONT></TD></TR>'
        ]
        for col in table.columns:
            badges = _col_badges(table, col.name, col.is_pk, fk_set, disc_set)
            badge_str = ",".join(badges)
            dtype = col.declared_type or col.affinity
            rows_html.append(
                f'<TR>'
                f'<TD ALIGN="LEFT"><B>{html.escape(badge_str)}</B></TD>'
                f'<TD ALIGN="LEFT">{html.escape(col.name)}</TD>'
                f'<TD ALIGN="RIGHT"><FONT COLOR="{COLOR_MUTED}">{html.escape(dtype)}</FONT></TD>'
                f'</TR>'
            )
        label = (
            f'<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="4" '
            f'COLOR="{COLOR_BOX_BORDER}" BGCOLOR="{COLOR_BOX_BG}">'
            + "".join(rows_html)
            + "</TABLE>>"
        )
        dot.node(tname, label=label)

    for rel in relationships:
        if not rel.drawable:
            continue
        col_pair = f"{'+'.join(rel.parent_columns)} -> {'+'.join(rel.child_columns)}"
        match_txt = f"%{rel.match_rate * 100:.0f}" if rel.match_rate is not None else "-"
        lbl = f"{rel.relationship} | {col_pair}\\nGüven: %{rel.confidence:.0f} | Eşleşme: {match_txt}"
        if rel.defined:
            dot.edge(rel.parent_table, rel.child_table, label=lbl,
                     color=COLOR_DEFINED, fontcolor=COLOR_DEFINED,
                     style="solid", penwidth="2.0", arrowhead="crow")
        else:
            dot.edge(rel.parent_table, rel.child_table, label=lbl,
                     color=COLOR_DISCOVERED, fontcolor=COLOR_DISCOVERED,
                     style="dashed", penwidth="1.8", arrowhead="crow")
    return dot


# --------------------------------------------------------------------------- #
# 2. Yerlesim (Layout) motoru - SVG, PNG ve Interaktif HTML icin ortak
# --------------------------------------------------------------------------- #
def _compute_layout(meta: DatabaseMetadata, relationships: list[Relationship]) -> dict:
    """Tablolar icin katmanli (hierarchical) kutu koordinatlarini hesaplar."""
    drawable = [r for r in relationships if r.drawable]
    children_map: dict[str, set[str]] = defaultdict(set)
    indegree: dict[str, int] = {t: 0 for t in meta.tables}
    connected: set[str] = set()

    for r in drawable:
        if r.parent_table == r.child_table:
            connected.add(r.parent_table)
            continue
        if r.child_table not in children_map[r.parent_table]:
            children_map[r.parent_table].add(r.child_table)
            indegree[r.child_table] += 1
        connected.add(r.parent_table)
        connected.add(r.child_table)

    # Topolojik katman atama (kok tablolar solda, detay tablolar sagda)
    level: dict[str, int] = {}
    q = deque(sorted(t for t in connected if indegree[t] == 0))
    for t in q:
        level[t] = 0
    while q:
        u = q.popleft()
        for v in sorted(children_map[u]):
            level[v] = max(level.get(v, 0), level[u] + 1)
            indegree[v] -= 1
            if indegree[v] <= 0:
                q.append(v)

    for t in connected:
        level.setdefault(t, 0)

    # Baglantisiz (izole) tablolar en alt/sag ayri katmanda toplanir
    isolated = sorted(t for t in meta.tables if t not in connected)
    max_lvl = max(level.values(), default=0)

    # Katman icinde ust dugumlerin sirasina gore duzenle (capraz cizgileri azaltir)
    parents_map: dict[str, list[str]] = defaultdict(list)
    for r in drawable:
        if r.parent_table != r.child_table:
            parents_map[r.child_table].append(r.parent_table)

    layers: dict[int, list[str]] = defaultdict(list)
    for t in sorted(connected):
        layers[level[t]].append(t)
    # Barycenter siralamasi
    pos_in_layer: dict[str, float] = {}
    for lvl in sorted(layers):
        if lvl > 0:
            layers[lvl].sort(key=lambda t: (
                sum(pos_in_layer.get(p, 0.0) for p in parents_map[t]) / max(1, len(parents_map[t])),
                t,
            ))
        for idx_t, t in enumerate(layers[lvl]):
            pos_in_layer[t] = float(idx_t)

    if isolated:
        layers[max_lvl + 1] = isolated

    # Kutu boyutlari
    header_h = 34
    row_h = 22
    pad_bottom = 8
    box_w = 265
    col_gap = 215
    row_gap = 52
    margin_x = 45
    margin_y = 95

    boxes: dict[str, dict] = {}
    col_widths = {}
    for lvl, tnames in sorted(layers.items()):
        # Her tablo icin icerige gore genislik
        w_max = box_w
        for tname in tnames:
            t = meta.tables[tname]
            longest = max([len(tname) + 12] +
                          [len(c.name) + len(c.declared_type or c.affinity) + 10 for c in t.columns])
            w_max = max(w_max, min(340, 26 + longest * 7))
        col_widths[lvl] = w_max

    x_cursor = margin_x
    max_height = 0
    for lvl in sorted(layers):
        tnames = layers[lvl]
        w = col_widths[lvl]
        y_cursor = margin_y
        for tname in tnames:
            t = meta.tables[tname]
            h = header_h + max(1, len(t.columns)) * row_h + pad_bottom
            boxes[tname] = {"x": x_cursor, "y": y_cursor, "w": w, "h": h,
                            "header_h": header_h, "row_h": row_h, "level": lvl}
            y_cursor += h + row_gap
        max_height = max(max_height, y_cursor)
        x_cursor += w + col_gap

    width = max(900, x_cursor - col_gap + margin_x)
    height = max(600, max_height + 55)
    return {"boxes": boxes, "width": width, "height": height, "drawable": drawable}


def _edge_curve(src: dict, dst: dict, idx_offset: int = 0) -> tuple:
    """Iki kutu arasinda Bezier kontrol noktalari ve etiket merkezini hesaplar."""
    if src is dst:
        x1 = src["x"] + src["w"]
        y1 = src["y"] + src["header_h"] + 14
        x2, y2 = x1, y1 + 38
        return (x1, y1, x1 + 65, y1 - 20, x2 + 65, y2 + 20, x2, y2, x1 + 62, (y1 + y2) / 2)

    sx_c = src["x"] + src["w"] / 2
    dx_c = dst["x"] + dst["w"] / 2
    sy_c = src["y"] + src["h"] / 2 + idx_offset * 14
    dy_c = dst["y"] + dst["h"] / 2 + idx_offset * 14

    if abs(sx_c - dx_c) > 40:
        if sx_c < dx_c:
            x1, y1, x2, y2 = src["x"] + src["w"], sy_c, dst["x"], dy_c
        else:
            x1, y1, x2, y2 = src["x"], sy_c, dst["x"] + dst["w"], dy_c
        # Katman atlayan cizgileri ustten/alttan kavisle gecir (kutulara carpmasin)
        level_diff = abs(src["level"] - dst["level"])
        if level_diff > 1:
            arc = -95 if (src["y"] + dst["y"]) / 2 < 260 else 95
            cx1, cy1 = x1 + (x2 - x1) * 0.30, y1 + arc
            cx2, cy2 = x1 + (x2 - x1) * 0.70, y2 + arc
            mx = (x1 + x2) / 2
            my = 0.125 * y1 + 0.375 * cy1 + 0.375 * cy2 + 0.125 * y2
            return (x1, y1, cx1, cy1, cx2, cy2, x2, y2, mx, my)
        dx = (x2 - x1) * 0.45
        return (x1, y1, x1 + dx, y1, x2 - dx, y2, x2, y2, (x1 + x2) / 2, (y1 + y2) / 2 + (idx_offset * 24 - 4))

    # Ayni sutun icindeki dikey baglanti
    if src["y"] < dst["y"]:
        x1, y1, x2, y2 = sx_c, src["y"] + src["h"], dx_c, dst["y"]
    else:
        x1, y1, x2, y2 = sx_c, src["y"], dx_c, dst["y"] + dst["h"]
    return (x1, y1, x1, (y1 + y2) / 2, x2, (y1 + y2) / 2, x2, y2, (x1 + x2) / 2, (y1 + y2) / 2)


# --------------------------------------------------------------------------- #
# 3. Bagimsiz SVG ciktisi (harici dot.exe gerektirmez)
# --------------------------------------------------------------------------- #
def render_svg(meta: DatabaseMetadata, relationships: list[Relationship], out_path: Path) -> Path:
    """Temiz, okunakli bir ERD SVG dosyasi uretir."""
    layout = _compute_layout(meta, relationships)
    boxes = layout["boxes"]
    width, height = layout["width"], layout["height"]
    drawable = layout["drawable"]
    fk_set = _fk_column_set(meta)
    disc_set = _discovered_fk_set(relationships)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Arial, sans-serif">',
        '<defs>',
        f'  <marker id="arrow-def" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">'
        f'<polygon points="0 0, 10 3.5, 0 7" fill="{COLOR_DEFINED}"/></marker>',
        f'  <marker id="arrow-disc" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">'
        f'<polygon points="0 0, 10 3.5, 0 7" fill="{COLOR_DISCOVERED}"/></marker>',
        '  <filter id="shadow" x="-3%" y="-3%" width="108%" height="108%">'
        '<feDropShadow dx="0" dy="2" stdDeviation="2.5" flood-color="#0f172a" flood-opacity="0.10"/></filter>',
        '</defs>',
        f'<rect width="{width}" height="{height}" fill="{COLOR_BG}"/>',
        # Baslik + Lejant
        f'<text x="45" y="34" font-size="18" font-weight="700" fill="{COLOR_TEXT}">'
        f'Veritabanı İlişki Diyagramı (ERD) — {html.escape(Path(meta.path).name or "SQLite")}</text>',
        f'<text x="45" y="54" font-size="12" fill="{COLOR_MUTED}">'
        f'Tablo: {len(meta.tables)} | Gösterilen İlişki (1:1 / 1:N): {len(drawable)}</text>',
        # Lejant
        f'<line x1="{width - 420}" y1="30" x2="{width - 375}" y2="30" stroke="{COLOR_DEFINED}" stroke-width="2.5"/>',
        f'<text x="{width - 368}" y="34" font-size="12" fill="{COLOR_TEXT}">Tanımlı FK (Kesin)</text>',
        f'<line x1="{width - 230}" y1="30" x2="{width - 185}" y2="30" stroke="{COLOR_DISCOVERED}" '
        f'stroke-width="2.5" stroke-dasharray="6,4"/>',
        f'<text x="{width - 178}" y="34" font-size="12" fill="{COLOR_TEXT}">Keşfedilen İlişki (Olası)</text>',
    ]

    # Once kenarlar (kutularin altinda kalmamasi icin etiketler kutularla birlikte ayri katmanda)
    edge_labels = []
    pair_count: dict[tuple[str, str], int] = defaultdict(int)
    for rel in drawable:
        src, dst = boxes[rel.parent_table], boxes[rel.child_table]
        pair_key = tuple(sorted((rel.parent_table, rel.child_table)))
        idx = pair_count[pair_key]
        pair_count[pair_key] += 1
        x1, y1, cx1, cy1, cx2, cy2, x2, y2, mx, my = _edge_curve(src, dst, idx)
        color = COLOR_DEFINED if rel.defined else COLOR_DISCOVERED
        dash = "" if rel.defined else ' stroke-dasharray="7,4"'
        marker = "url(#arrow-def)" if rel.defined else "url(#arrow-disc)"
        path_d = f"M {x1:.1f} {y1:.1f} C {cx1:.1f} {cy1:.1f}, {cx2:.1f} {cy2:.1f}, {x2:.1f} {y2:.1f}"

        lines.append(
            f'<path d="{path_d}" fill="none" stroke="{color}" stroke-width="2.0"{dash} marker-end="{marker}"/>'
        )
        col_txt = f"{'+'.join(rel.parent_columns)}→{'+'.join(rel.child_columns)}"
        edge_labels.append((mx, my, f"{rel.relationship} | %{rel.confidence:.0f}", col_txt, color))

    # Tablo kutulari
    for tname, b in boxes.items():
        table = meta.tables[tname]
        x, y, w, h, hh, rh = b["x"], b["y"], b["w"], b["h"], b["header_h"], b["row_h"]
        lines.append(f'<g filter="url(#shadow)">')
        lines.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" ry="7" '
            f'fill="{COLOR_BOX_BG}" stroke="{COLOR_BOX_BORDER}" stroke-width="1.3"/>'
        )
        lines.append(
            f'<path d="M {x} {y + hh} L {x} {y + 7} Q {x} {y} {x + 7} {y} '
            f'L {x + w - 7} {y} Q {x + w} {y} {x + w} {y + 7} L {x + w} {y + hh} Z" '
            f'fill="{COLOR_HEADER_BG}"/>'
        )
        lines.append(
            f'<text x="{x + 11}" y="{y + 22}" font-size="13" font-weight="700" fill="{COLOR_HEADER_TEXT}">'
            f'{html.escape(tname)}</text>'
        )
        lines.append(
            f'<text x="{x + w - 10}" y="{y + 21}" font-size="10.5" text-anchor="end" fill="#cbd5e1">'
            f'{table.row_count} kayıt</text>'
        )
        for i, col in enumerate(table.columns):
            ry = y + hh + i * rh
            if i % 2 == 1:
                lines.append(f'<rect x="{x + 1}" y="{ry}" width="{w - 2}" height="{rh}" fill="{COLOR_ROW_ALT}"/>')
            badges = _col_badges(table, col.name, col.is_pk, fk_set, disc_set)
            badge_x = x + 10
            if badges:
                btxt = "/".join(badges)
                is_pk_b = "PK" in badges
                bg = COLOR_PK_BG if is_pk_b else COLOR_FK_BG
                fg = COLOR_PK_FG if is_pk_b else COLOR_FK_FG
                bw = 10 + len(btxt) * 6.5
                lines.append(f'<rect x="{badge_x}" y="{ry + 4}" width="{bw:.0f}" height="14" rx="3" fill="{bg}"/>')
                lines.append(
                    f'<text x="{badge_x + bw / 2:.1f}" y="{ry + 14.5}" font-size="9.5" '
                    f'font-weight="700" text-anchor="middle" fill="{fg}">{btxt}</text>'
                )
                name_x = badge_x + bw + 6
            else:
                name_x = badge_x
            dtype = col.declared_type or col.affinity
            lines.append(
                f'<text x="{name_x:.1f}" y="{ry + 15}" font-size="11.5" fill="{COLOR_TEXT}">'
                f'{html.escape(col.name)}</text>'
            )
            lines.append(
                f'<text x="{x + w - 10}" y="{ry + 15}" font-size="10.5" text-anchor="end" fill="{COLOR_MUTED}">'
                f'{html.escape(dtype)}</text>'
            )
        lines.append('</g>')

    # Iliski etiketleri (iki satirli okunakli kutu)
    for mx, my, l1, l2, color in edge_labels:
        pw = max(84, max(len(l1), len(l2)) * 5.8 + 16)
        lines.append(
            f'<rect x="{mx - pw / 2:.1f}" y="{my - 15:.1f}" width="{pw:.1f}" height="29" rx="6" '
            f'fill="#ffffff" stroke="{color}" stroke-width="1.1" fill-opacity="0.96"/>'
        )
        lines.append(
            f'<text x="{mx:.1f}" y="{my - 3:.1f}" font-size="10" font-weight="700" '
            f'text-anchor="middle" fill="{color}">{html.escape(l1)}</text>'
        )
        lines.append(
            f'<text x="{mx:.1f}" y="{my + 9:.1f}" font-size="9.5" '
            f'text-anchor="middle" fill="{COLOR_MUTED}">{html.escape(l2)}</text>'
        )

    lines.append("</svg>")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


# --------------------------------------------------------------------------- #
# 4. PNG ciktisi (Pillow ile yuksek cozunurluklu)
# --------------------------------------------------------------------------- #
def _load_font(size: int, bold: bool = False):
    candidates = (
        ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"]
        if bold else
        ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"]
    )
    for p in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                pass
    return ImageFont.load_default()


def render_png(meta: DatabaseMetadata, relationships: list[Relationship], out_path: Path) -> Path:
    """Pillow ile yuksek cozunurluklu (2x) ERD PNG dosyasi uretir."""
    scale = 2
    layout = _compute_layout(meta, relationships)
    boxes = layout["boxes"]
    w, h = int(layout["width"] * scale), int(layout["height"] * scale)
    drawable = layout["drawable"]
    fk_set = _fk_column_set(meta)
    disc_set = _discovered_fk_set(relationships)

    img = Image.new("RGB", (w, h), COLOR_BG)
    draw = ImageDraw.Draw(img)

    f_title = _load_font(18 * scale, bold=True)
    f_sub = _load_font(12 * scale)
    f_head = _load_font(13 * scale, bold=True)
    f_col = _load_font(11 * scale)
    f_badge = _load_font(9 * scale, bold=True)
    f_edge = _load_font(10 * scale, bold=True)

    draw.text((45 * scale, 20 * scale),
              f"Veritabanı İlişki Diyagramı (ERD) — {Path(meta.path).name or 'SQLite'}",
              fill=COLOR_TEXT, font=f_title)
    draw.text((45 * scale, 45 * scale),
              f"Tablo: {len(meta.tables)} | Gösterilen İlişki (1:1 / 1:N): {len(drawable)}",
              fill=COLOR_MUTED, font=f_sub)

    # Lejant
    lx = (layout["width"] - 420) * scale
    draw.line([(lx, 30 * scale), (lx + 45 * scale, 30 * scale)], fill=COLOR_DEFINED, width=3 * scale)
    draw.text((lx + 52 * scale, 22 * scale), "Tanımlı FK (Kesin)", fill=COLOR_TEXT, font=f_sub)
    lx2 = (layout["width"] - 230) * scale
    for dx in range(0, 45 * scale, 12 * scale):
        draw.line([(lx2 + dx, 30 * scale), (lx2 + dx + 7 * scale, 30 * scale)],
                  fill=COLOR_DISCOVERED, width=3 * scale)
    draw.text((lx2 + 52 * scale, 22 * scale), "Keşfedilen İlişki (Olası)", fill=COLOR_TEXT, font=f_sub)

    # Kenarlar
    edge_labels = []
    pair_count: dict[tuple[str, str], int] = defaultdict(int)
    for rel in drawable:
        src, dst = boxes[rel.parent_table], boxes[rel.child_table]
        pk = tuple(sorted((rel.parent_table, rel.child_table)))
        idx = pair_count[pk]
        pair_count[pk] += 1
        x1, y1, cx1, cy1, cx2, cy2, x2, y2, mx, my = _edge_curve(src, dst, idx)
        color = COLOR_DEFINED if rel.defined else COLOR_DISCOVERED

        pts = []
        steps = 32
        for i in range(steps + 1):
            t = i / steps
            mt = 1 - t
            px = mt**3 * x1 + 3 * mt**2 * t * cx1 + 3 * mt * t**2 * cx2 + t**3 * x2
            py = mt**3 * y1 + 3 * mt**2 * t * cy1 + 3 * mt * t**2 * cy2 + t**3 * y2
            pts.append((px * scale, py * scale))

        if rel.defined:
            draw.line(pts, fill=color, width=2 * scale)
        else:
            for i in range(0, len(pts) - 1, 2):
                draw.line([pts[i], pts[i + 1]], fill=color, width=2 * scale)

        # Ok basi
        ex, ey = pts[-1]
        px0, py0 = pts[-2]
        ang = math.atan2(ey - py0, ex - px0)
        alen = 10 * scale
        a1 = (ex - alen * math.cos(ang - 0.4), ey - alen * math.sin(ang - 0.4))
        a2 = (ex - alen * math.cos(ang + 0.4), ey - alen * math.sin(ang + 0.4))
        draw.polygon([(ex, ey), a1, a2], fill=color)

        col_txt = f"{'+'.join(rel.parent_columns)}→{'+'.join(rel.child_columns)}"
        edge_labels.append((mx * scale, my * scale, f"{rel.relationship} | %{rel.confidence:.0f}", col_txt, color))

    # Kutular
    for tname, b in boxes.items():
        table = meta.tables[tname]
        x, y, bw, bh = b["x"] * scale, b["y"] * scale, b["w"] * scale, b["h"] * scale
        hh, rh = b["header_h"] * scale, b["row_h"] * scale

        draw.rounded_rectangle([x, y, x + bw, y + bh], radius=7 * scale,
                               fill=COLOR_BOX_BG, outline=COLOR_BOX_BORDER, width=2)
        draw.rounded_rectangle([x, y, x + bw, y + hh], radius=7 * scale, fill=COLOR_HEADER_BG)
        draw.rectangle([x, y + hh - 7 * scale, x + bw, y + hh], fill=COLOR_HEADER_BG)
        draw.text((x + 11 * scale, y + 8 * scale), tname, fill=COLOR_HEADER_TEXT, font=f_head)
        rc_txt = f"{table.row_count} kayıt"
        rc_w = draw.textlength(rc_txt, font=f_sub)
        draw.text((x + bw - rc_w - 10 * scale, y + 9 * scale), rc_txt, fill="#cbd5e1", font=f_sub)

        for i, col in enumerate(table.columns):
            ry = y + hh + i * rh
            if i % 2 == 1:
                draw.rectangle([x + 2, ry, x + bw - 2, ry + rh], fill=COLOR_ROW_ALT)
            badges = _col_badges(table, col.name, col.is_pk, fk_set, disc_set)
            nx = x + 10 * scale
            if badges:
                btxt = "/".join(badges)
                is_pk_b = "PK" in badges
                bw_b = draw.textlength(btxt, font=f_badge) + 10 * scale
                draw.rounded_rectangle([nx, ry + 4 * scale, nx + bw_b, ry + 18 * scale], radius=3 * scale,
                                       fill=COLOR_PK_BG if is_pk_b else COLOR_FK_BG)
                draw.text((nx + 5 * scale, ry + 5 * scale), btxt,
                          fill=COLOR_PK_FG if is_pk_b else COLOR_FK_FG, font=f_badge)
                nx += bw_b + 6 * scale
            draw.text((nx, ry + 4 * scale), col.name, fill=COLOR_TEXT, font=f_col)
            dtype = col.declared_type or col.affinity
            dw = draw.textlength(dtype, font=f_col)
            draw.text((x + bw - dw - 10 * scale, ry + 4 * scale), dtype, fill=COLOR_MUTED, font=f_col)

    # Kenar etiketleri (piksel bazli ortali iki satir)
    for mx, my, l1, l2, color in edge_labels:
        tw = max(draw.textlength(l1, font=f_edge), draw.textlength(l2, font=f_badge)) + 16 * scale
        th = 28 * scale
        draw.rounded_rectangle([mx - tw / 2, my - th / 2, mx + tw / 2, my + th / 2],
                               radius=6 * scale, fill="#ffffff", outline=color, width=2)
        draw.text((mx, my - 6 * scale), l1, fill=color, font=f_edge, anchor="mm")
        draw.text((mx, my + 7 * scale), l2, fill=COLOR_MUTED, font=f_badge, anchor="mm")

    img.save(out_path, format="PNG")
    return out_path


# --------------------------------------------------------------------------- #
# 5. Interaktif HTML ERD (Bonus: tiklanabilir tablolar + skor detaylari + surukle)
# --------------------------------------------------------------------------- #
def render_interactive_html(meta: DatabaseMetadata, relationships: list[Relationship],
                            evaluations: list[Relationship], out_path: Path) -> Path:
    """Tablolarina ve iliskilerine tiklanabilen, suruklenebilen interaktif HTML ERD."""
    layout = _compute_layout(meta, relationships)
    fk_set = _fk_column_set(meta)
    disc_set = _discovered_fk_set(relationships)

    tables_payload = {}
    for tname, table in meta.tables.items():
        b = layout["boxes"][tname]
        tables_payload[tname] = {
            "name": tname,
            "row_count": table.row_count,
            "pk": table.pk_columns,
            "fks": [f"({', '.join(fk.child_columns)}) -> {fk.parent_table}({', '.join(map(str, fk.parent_columns))})"
                    for fk in table.foreign_keys],
            "uniques": [", ".join(u) for u in table.unique_constraints],
            "box": b,
            "columns": [
                {
                    "name": c.name,
                    "type": c.declared_type or "(yok)",
                    "affinity": c.affinity,
                    "kind": c.value_kind,
                    "badges": _col_badges(table, c.name, c.is_pk, fk_set, disc_set),
                    "notnull": c.notnull,
                    "null_count": c.null_count,
                    "distinct_count": c.distinct_count,
                    "has_duplicates": c.has_duplicates,
                    "min": "" if c.min_value is None else str(c.min_value),
                    "max": "" if c.max_value is None else str(c.max_value),
                }
                for c in table.columns
            ],
        }

    rels_payload = [
        {
            "id": i,
            "parent_table": r.parent_table,
            "parent_columns": list(r.parent_columns),
            "child_table": r.child_table,
            "child_columns": list(r.child_columns),
            "relationship": r.relationship,
            "confidence": r.confidence,
            "defined": r.defined,
            "certainty": r.certainty,
            "decision": r.decision,
            "match_rate": None if r.match_rate is None else round(r.match_rate * 100, 1),
            "coverage": None if r.coverage is None else round(r.coverage * 100, 1),
            "jaccard": round(r.jaccard * 100, 1),
            "orphan_count": r.orphan_count,
            "orphan_samples": [str(x) for x in r.orphan_samples[:5]],
            "common_count": r.common_count,
            "name_similarity": round(r.name_similarity * 100, 1),
            "breakdown": r.breakdown,
            "penalties": [{"reason": p[0], "points": p[1]} for p in r.penalties],
            "explanation": r.explanation(),
        }
        for i, r in enumerate(layout["drawable"])
    ]

    graph = analyze_graph(meta, relationships)
    sql_text = generate_schema_sql(relationships, graph, dialect=meta.dialect)
    rejected_count = sum(1 for e in evaluations if e.decision == "Reddedildi")

    data_json = json.dumps({
        "db_name": Path(meta.path).name or meta.path or "SQLite",
        "dialect": meta.dialect.upper(),
        "width": layout["width"],
        "height": layout["height"],
        "tables": tables_payload,
        "relationships": rels_payload,
        "warnings": meta.warnings,
        "hub_tables": graph.hub_tables,
        "isolated_tables": graph.isolated_tables,
        "self_references": graph.self_references,
        "rejected_count": rejected_count,
        "sql_text": sql_text,
    }, ensure_ascii=False)

    html_doc = f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<title>İnteraktif Veritabanı ERD — {html.escape(Path(meta.path).name or "SQLite")}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: "Segoe UI", Arial, sans-serif; background: #f1f5f9; color: #0f172a; display: flex; flex-direction: column; height: 100vh; }}
  header {{ background: #1e3a5f; color: #fff; padding: 10px 18px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }}
  header h1 {{ margin: 0; font-size: 16px; }}
  .toolbar {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12.5px; }}
  .toolbar label {{ display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,0.12); padding: 4px 9px; border-radius: 6px; cursor: pointer; }}
  .toolbar button {{ background: #3b82f6; color: #fff; border: none; padding: 5px 11px; border-radius: 6px; cursor: pointer; font-size: 12.5px; }}
  .toolbar button:hover {{ background: #2563eb; }}
  .main {{ display: flex; flex: 1; min-height: 0; }}
  .canvas-wrap {{ flex: 1; overflow: auto; background: #f8fafc; position: relative; }}
  svg {{ display: block; }}
  .table-group {{ cursor: grab; }}
  .table-group.selected rect.box {{ stroke: #f59e0b; stroke-width: 2.6; }}
  .edge-hit {{ cursor: pointer; }}
  .edge-label {{ cursor: pointer; }}
  aside {{ width: 390px; background: #fff; border-left: 1px solid #cbd5e1; padding: 16px; overflow-y: auto; }}
  aside h2 {{ margin: 0 0 8px 0; font-size: 15px; color: #1e3a5f; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; margin-right: 4px; }}
  .b-def {{ background: #dbeafe; color: #1e40af; }}
  .b-disc {{ background: #ccfbf1; color: #0f766e; }}
  .b-pk {{ background: #fef3c7; color: #92400e; }}
  table.detail {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 10px; }}
  table.detail th, table.detail td {{ border-bottom: 1px solid #e2e8f0; padding: 5px 6px; text-align: left; }}
  table.detail th {{ background: #f8fafc; color: #475569; font-weight: 600; }}
  .kv {{ display: grid; grid-template-columns: 140px 1fr; gap: 5px 8px; font-size: 12.5px; margin: 10px 0; }}
  .kv div.k {{ color: #64748b; }}
  .bar-wrap {{ background: #e2e8f0; height: 8px; border-radius: 4px; overflow: hidden; margin-top: 3px; }}
  .bar-fill {{ height: 100%; background: #0f766e; }}
  .muted {{ color: #64748b; font-size: 12.5px; }}
  pre.sql-box {{ background: #0f172a; color: #e2e8f0; padding: 10px; border-radius: 6px; font-size: 11px; overflow-x: auto; max-height: 260px; white-space: pre-wrap; word-break: break-word; }}
  .btn-sm {{ background: #0f766e; color: #fff; border: none; padding: 4px 10px; border-radius: 5px; cursor: pointer; font-size: 11.5px; }}
  .warn-box {{ background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; padding: 8px; border-radius: 6px; font-size: 12px; margin: 8px 0; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>İnteraktif Veritabanı İlişki Diyagramı (ERD)</h1>
    <div style="font-size:12px;color:#cbd5e1">UEC222 Dönem Projesi — Taha Sezer (240609065)</div>
  </div>
  <div class="toolbar">
    <label><input type="checkbox" id="chkDefined" checked> Tanımlı FK (Düz mavi)</label>
    <label><input type="checkbox" id="chkDiscovered" checked> Keşfedilen İlişkiler (Kesikli yeşil)</label>
    <button onclick="showOverview()">Genel Özet / SQL</button>
    <button onclick="zoom(1.15)">Yakınlaştır +</button>
    <button onclick="zoom(0.87)">Uzaklaştır -</button>
    <button onclick="resetView()">Sıfırla</button>
  </div>
</header>
<div class="main">
  <div class="canvas-wrap"><svg id="erdSvg"></svg></div>
  <aside id="inspector">
    <h2>Detay Paneli</h2>
    <p class="muted">Kolon istatistiklerini görmek için diyagramda bir <b>tabloya</b>, güven skoru dökümünü görmek için bir <b>ilişki çizgisine</b> tıklayın. Tablo kutularını sürükleyerek yerlerini değiştirebilirsiniz.</p>
    <div id="summaryStats"></div>
  </aside>
</div>
<script>
const DATA = {data_json};
const svg = document.getElementById('erdSvg');
let scale = 1.0, selectedTable = null, selectedRel = null;

function esc(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function anchor(src, dst, idx) {{
  if (src === dst) {{
    const x1 = src.x + src.w, y1 = src.y + src.header_h + 14, y2 = y1 + 38;
    return [x1, y1, x1+65, y1-20, x1+65, y2+20, x1, y2, x1+62, (y1+y2)/2];
  }}
  const sxc = src.x + src.w/2, dxc = dst.x + dst.w/2;
  const syc = src.y + src.h/2 + idx*12, dyc = dst.y + dst.h/2 + idx*12;
  if (Math.abs(sxc - dxc) > 40) {{
    const x1 = sxc < dxc ? src.x+src.w : src.x, x2 = sxc < dxc ? dst.x : dst.x+dst.w;
    if (Math.abs(src.level - dst.level) > 1) {{
      const arc = (src.y + dst.y)/2 < 260 ? -95 : 95;
      const cx1 = x1 + (x2-x1)*0.30, cy1 = syc + arc, cx2 = x1 + (x2-x1)*0.70, cy2 = dyc + arc;
      const my = 0.125*syc + 0.375*cy1 + 0.375*cy2 + 0.125*dyc;
      return [x1, syc, cx1, cy1, cx2, cy2, x2, dyc, (x1+x2)/2, my];
    }}
    const dx = (x2-x1)*0.45;
    return [x1, syc, x1+dx, syc, x2-dx, dyc, x2, dyc, (x1+x2)/2, (syc+dyc)/2 + (idx*24 - 4)];
  }}
  const y1 = src.y < dst.y ? src.y+src.h : src.y, y2 = src.y < dst.y ? dst.y : dst.y+dst.h;
  return [sxc, y1, sxc, (y1+y2)/2, dxc, (y1+y2)/2, dxc, y2, (sxc+dxc)/2, (y1+y2)/2];
}}

function render() {{
  const showDef = document.getElementById('chkDefined').checked;
  const showDisc = document.getElementById('chkDiscovered').checked;
  svg.setAttribute('width', DATA.width * scale);
  svg.setAttribute('height', DATA.height * scale);
  svg.setAttribute('viewBox', `0 0 ${{DATA.width}} ${{DATA.height}}`);

  let out = `<defs>
    <marker id="ad" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto"><polygon points="0 0,10 3.5,0 7" fill="{COLOR_DEFINED}"/></marker>
    <marker id="ak" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto"><polygon points="0 0,10 3.5,0 7" fill="{COLOR_DISCOVERED}"/></marker>
  </defs>`;

  const labels = [];
  const pairCount = {{}};
  DATA.relationships.forEach(r => {{
    if (r.defined && !showDef) return;
    if (!r.defined && !showDisc) return;
    const pk = [r.parent_table, r.child_table].sort().join('|');
    const idx = pairCount[pk] || 0; pairCount[pk] = idx + 1;
    const src = DATA.tables[r.parent_table].box, dst = DATA.tables[r.child_table].box;
    const [x1,y1,cx1,cy1,cx2,cy2,x2,y2,mx,my] = anchor(src, dst, idx);
    const color = r.defined ? '{COLOR_DEFINED}' : '{COLOR_DISCOVERED}';
    const dash = r.defined ? '' : 'stroke-dasharray="7,4"';
    const marker = r.defined ? 'url(#ad)' : 'url(#ak)';
    const w = (selectedRel === r.id) ? 3.5 : 2.0;
    const d = `M ${{x1}} ${{y1}} C ${{cx1}} ${{cy1}}, ${{cx2}} ${{cy2}}, ${{x2}} ${{y2}}`;
    out += `<path d="${{d}}" fill="none" stroke="${{color}}" stroke-width="${{w}}" ${{dash}} marker-end="${{marker}}"/>`;
    out += `<path class="edge-hit" data-rel="${{r.id}}" d="${{d}}" fill="none" stroke="transparent" stroke-width="14"/>`;
    labels.push({{mx, my, l1: `${{r.relationship}} | %${{r.confidence}}`, l2: `${{r.parent_columns.join('+')}}→${{r.child_columns.join('+')}}`, color, id: r.id}});
  }});

  Object.values(DATA.tables).forEach(t => {{
    const b = t.box;
    const cls = selectedTable === t.name ? 'table-group selected' : 'table-group';
    out += `<g class="${{cls}}" data-table="${{esc(t.name)}}">`;
    out += `<rect class="box" x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="7" fill="#fff" stroke="#334155" stroke-width="1.3"/>`;
    out += `<rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.header_h}}" rx="7" fill="#1e3a5f"/>`;
    out += `<rect x="${{b.x}}" y="${{b.y+b.header_h-7}}" width="${{b.w}}" height="7" fill="#1e3a5f"/>`;
    out += `<text x="${{b.x+10}}" y="${{b.y+22}}" font-size="13" font-weight="700" fill="#fff">${{esc(t.name)}}</text>`;
    out += `<text x="${{b.x+b.w-10}}" y="${{b.y+21}}" font-size="10.5" text-anchor="end" fill="#cbd5e1">${{t.row_count}} kayıt</text>`;
    t.columns.forEach((c, i) => {{
      const ry = b.y + b.header_h + i * b.row_h;
      if (i % 2 === 1) out += `<rect x="${{b.x+1}}" y="${{ry}}" width="${{b.w-2}}" height="${{b.row_h}}" fill="#f1f5f9"/>`;
      let nx = b.x + 10;
      if (c.badges.length) {{
        const bt = c.badges.join('/');
        const isPk = c.badges.includes('PK');
        const bw = 10 + bt.length * 6.5;
        out += `<rect x="${{nx}}" y="${{ry+4}}" width="${{bw}}" height="14" rx="3" fill="${{isPk?'#fef3c7':'#dbeafe'}}"/>`;
        out += `<text x="${{nx+bw/2}}" y="${{ry+14.5}}" font-size="9.5" font-weight="700" text-anchor="middle" fill="${{isPk?'#92400e':'#1e40af'}}">${{bt}}</text>`;
        nx += bw + 6;
      }}
      out += `<text x="${{nx}}" y="${{ry+15}}" font-size="11.5" fill="#0f172a">${{esc(c.name)}}</text>`;
      out += `<text x="${{b.x+b.w-10}}" y="${{ry+15}}" font-size="10.5" text-anchor="end" fill="#64748b">${{esc(c.type)}}</text>`;
    }});
    out += `</g>`;
  }});

  labels.forEach(l => {{
    const pw = Math.max(84, Math.max(l.l1.length, l.l2.length) * 5.8 + 16);
    out += `<g class="edge-label" data-rel="${{l.id}}">`;
    out += `<rect x="${{l.mx-pw/2}}" y="${{l.my-15}}" width="${{pw}}" height="29" rx="6" fill="#fff" stroke="${{l.color}}" stroke-width="1.2"/>`;
    out += `<text x="${{l.mx}}" y="${{l.my-3}}" font-size="10" font-weight="700" text-anchor="middle" fill="${{l.color}}">${{esc(l.l1)}}</text>`;
    out += `<text x="${{l.mx}}" y="${{l.my+9}}" font-size="9.5" text-anchor="middle" fill="#64748b">${{esc(l.l2)}}</text>`;
    out += `</g>`;
  }});

  svg.innerHTML = out;
  attachEvents();
}}

function showTable(name) {{
  selectedTable = name; selectedRel = null; render();
  const t = DATA.tables[name];
  const rels = DATA.relationships.filter(r => r.parent_table === name || r.child_table === name);
  let html = `<h2>Tablo: ${{esc(t.name)}}</h2>`;
  html += `<div class="kv">
    <div class="k">Toplam kayıt</div><div><b>${{t.row_count}}</b></div>
    <div class="k">Primary Key</div><div>${{t.pk.length ? esc(t.pk.join(', ')) : '<i>yok</i>'}}</div>
    <div class="k">Tanımlı FK</div><div>${{t.fks.length ? t.fks.map(esc).join('<br>') : '<i>yok</i>'}}</div>
  </div>`;
  html += `<table class="detail"><thead><tr><th>Kolon</th><th>Tip</th><th>NULL</th><th>Benzersiz</th></tr></thead><tbody>`;
  t.columns.forEach(c => {{
    const b = c.badges.map(x => `<span class="badge ${{x==='PK'?'b-pk':'b-def'}}">${{x}}</span>`).join('');
    html += `<tr><td>${{b}}${{esc(c.name)}}</td><td>${{esc(c.type)}}</td><td>${{c.null_count}}</td><td>${{c.distinct_count}}${{c.has_duplicates?' (tekrarlı)':''}}</td></tr>`;
  }});
  html += `</tbody></table>`;
  if (rels.length) {{
    html += `<h2 style="margin-top:14px">Bağlı İlişkiler (${{rels.length}})</h2>`;
    rels.forEach(r => {{
      html += `<div style="padding:6px 8px;border:1px solid #e2e8f0;border-radius:6px;margin-bottom:6px;cursor:pointer" onclick="showRel(${{r.id}})">
        <span class="badge ${{r.defined?'b-def':'b-disc'}}">${{r.defined?'Tanımlı':'Keşfedilen'}}</span>
        <b>${{esc(r.parent_table)}}.${{esc(r.parent_columns.join('+'))}}</b> → <b>${{esc(r.child_table)}}.${{esc(r.child_columns.join('+'))}}</b>
        <div class="muted">Tür: ${{r.relationship}} | Güven: %${{r.confidence}} | Eşleşme: ${{r.match_rate ?? '-'}}%</div>
      </div>`;
    }});
  }}
  document.getElementById('inspector').innerHTML = html;
}}

function showRel(id) {{
  selectedRel = id; selectedTable = null; render();
  const r = DATA.relationships.find(x => x.id === id);
  let html = `<h2>İlişki Detayı</h2>
    <span class="badge ${{r.defined?'b-def':'b-disc'}}">${{esc(r.certainty)}}</span>
    <p><b>${{esc(r.parent_table)}}.${{esc(r.parent_columns.join('+'))}}</b> (1)<br>→ <b>${{esc(r.child_table)}}.${{esc(r.child_columns.join('+'))}}</b> (${{r.relationship==='1:1'?'1':'N'}})</p>
    <div class="kv">
      <div class="k">İlişki türü</div><div><b>${{r.relationship}}</b></div>
      <div class="k">Güven skoru</div><div><b>%${{r.confidence}}</b></div>
      <div class="k">Satır eşleşmesi</div><div>${{r.match_rate !== null ? '%'+r.match_rate : '-'}}</div>
      <div class="k">Değer kapsaması</div><div>${{r.coverage !== null ? '%'+r.coverage : '-'}}</div>
      <div class="k">Jaccard benzerliği</div><div>%${{r.jaccard}}</div>
      <div class="k">Yetim değer sayısı</div><div>${{r.orphan_count}}${{r.orphan_samples.length ? ' (ör: ' + esc(r.orphan_samples.join(', ')) + ')' : ''}}</div>
      <div class="k">Ortak değer sayısı</div><div>${{r.common_count}}</div>
      <div class="k">İsim benzerliği</div><div>%${{r.name_similarity}}</div>
    </div>
    <h2>Skor Dökümü</h2>`;
  Object.entries(r.breakdown).forEach(([k, v]) => {{
    html += `<div style="margin-bottom:6px;font-size:12px"><b>${{esc(k)}}:</b> ${{v}} puan
      <div class="bar-wrap"><div class="bar-fill" style="width:${{Math.min(100, v*2.5)}}%"></div></div></div>`;
  }});
  if (r.penalties.length) {{
    html += `<h2 style="margin-top:12px;color:#b91c1c">Yanlış Pozitif Cezaları</h2><ul>`;
    r.penalties.forEach(p => {{ html += `<li style="font-size:12px">${{esc(p.reason)}} (-${{p.points}})</li>`; }});
    html += `</ul>`;
  }}
  html += `<p class="muted" style="margin-top:10px"><b>Açıklama:</b> ${{esc(r.explanation)}}</p>`;
  document.getElementById('inspector').innerHTML = html;
}}

let drag = null;
function attachEvents() {{
  svg.querySelectorAll('.table-group').forEach(g => {{
    g.addEventListener('mousedown', e => {{
      const name = g.dataset.table;
      drag = {{ name, sx: e.clientX, sy: e.clientY, ox: DATA.tables[name].box.x, oy: DATA.tables[name].box.y, moved: false }};
    }});
  }});
  svg.querySelectorAll('[data-rel]').forEach(el => {{
    el.addEventListener('click', () => showRel(Number(el.dataset.rel)));
  }});
}}
window.addEventListener('mousemove', e => {{
  if (!drag) return;
  const dx = (e.clientX - drag.sx) / scale, dy = (e.clientY - drag.sy) / scale;
  if (Math.abs(dx) > 3 || Math.abs(dy) > 3) drag.moved = true;
  DATA.tables[drag.name].box.x = Math.max(10, drag.ox + dx);
  DATA.tables[drag.name].box.y = Math.max(60, drag.oy + dy);
  render();
}});
window.addEventListener('mouseup', () => {{
  if (drag && !drag.moved) showTable(drag.name);
  drag = null;
}});
function showOverview() {{
  selectedTable = null; selectedRel = null; render();
  const orphanRels = DATA.relationships.filter(r => r.orphan_count > 0);
  let html = `<h2>Genel Özet & Graf Analizi</h2>
    <p class="muted">Kolon istatistikleri için bir <b>tabloya</b>, güven skoru dökümü için bir <b>ilişki çizgisine</b> tıklayın. Kutuları sürükleyebilirsiniz.</p>
    <div class="kv">
      <div class="k">Veritabanı</div><div><b>${{esc(DATA.db_name)}}</b> (${{esc(DATA.dialect)}})</div>
      <div class="k">Tablo sayısı</div><div>${{Object.keys(DATA.tables).length}}</div>
      <div class="k">Gösterilen ilişki</div><div>${{DATA.relationships.length}}</div>
      <div class="k">Elenen yanlış pozitif</div><div>${{DATA.rejected_count}} aday</div>
      <div class="k">Hub tablolar</div><div>${{DATA.hub_tables.length ? esc(DATA.hub_tables.join(', ')) : '-'}}</div>
      <div class="k">İzole tablolar</div><div>${{DATA.isolated_tables.length ? esc(DATA.isolated_tables.join(', ')) : '-'}}</div>
    </div>`;
  if (orphanRels.length) {{
    html += `<div class="warn-box"><b>Yetim Kayıt Uyarıları:</b><br>` +
      orphanRels.map(r => `• ${{esc(r.child_table)}}.${{esc(r.child_columns.join('+'))}}: ${{r.orphan_count}} değer (ör: ${{esc(r.orphan_samples.join(', '))}})`).join('<br>') +
      `</div>`;
  }}
  html += `<div style="display:flex;justify-content:space-between;align-items:center;margin-top:12px">
    <h2 style="margin:0">Otomatik SQL (FK & JOIN)</h2>
    <button class="btn-sm" onclick="navigator.clipboard?.writeText(DATA.sql_text)">SQL Kopyala</button>
  </div>
  <pre class="sql-box">${{esc(DATA.sql_text)}}</pre>`;
  document.getElementById('inspector').innerHTML = html;
}}

function zoom(f) {{ scale = Math.max(0.4, Math.min(2.2, scale * f)); render(); }}
function resetView() {{ scale = 1.0; render(); }}
document.getElementById('chkDefined').onchange = render;
document.getElementById('chkDiscovered').onchange = render;
showOverview();
</script>
</body>
</html>"""
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


# --------------------------------------------------------------------------- #
# 6. PyVis interaktif ag grafigi + Mermaid (.mmd)
# --------------------------------------------------------------------------- #
def render_pyvis_html(meta: DatabaseMetadata, relationships: list[Relationship], out_path: Path) -> Path:
    """PyVis ile suruklenebilir, etkilesimli HTML iliski agi olusturur."""
    net = Network(height="720px", width="100%", directed=True,
                  bgcolor=COLOR_BG, font_color=COLOR_TEXT, cdn_resources="in_line")
    net.barnes_hut(gravity=-4500, central_gravity=0.3, spring_length=210)

    for tname, t in meta.tables.items():
        cols_txt = "\n".join(
            f"• {'[PK] ' if c.is_pk else ''}{c.name} : {c.declared_type or c.affinity}"
            for c in t.columns
        )
        title = f"{tname} ({t.row_count} kayıt)\n" + "-" * 24 + "\n" + cols_txt
        net.add_node(tname, label=f"{tname}\n({t.row_count})", title=title,
                     shape="box", color={"background": "#e0f2fe" if not t.is_empty else "#f1f5f9",
                                         "border": COLOR_HEADER_BG},
                     font={"face": "Segoe UI", "size": 14})

    for rel in relationships:
        if not rel.drawable:
            continue
        col_txt = f"{'+'.join(rel.parent_columns)} → {'+'.join(rel.child_columns)}"
        match_txt = f"%{rel.match_rate * 100:.0f}" if rel.match_rate is not None else "-"
        tooltip = (f"{rel.certainty}\n{rel.parent_ref} → {rel.child_ref}\n"
                   f"Tür: {rel.relationship} | Güven: %{rel.confidence:.1f} | Eşleşme: {match_txt}")
        net.add_edge(rel.parent_table, rel.child_table,
                     label=f"{rel.relationship} (%{rel.confidence:.0f})",
                     title=tooltip,
                     color=COLOR_DEFINED if rel.defined else COLOR_DISCOVERED,
                     dashes=not rel.defined,
                     width=2.5 if rel.defined else 2.0,
                     arrows="to")

    html_str = net.generate_html()
    out_path.write_text(html_str, encoding="utf-8")
    return out_path


def render_mermaid(meta: DatabaseMetadata, relationships: list[Relationship], out_path: Path) -> Path:
    """Odevde belirtilen Mermaid erDiagram ve graph TD ciktilarini uretir."""
    lines = ["%% Mermaid erDiagram (https://mermaid-drawing.com/ uzerinde acilabilir)", "erDiagram"]
    for tname, t in meta.tables.items():
        lines.append(f"    {tname} {{")
        for c in t.columns:
            dtype = (c.declared_type or c.affinity).replace(" ", "_")
            key_tag = "PK" if c.is_pk else ""
            lines.append(f"        {dtype} {c.name} {key_tag}".rstrip())
        lines.append("    }")

    for r in relationships:
        if not r.drawable:
            continue
        sym = "||--||" if r.relationship == "1:1" else "||--o{"
        tag = "tanimli" if r.defined else "kesfedilen"
        lbl = f"{'+'.join(r.parent_columns)}->{'+'.join(r.child_columns)} ({r.relationship}, %{r.confidence:.0f}, {tag})"
        lines.append(f'    {r.parent_table} {sym} {r.child_table} : "{lbl}"')

    lines += ["", "%% Alternatif: graph TD bicimi", "%% graph TD"]
    for r in relationships:
        if not r.drawable:
            continue
        arrow = "-->" if r.defined else "-.->"
        lines.append(f'%%     {r.parent_table} {arrow}|"{r.relationship} %{r.confidence:.0f}"| {r.child_table}')

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


# --------------------------------------------------------------------------- #
# Toplu disari aktarma
# --------------------------------------------------------------------------- #
def export_all_diagrams(meta: DatabaseMetadata, relationships: list[Relationship],
                        evaluations: list[Relationship], out_dir: str | Path) -> dict[str, Path]:
    """Tum ERD ve ag gorsellerini uretir ve olusturulan dosya yollarini dondurur."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    generated: dict[str, Path] = {}

    # Graphviz .dot (ve sistemde dot.exe kuruluysa Graphviz SVG/PNG)
    dot = build_graphviz_erd(meta, relationships)
    dot_path = out / "erd.dot"
    dot_path.write_text(dot.source, encoding="utf-8")
    generated["dot"] = dot_path
    if shutil.which("dot"):
        dot.render(str(out / "erd_graphviz"), format="svg", cleanup=True)
        generated["graphviz_svg"] = out / "erd_graphviz.svg"

    generated["svg"] = render_svg(meta, relationships, out / "erd.svg")
    generated["png"] = render_png(meta, relationships, out / "erd.png")
    generated["interactive_html"] = render_interactive_html(meta, relationships, evaluations, out / "erd_interaktif.html")
    generated["pyvis_html"] = render_pyvis_html(meta, relationships, out / "iliski_agi_pyvis.html")
    generated["mermaid"] = render_mermaid(meta, relationships, out / "erd.mmd")
    return generated
