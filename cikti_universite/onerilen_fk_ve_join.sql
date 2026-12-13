-- =============================================================================
-- Otomatik Uretilen FK Onerileri ve JOIN Sorgulari (Lehce: SQLITE)
-- =============================================================================

-- NOT: SQLite mevcut tabloya dogrudan ALTER TABLE ... ADD FOREIGN KEY desteklemez;
-- asagidaki standart SQL ifadeleri PostgreSQL/MySQL icin hazirdir ve SQLite'ta
-- yeni tablo olusturma (CREATE TABLE) tasariminda referans olarak kullanilabilir.

-- [Olası – güçlü | Tür: 1:N | Güven: %92.0]
ALTER TABLE "Enrollments" ADD CONSTRAINT "fk_enrollments_coursecode" FOREIGN KEY ("CourseCode") REFERENCES "Courses" ("CourseCode");

-- [Olası – güçlü | Tür: 1:N | Güven: %92.0]
ALTER TABLE "Courses" ADD CONSTRAINT "fk_courses_deptcode" FOREIGN KEY ("DeptCode") REFERENCES "Departments" ("DeptCode");

-- [Olası – güçlü | Tür: 1:N | Güven: %92.0]
ALTER TABLE "Instructors" ADD CONSTRAINT "fk_instructors_deptcode" FOREIGN KEY ("DeptCode") REFERENCES "Departments" ("DeptCode");

-- [Olası – güçlü | Tür: 1:N | Güven: %92.0]
ALTER TABLE "Enrollments" ADD CONSTRAINT "fk_enrollments_studentid" FOREIGN KEY ("StudentID") REFERENCES "Students" ("StudentID");

-- [Olası – güçlü | Tür: 1:1 | Güven: %92.0]
ALTER TABLE "StudentProfiles" ADD CONSTRAINT "fk_studentprofiles_studentid" FOREIGN KEY ("StudentID") REFERENCES "Students" ("StudentID");

-- [Olası – zayıf | Tür: 1:N | Güven: %59.5]
ALTER TABLE "Students" ADD CONSTRAINT "fk_students_advisorid" FOREIGN KEY ("AdvisorID") REFERENCES "Instructors" ("InstructorID");

-- [Olası – zayıf | Tür: 1:N | Güven: %54.1]
ALTER TABLE "LibraryLoans" ADD CONSTRAINT "fk_libraryloans_borrowerid" FOREIGN KEY ("BorrowerID") REFERENCES "Students" ("StudentID");

-- =============================================================================
-- NetworkX ile Bulunan En Uzun Cok-Tablolu JOIN Ornegi
-- =============================================================================
-- En kisa JOIN yolu (3 adim): Faculties -> Departments -> Courses -> Enrollments
SELECT *
FROM "Faculties"
INNER JOIN "Departments" ON "Faculties"."FacultyCode" = "Departments"."FacultyRef"  -- 1:N (tanımlı FK)
INNER JOIN "Courses" ON "Departments"."DeptCode" = "Courses"."DeptCode"  -- 1:N (keşfedilen %92)
INNER JOIN "Enrollments" ON "Courses"."CourseCode" = "Enrollments"."CourseCode"  -- 1:N (keşfedilen %92)
LIMIT 50;
