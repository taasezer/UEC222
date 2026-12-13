-- =============================================================================
-- Otomatik Uretilen FK Onerileri ve JOIN Sorgulari (Lehce: SQLITE)
-- =============================================================================

-- NOT: SQLite mevcut tabloya dogrudan ALTER TABLE ... ADD FOREIGN KEY desteklemez;
-- asagidaki standart SQL ifadeleri PostgreSQL/MySQL icin hazirdir ve SQLite'ta
-- yeni tablo olusturma (CREATE TABLE) tasariminda referans olarak kullanilabilir.

-- [Olası – güçlü | Tür: 1:1 | Güven: %92.0]
ALTER TABLE "EmployeeDetails" ADD CONSTRAINT "fk_employeedetails_employeeid" FOREIGN KEY ("EmployeeID") REFERENCES "Employees" ("EmployeeID");

-- [Olası – güçlü | Tür: 1:1 | Güven: %92.0]
ALTER TABLE "Invoices" ADD CONSTRAINT "fk_invoices_orderid" FOREIGN KEY ("OrderID") REFERENCES "Orders" ("OrderID");

-- [Olası – güçlü | Tür: 1:N | Güven: %92.0]
ALTER TABLE "OrderDetails" ADD CONSTRAINT "fk_orderdetails_productid" FOREIGN KEY ("ProductID") REFERENCES "Products" ("ProductID");

-- [Olası – güçlü | Tür: 1:1 | Güven: %92.0]
ALTER TABLE "Returns" ADD CONSTRAINT "fk_returns_orderid_productid" FOREIGN KEY ("OrderID", "ProductID") REFERENCES "OrderDetails" ("OrderID", "ProductID");

-- [Olası – güçlü | Tür: 1:N | Güven: %90.0]
ALTER TABLE "Customers" ADD CONSTRAINT "fk_customers_citycode" FOREIGN KEY ("CityCode") REFERENCES "Cities" ("Code");

-- [Olası – güçlü | Tür: 1:N | Güven: %90.0]
ALTER TABLE "Orders" ADD CONSTRAINT "fk_orders_clientnumber" FOREIGN KEY ("ClientNumber") REFERENCES "Customers" ("CustomerID");

-- [Olası – güçlü | Tür: 1:N | Güven: %88.7]
-- UYARI: Invoices.BuyerID icinde ana tabloda olmayan 1 yetim deger var! Ornek: [1999]
-- Yetim kayitlari gormek icin: SELECT * FROM "Invoices" WHERE "BuyerID" IS NOT NULL AND "BuyerID" NOT IN (SELECT "CustomerID" FROM "Customers");
ALTER TABLE "Invoices" ADD CONSTRAINT "fk_invoices_buyerid" FOREIGN KEY ("BuyerID") REFERENCES "Customers" ("CustomerID");

-- [Olası – güçlü | Tür: 1:N | Güven: %80.0]
ALTER TABLE "Employees" ADD CONSTRAINT "fk_employees_managerid" FOREIGN KEY ("ManagerID") REFERENCES "Employees" ("EmployeeID");

-- =============================================================================
-- NetworkX ile Bulunan En Uzun Cok-Tablolu JOIN Ornegi
-- =============================================================================
-- En kisa JOIN yolu (4 adim): Cities -> Customers -> Orders -> OrderDetails -> Shipments
SELECT *
FROM "Cities"
INNER JOIN "Customers" ON "Cities"."Code" = "Customers"."CityCode"  -- 1:N (keşfedilen %90)
INNER JOIN "Orders" ON "Customers"."CustomerID" = "Orders"."ClientNumber"  -- 1:N (keşfedilen %90)
INNER JOIN "OrderDetails" ON "Orders"."OrderID" = "OrderDetails"."OrderID"  -- 1:N (tanımlı FK)
INNER JOIN "Shipments" ON "OrderDetails"."OrderID" = "Shipments"."OrderID" AND "OrderDetails"."ProductID" = "Shipments"."ProductID"  -- 1:N (tanımlı FK)
LIMIT 50;
