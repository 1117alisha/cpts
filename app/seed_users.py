"""
Seed the User table with demo accounts for Phase 4 testing.
Each user has a real bcrypt-hashed password so login actually works.

Run this AFTER cpts_create_schema.py has built the schema.

Demo passwords (all the same for ease of testing):
    All accounts use password: cpts123

Demo accounts:
    site.engineer@cpts.ae      Site Engineer
    qs@cpts.ae                 Quantity Surveyor
    pm@cpts.ae                 Project Manager
    procurement@cpts.ae        Procurement Officer
    prm@cpts.ae                Procurement Manager
    cm@cpts.ae                 Commercial Manager
    gm@cpts.ae                 General Manager
"""

import db
from auth import hash_password


DEMO_PASSWORD = "cpts123"

DEMO_USERS = [
    ("Mohamed",  "Ali",      "Site Engineer",        "site.engineer@cpts.ae"),
    ("Fatima",   "Hassan",   "Quantity Surveyor",    "qs@cpts.ae"),
    ("Sara",     "Patel",    "Project Manager",      "pm@cpts.ae"),
    ("Aman",     "Khalifa",  "Procurement Officer",  "procurement@cpts.ae"),
    ("Ahmed",    "Hassan",   "Procurement Manager",  "prm@cpts.ae"),
    ("Farah",    "Maktoum",  "Commercial Manager",   "cm@cpts.ae"),
    ("Khalid",   "Al Nahyan","General Manager",      "gm@cpts.ae"),
]


def seed_lookups():
    """Insert Role rows if they don't exist."""
    roles = [
        ("Site Engineer",       "Project Team"),
        ("Quantity Surveyor",   "Project Team"),
        ("Project Manager",     "Project Team"),
        ("Procurement Officer", "Procurement"),
        ("Procurement Manager", "Management"),
        ("Commercial Manager",  "Management"),
        ("General Manager",     "Management"),
    ]
    for name, dept in roles:
        existing = db.query("SELECT RoleID FROM Role WHERE role_name = %s",
                            (name,), fetch_one=True)
        if not existing:
            db.execute("INSERT INTO Role (role_name, department) VALUES (%s, %s)",
                       (name, dept))
            print(f"  Created role: {name}")
        else:
            print(f"  Role exists: {name}")


def seed_users():
    """Insert demo users with bcrypt-hashed passwords."""
    print(f"\nSeeding users (all with password: {DEMO_PASSWORD})")
    pw_hash = hash_password(DEMO_PASSWORD)

    for first, last, role_name, email in DEMO_USERS:
        existing = db.query("SELECT UserID FROM User WHERE email = %s",
                            (email,), fetch_one=True)
        if existing:
            print(f"  User exists: {email}")
            continue

        role = db.query("SELECT RoleID FROM Role WHERE role_name = %s",
                        (role_name,), fetch_one=True)
        if not role:
            print(f"  SKIP: role '{role_name}' not found for {email}")
            continue

        db.execute("""
            INSERT INTO User (first_name, last_name, RoleID, email, Password)
            VALUES (%s, %s, %s, %s, %s)
        """, (first, last, role["RoleID"], email, pw_hash))
        print(f"  Created user: {email} ({role_name})")


def seed_suppliers():
    """Insert demo suppliers. Some hold framework agreements (needed for DT-1 R1)."""
    print("\nSeeding suppliers...")
    suppliers = [
        # (name, contact, email, phone, approval_status, framework, performance)
        ("Al Ittihad Cement", "M. Saleh", "m.saleh@ittihadcement.ae", "+97145551001", "Approved", True, 90),
        ("Gulf Steel Trading", "F. Rahman", "f.rahman@gulfsteel.ae", "+97145551002", "Approved", True, 70),
        ("Desert Concrete Co.", "N. Khalil", "n.khalil@desertconcrete.ae", "+97145551003", "Approved", False, 80),
        ("Premier Materials", "K. Iyer", "k.iyer@premiermat.ae", "+97145551005", "Approved", False, 65),
        ("Aramex Build Supply", "J. Ahmed", "j.ahmed@aramexbuild.ae", "+97145551004", "Pending", False, 60),
    ]
    for name, contact, email, phone, status, framework, perf in suppliers:
        existing = db.query("SELECT SupplierID FROM Supplier WHERE email = %s",
                            (email,), fetch_one=True)
        if not existing:
            db.execute("""
                INSERT INTO Supplier
                    (SupplierName, ContactPerson, email, phone, ApprovalStatus,
                     FrameworkAgreement, PerformanceScore)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (name, contact, email, phone, status, framework, perf))
            tag = " [framework]" if framework else ""
            print(f"  Created supplier: {name}{tag}")
        else:
            print(f"  Supplier exists: {name}")


def seed_sample_data():
    """Insert projects, cost codes, and materials for demo purposes."""
    print("\nSeeding sample projects and master data...")

    # Projects
    projects = [
        ("Tower B - Substructure", "Emaar Properties", "2026-01-15", "2027-06-30"),
        ("Villa 14 - Palm Jumeirah", "Private Owner", "2026-03-01", "2026-12-31"),
        ("Tower A - Finishing", "Damac Properties", "2025-09-01", "2026-08-31"),
    ]
    for name, client, start, end in projects:
        existing = db.query("SELECT ProjectID FROM Project WHERE ProjectName = %s",
                            (name,), fetch_one=True)
        if not existing:
            db.execute("""
                INSERT INTO Project (ProjectName, Client, StartDate, EndDate, Status)
                VALUES (%s, %s, %s, %s, 'Active')
            """, (name, client, start, end))
            print(f"  Created project: {name}")

    # Cost codes, keyed to project name so we don't depend on auto-increment IDs
    cost_codes = [
        ("Tower B - Substructure", "CC-101 Concrete", 2500000),
        ("Tower B - Substructure", "CC-102 Steel", 1800000),
        ("Tower B - Substructure", "CC-103 Substructure", 500000),
        ("Villa 14 - Palm Jumeirah", "CC-201 Foundation", 800000),
        ("Villa 14 - Palm Jumeirah", "CC-202 Finishes", 1200000),
        ("Tower A - Finishing", "CC-301 Finishes", 2000000),
    ]
    for proj_name, code, budget in cost_codes:
        proj = db.query("SELECT ProjectID FROM Project WHERE ProjectName = %s",
                        (proj_name,), fetch_one=True)
        if not proj:
            continue
        pid = proj["ProjectID"]
        existing = db.query(
            "SELECT CostCodeID FROM CostCode WHERE ProjectID = %s AND CodeName = %s",
            (pid, code), fetch_one=True
        )
        if not existing:
            db.execute(
                "INSERT INTO CostCode (ProjectID, CodeName, BudgetAmount) VALUES (%s, %s, %s)",
                (pid, code, budget)
            )
            print(f"  Created cost code: {proj_name} / {code}")

    # Materials
    materials = [
        ("Cement OPC", "ASTM C150 Type I", "bag", "Cement"),
        ("Steel Rebar T16", "BS 4449 B500B", "kg", "Steel"),
        ("Steel Rebar T20", "BS 4449 B500B", "kg", "Steel"),
        ("Concrete Block 200mm", "EN 771-3", "pc", "Blocks"),
        ("Concrete Mix C40", "BS EN 206-1", "m3", "Concrete"),
        ("Waterproofing Membrane", "SBS Modified Bit.", "m2", "Waterproofing"),
        ("Tiles - Porcelain 60x60", "EN 14411 Group BIa", "m2", "Finishes"),
        ("Paint Emulsion", "BS 3900 Class 1", "drum", "Finishes"),
    ]
    for desc, spec, unit, cat in materials:
        existing = db.query("SELECT MaterialID FROM Material WHERE material_desc = %s",
                            (desc,), fetch_one=True)
        if not existing:
            db.execute("""
                INSERT INTO Material (material_desc, specification, unitOfMeasure, Category)
                VALUES (%s, %s, %s, %s)
            """, (desc, spec, unit, cat))
            print(f"  Created material: {desc}")


if __name__ == "__main__":
    print("=" * 60)
    print("CPTS Phase 4 — Seeding demo data")
    print("=" * 60)
    seed_lookups()
    seed_users()
    seed_suppliers()
    seed_sample_data()
    print("\nDone! You can now run: python app.py")
    print(f"Demo login password (all users): {DEMO_PASSWORD}")
