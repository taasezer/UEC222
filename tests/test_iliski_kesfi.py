"""
UEC222 Donem Projesi - Otomatik Birim ve Entegrasyon Testleri
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from create_test_db import build_database, build_university_database
from iliski_kesfi.m1_connection import (DatabaseConnectionError, _normalize_sa_url,
                                        close_connection, close_session,
                                        connect_readonly, detect_dialect,
                                        open_database)
from iliski_kesfi.m2_metadata import extract_metadata
from iliski_kesfi.m3_comparison import sample_overlap_exists
from iliski_kesfi.m4_discovery import analyze_relationship, discover_relationships
from iliski_kesfi.m5_scoring import classify_relationship, name_similarity
from iliski_kesfi.m6_graph_sql import analyze_graph, find_join_path, generate_join_sql
from main import run_pipeline


@pytest.fixture()
def sample_db(tmp_path: Path) -> Path:
    return build_database(tmp_path / "ornek.db")


def test_connection_errors(tmp_path: Path):
    with pytest.raises(DatabaseConnectionError):
        connect_readonly(tmp_path / "olmayan.db")

    with pytest.raises(DatabaseConnectionError):
        connect_readonly(tmp_path)  # klasor

    empty = tmp_path / "bos.db"
    empty.write_bytes(b"")
    with pytest.raises(DatabaseConnectionError):
        connect_readonly(empty)

    not_sqlite = tmp_path / "metin.db"
    not_sqlite.write_text("merhaba dunya", encoding="utf-8")
    with pytest.raises(DatabaseConnectionError):
        connect_readonly(not_sqlite)


def test_readonly_enforcement(sample_db: Path):
    conn = connect_readonly(sample_db)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO Cities VALUES ('X', 'X', 'X')")
    finally:
        close_connection(conn)


def test_metadata_and_empty_table_warning(sample_db: Path):
    conn = connect_readonly(sample_db)
    try:
        meta = extract_metadata(conn, sample_db)
    finally:
        close_connection(conn)

    assert len(meta.tables) == 13
    assert meta.tables["ArchiveNotes"].is_empty
    assert any("ArchiveNotes" in w for w in meta.warnings)
    assert meta.tables["Customers"].column("Email").null_count > 0
    assert meta.tables["Orders"].column("ClientNumber").distinct_count == 25


def test_relationship_classification_and_name_similarity():
    assert classify_relationship(True, True, 5) == "1:1"
    assert classify_relationship(True, False, 5) == "1:N"
    assert classify_relationship(False, True, 5) == "1:N"
    assert classify_relationship(False, False, 5) == "N:M adayı"
    assert classify_relationship(True, True, 0) == "İlişki tespit edilmedi"

    assert name_similarity("CustomerID", "Customers", "ClientNumber", "Orders") >= 0.85
    assert name_similarity("Code", "Cities", "CityCode", "Customers") >= 0.85


def test_analyze_relationship_and_discovery(sample_db: Path):
    conn = connect_readonly(sample_db)
    try:
        meta = extract_metadata(conn, sample_db)
    finally:
        close_connection(conn)

    single = analyze_relationship(meta, "Customers", "CustomerID", "Orders", "ClientNumber")
    assert single["relationship"] == "1:N"
    assert single["match_rate"] == 100.0
    assert single["confidence"] >= 85.0

    result = discover_relationships(meta)
    pairs = {(r.parent_ref, r.child_ref): r for r in result.relationships}

    # Tanimli FK'lar
    assert ("Categories.CategoryID", "Products.CategoryID") in pairs
    assert ("OrderDetails.OrderID+ProductID", "Shipments.OrderID+ProductID") in pairs

    # Kesfedilen gizli iliskiler (tekil, farkli isim, 1:1, bilesik, kendine referans)
    assert pairs[("Customers.CustomerID", "Orders.ClientNumber")].relationship == "1:N"
    assert pairs[("Customers.CustomerID", "Invoices.BuyerID")].relationship == "1:N"
    assert pairs[("Cities.Code", "Customers.CityCode")].relationship == "1:N"
    assert pairs[("Employees.EmployeeID", "EmployeeDetails.EmployeeID")].relationship == "1:1"
    assert pairs[("Orders.OrderID", "Invoices.OrderID")].relationship == "1:1"
    assert pairs[("Products.ProductID", "OrderDetails.ProductID")].relationship == "1:N"
    assert pairs[("Employees.EmployeeID", "Employees.ManagerID")].relationship == "1:N"
    assert ("OrderDetails.OrderID+ProductID", "Returns.OrderID+ProductID") in pairs

    # Tuzaklar elenmis olmali
    for parent_ref, child_ref in pairs:
        assert "Quantity" not in child_ref
        assert "UserLevel" not in child_ref
        assert "AuditLog.LogID" not in parent_ref and "AuditLog.LogID" not in child_ref


def test_full_pipeline_outputs(sample_db: Path, tmp_path: Path):
    out_dir = tmp_path / "cikti"
    res = run_pipeline(sample_db, out_dir, quiet=True)

    for key in ("svg", "png", "interactive_html", "pyvis_html", "dot", "mermaid"):
        p = res["diagrams"][key]
        assert p.exists() and p.stat().st_size > 100

    for key in ("csv", "columns_csv", "xlsx", "sql"):
        p = res["reports"][key]
        assert p.exists() and p.stat().st_size > 100

    sql_text = res["reports"]["sql"].read_text(encoding="utf-8")
    assert "ALTER TABLE" in sql_text
    assert "INNER JOIN" in sql_text
    assert "1999" in sql_text  # Invoices.BuyerID yetim kayit uyarisi


def test_multidb_sqlalchemy_adapter_and_dialect(sample_db: Path):
    assert detect_dialect("postgresql://u:p@localhost:5432/db") == "postgresql"
    assert detect_dialect("mysql://u:p@localhost:3306/db") == "mysql"
    assert detect_dialect(sample_db) == "sqlite"

    sa_url = f"sqlite:///{sample_db.as_posix()}"
    session = open_database(sa_url)
    try:
        assert session.backend == "sqlalchemy"
        meta = extract_metadata(session)
    finally:
        close_session(session)

    assert len(meta.tables) == 13
    result = discover_relationships(meta)
    assert len(result.relationships) == 12


def test_orphan_detection_and_renamed_composite_discovery(tmp_path: Path):
    db_path = tmp_path / "bilesik.db"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE OrderItems (
            OrderID INTEGER NOT NULL,
            ProductID INTEGER NOT NULL,
            Qty INTEGER,
            PRIMARY KEY (OrderID, ProductID)
        );
        CREATE TABLE WarrantyClaims (
            ClaimID INTEGER PRIMARY KEY,
            RefSiparis INTEGER,
            RefUrun INTEGER,
            Notes TEXT
        );
    """)
    items = [(100 + i, 500 + (i % 5), 2) for i in range(1, 21)]
    claims = [(i, 100 + i, 500 + (i % 5), f"Talep {i}") for i in range(1, 10)]
    conn.executemany("INSERT INTO OrderItems VALUES (?,?,?)", items)
    conn.executemany("INSERT INTO WarrantyClaims VALUES (?,?,?,?)", claims)
    conn.commit()
    conn.close()

    session = open_database(db_path)
    try:
        meta = extract_metadata(session)
    finally:
        close_session(session)

    result = discover_relationships(meta)
    pairs = {(r.parent_ref, r.child_ref): r for r in result.relationships}
    assert ("OrderItems.OrderID+ProductID", "WarrantyClaims.RefSiparis+RefUrun") in pairs


def test_networkx_graph_and_join_path(sample_db: Path):
    session = open_database(sample_db)
    try:
        meta = extract_metadata(session)
    finally:
        close_session(session)

    result = discover_relationships(meta)
    graph = analyze_graph(meta, result.relationships)

    assert "ArchiveNotes" in graph.isolated_tables
    assert "AuditLog" in graph.isolated_tables
    assert any("Employees.EmployeeID -> Employees.ManagerID" in s for s in graph.self_references)
    assert len(graph.hub_tables) >= 1

    hops = find_join_path(graph, "Cities", "Shipments")
    assert hops is not None and len(hops) >= 3
    sql = generate_join_sql(graph, "Cities", "Shipments", dialect="postgresql")
    assert 'INNER JOIN "Customers"' in sql
    assert 'INNER JOIN "Orders"' in sql


def test_large_column_sampling_prefilter(sample_db: Path):
    import pandas as pd
    from iliski_kesfi.m2_metadata import ColumnInfo

    a = ColumnInfo("T1", "ID", "INTEGER", "INTEGER", True, 1, 800, 0, 800, 800, True, "integer",
                   1, 800, values=pd.Series(range(1, 801)))
    b_match = ColumnInfo("T2", "RefID", "INTEGER", "INTEGER", False, 0, 800, 0, 800, 800, True, "integer",
                         1, 800, values=pd.Series(range(100, 900)))
    b_disjoint = ColumnInfo("T3", "OtherID", "INTEGER", "INTEGER", False, 0, 800, 0, 800, 800, True, "integer",
                            2000, 2799, values=pd.Series(range(2000, 2800)))
    assert sample_overlap_exists(a, b_match) is True
    assert sample_overlap_exists(a, b_disjoint) is False


def test_second_domain_university_database(tmp_path: Path):
    uni_db = build_university_database(tmp_path / "uni.db")
    res = run_pipeline(uni_db, tmp_path / "cikti_uni", quiet=True)
    pairs = {(r.parent_ref, r.child_ref): r for r in res["result"].relationships}

    assert len(res["metadata"].tables) == 8
    assert ("Departments.DeptCode", "Students.DeptCode") in pairs
    assert ("Faculties.FacultyCode", "Departments.FacultyRef") in pairs
    assert pairs[("Students.StudentID", "StudentProfiles.StudentID")].relationship == "1:1"
    assert ("Instructors.InstructorID", "Students.AdvisorID") in pairs
    assert ("Students.StudentID", "LibraryLoans.BorrowerID") in pairs
    assert ("Courses.CourseCode", "Enrollments.CourseCode") in pairs
    assert ("Students.StudentID", "Enrollments.StudentID") in pairs
    for _, child_ref in pairs:
        assert "Credits" not in child_ref
        assert "SemesterNo" not in child_ref
        assert "EnrollmentYear" not in child_ref

    html_txt = res["diagrams"]["interactive_html"].read_text(encoding="utf-8")
    assert "Genel Özet & Graf Analizi" in html_txt
    assert "ALTER TABLE" in html_txt


def test_multidb_url_normalization_and_mysql_dialect(sample_db: Path):
    assert _normalize_sa_url("postgres://u:p@h:5432/db") == ("postgresql+psycopg2://u:p@h:5432/db", "postgresql")
    assert _normalize_sa_url("mysql://u:p@h:3306/db") == ("mysql+pymysql://u:p@h:3306/db", "mysql")
    with pytest.raises(DatabaseConnectionError):
        open_database("postgresql://user:pass@127.0.0.1:59999/nonexistent")

    session = open_database(sample_db)
    try:
        meta = extract_metadata(session)
    finally:
        close_session(session)

    result = discover_relationships(meta)
    graph = analyze_graph(meta, result.relationships)
    mysql_sql = generate_join_sql(graph, "Cities", "Shipments", dialect="mysql")
    assert "INNER JOIN `Customers`" in mysql_sql
    assert "INNER JOIN `Shipments`" in mysql_sql
