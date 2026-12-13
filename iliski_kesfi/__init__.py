"""
iliski_kesfi - Python ile Veritabani Iliski Kesfi ve Gorsellestirme Araci

UEC222 Donem Proje Odevi - Taha Sezer (240609065)

Moduller:
    m1_connection  : Coklu veritabanina salt-okunur baglanma (SQLite/PostgreSQL/MySQL)
    m2_metadata    : Metadata cikarma (PRAGMA + SQLAlchemy inspect)
    m3_comparison  : Kolon degerlerini karsilastirma (isin, Jaccard, yetim kayit, orneklem)
    m4_discovery   : Olasi ve bilesik iliskileri kesfetme
    m5_scoring     : Iliski turu ve guven skoru hesaplama + yanlis pozitif analizi
    m6_erd         : ERD olusturma (SVG, PNG, Interaktif HTML, PyVis, Graphviz, Mermaid)
    m6_graph_sql   : NetworkX graf analizi ve otomatik DDL / JOIN SQL uretimi
    m7_reporting   : Tablo, CSV, SQL ve cok sayfali Excel raporlama
"""

__version__ = "2.0.0"
__author__ = "Taha Sezer (240609065)"
