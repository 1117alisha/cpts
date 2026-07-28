-- 0001 initial schema
-- Generated from the original cpts_schema.py.
-- Individual statements below are divided by a whole-line breakpoint marker so
-- the trigger body (which contains semicolons) is sent to MySQL as one unit.

CREATE TABLE Role (
        RoleID          INT AUTO_INCREMENT PRIMARY KEY,
        role_name       VARCHAR(50) NOT NULL UNIQUE,
        department      ENUM('Project Team','Procurement','Management') NOT NULL
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE Project (
        ProjectID       INT AUTO_INCREMENT PRIMARY KEY,
        ProjectName     VARCHAR(100) NOT NULL,
        Client          VARCHAR(100) NOT NULL,
        StartDate       DATE NOT NULL,
        EndDate         DATE,
        Status          ENUM('Active','Completed','On Hold') NOT NULL DEFAULT 'Active',
        CONSTRAINT chk_project_dates CHECK (EndDate IS NULL OR EndDate >= StartDate)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE Supplier (
        SupplierID          INT AUTO_INCREMENT PRIMARY KEY,
        SupplierName        VARCHAR(150) NOT NULL,
        ContactPerson       VARCHAR(100),
        email               VARCHAR(100) UNIQUE,
        phone               VARCHAR(20),
        ApprovalStatus      ENUM('Approved','Pending','Blacklisted') NOT NULL DEFAULT 'Pending',
        FrameworkAgreement  BOOLEAN NOT NULL DEFAULT FALSE,
        INDEX idx_supplier_approval (ApprovalStatus)

    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE Material (
        MaterialID      INT AUTO_INCREMENT PRIMARY KEY,
        material_desc   VARCHAR(200) NOT NULL,
        specification   VARCHAR(200),
        unitOfMeasure   ENUM('bag','kg','m3','m2','ton','drum','pc','lm') NOT NULL,
        Category        ENUM('Cement','Steel','Blocks','Concrete','Waterproofing','Finishes','Other') NOT NULL DEFAULT 'Other',
        IsActive        BOOLEAN NOT NULL DEFAULT TRUE
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE CostCode (
        CostCodeID      INT AUTO_INCREMENT PRIMARY KEY,
        ProjectID       INT NOT NULL,
        CodeName        VARCHAR(50) NOT NULL,
        BudgetAmount    DECIMAL(15,2) NOT NULL DEFAULT 0,
        IsActive        BOOLEAN NOT NULL DEFAULT TRUE,
        FOREIGN KEY (ProjectID) REFERENCES Project(ProjectID),
        UNIQUE KEY uniq_costcode_per_project (ProjectID, CodeName),
        CONSTRAINT chk_budget_nonneg CHECK (BudgetAmount >= 0)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE User (
        UserID          INT AUTO_INCREMENT PRIMARY KEY,
        first_name      VARCHAR(100) NOT NULL,
        last_name       VARCHAR(100) NOT NULL,
        RoleID          INT NOT NULL,
        email           VARCHAR(100) NOT NULL UNIQUE,
        Password        VARCHAR(255) NOT NULL,
        IsActive        BOOLEAN NOT NULL DEFAULT TRUE,
        FOREIGN KEY (RoleID) REFERENCES Role(RoleID)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE MaterialRequest (
        RequestID           INT AUTO_INCREMENT PRIMARY KEY,
        CostCodeID          INT NOT NULL,
        RequestedBy         INT NOT NULL,
        RequestDate         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        RequiredByDate      DATE NOT NULL,
        EstimatedValue      DECIMAL(15,2) NOT NULL,
        DeliveryLocation    VARCHAR(200),
        Status              ENUM('Draft','Pending','Approved','Rejected','Sent Back','Issued') NOT NULL DEFAULT 'Draft',
        SpecialNotes        VARCHAR(500),
        FOREIGN KEY (CostCodeID)  REFERENCES CostCode(CostCodeID),
        FOREIGN KEY (RequestedBy) REFERENCES User(UserID),
        INDEX idx_request_status (Status, RequestDate),
        CONSTRAINT chk_estimated_value_positive CHECK (EstimatedValue > 0),
        CONSTRAINT chk_required_by_buffer CHECK (RequiredByDate > DATE(RequestDate))
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE RequestLine (
        RequestLineID   INT AUTO_INCREMENT PRIMARY KEY,
        RequestID       INT NOT NULL,
        MaterialID      INT NOT NULL,
        Quantity        DECIMAL(12,3) NOT NULL,
        SpecReference   VARCHAR(100),
        FOREIGN KEY (RequestID)  REFERENCES MaterialRequest(RequestID) ON DELETE CASCADE,
        FOREIGN KEY (MaterialID) REFERENCES Material(MaterialID),
        CONSTRAINT chk_quantity_positive CHECK (Quantity > 0 AND Quantity <= 999999)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE Quotation (
        QuotationID         INT AUTO_INCREMENT PRIMARY KEY,
        RequestID           INT NOT NULL,
        SupplierID          INT NOT NULL,
        SubmittedDate       DATE NOT NULL,
        valid_until         DATE NOT NULL,
        lead_time_days      INT NOT NULL,
        PaymentTerms        ENUM('Advance','Net 30','Net 60','Net 90','On Delivery') NOT NULL,
        SpecDeviationFlag   BOOLEAN NOT NULL DEFAULT FALSE,
        TechCompliant       BOOLEAN NOT NULL DEFAULT TRUE,
        FOREIGN KEY (RequestID)  REFERENCES MaterialRequest(RequestID),
        FOREIGN KEY (SupplierID) REFERENCES Supplier(SupplierID),
        UNIQUE KEY uniq_quotation_per_supplier (RequestID, SupplierID),
        CONSTRAINT chk_lead_time_positive CHECK (lead_time_days >= 1),
        CONSTRAINT chk_quotation_dates CHECK (valid_until >= SubmittedDate)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE QuotationLine (
        QuotationLineID     INT AUTO_INCREMENT PRIMARY KEY,
        QuotationID         INT NOT NULL,
        RequestLineID       INT NOT NULL,
        UnitPrice           DECIMAL(15,4) NOT NULL,
        LineTotal           DECIMAL(15,2) NOT NULL,
        FOREIGN KEY (QuotationID)   REFERENCES Quotation(QuotationID) ON DELETE CASCADE,
        FOREIGN KEY (RequestLineID) REFERENCES RequestLine(RequestLineID),
        CONSTRAINT chk_unit_price_positive CHECK (UnitPrice > 0),
        CONSTRAINT chk_line_total_positive CHECK (LineTotal > 0)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE Comparison (
        ComparisonID            INT AUTO_INCREMENT PRIMARY KEY,
        RequestID               INT NOT NULL UNIQUE,
        PreparedBy              INT NOT NULL,
        PreparedDate            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        RecommendedQuotationID  INT,
        OverrideReason          VARCHAR(500),
        FOREIGN KEY (RequestID)              REFERENCES MaterialRequest(RequestID),
        FOREIGN KEY (PreparedBy)             REFERENCES User(UserID),
        FOREIGN KEY (RecommendedQuotationID) REFERENCES Quotation(QuotationID)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE PurchaseOrder (
        PurchaseOrderID INT AUTO_INCREMENT PRIMARY KEY,
        RequestID       INT NOT NULL UNIQUE,
        QuotationID     INT NOT NULL,
        IssueDate       DATE NOT NULL,
        Status          ENUM('Pending','Issued','Cancelled') NOT NULL DEFAULT 'Pending',
        FOREIGN KEY (RequestID)   REFERENCES MaterialRequest(RequestID),
        FOREIGN KEY (QuotationID) REFERENCES Quotation(QuotationID)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TABLE ApprovalLog (
        ApprovalLogID   INT AUTO_INCREMENT PRIMARY KEY,
        RequestID       INT,
        PurchaseOrderID INT,
        ApproverUserID  INT NOT NULL,
        ApprovalRole    ENUM('PM','PrM','CM','GM','Procurement') NOT NULL,
        Decision        ENUM('Approved','Rejected','Sent Back') NOT NULL,
        DecisionDate    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        Comments        VARCHAR(500),
        FOREIGN KEY (RequestID)       REFERENCES MaterialRequest(RequestID),
        FOREIGN KEY (PurchaseOrderID) REFERENCES PurchaseOrder(PurchaseOrderID),
        FOREIGN KEY (ApproverUserID)  REFERENCES User(UserID),
        CONSTRAINT chk_polymorphic_approval CHECK (
            (RequestID IS NOT NULL AND PurchaseOrderID IS NULL) OR
            (RequestID IS NULL AND PurchaseOrderID IS NOT NULL)
        ),
        INDEX idx_approval_request (RequestID, DecisionDate),
        INDEX idx_approval_po      (PurchaseOrderID, DecisionDate)
    ) ENGINE=InnoDB
-- statement-breakpoint
CREATE TRIGGER trg_request_status_to_issued
    AFTER UPDATE ON PurchaseOrder
    FOR EACH ROW
    BEGIN
        IF NEW.Status = 'Issued' AND OLD.Status <> 'Issued' THEN
            UPDATE MaterialRequest
            SET Status = 'Issued'
            WHERE RequestID = NEW.RequestID
              AND Status = 'Approved';
        END IF;
    END
