-- 0003 supplier performance score
-- DT-2 weighted scoring needs a "past performance" input. It is a supplier
-- attribute (0-100), maintained in the Master Data supplier screen. Existing
-- suppliers default to a neutral 75.

ALTER TABLE Supplier
    ADD COLUMN PerformanceScore INT NOT NULL DEFAULT 75
