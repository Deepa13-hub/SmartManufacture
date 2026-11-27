
import os
import sqlite3

DB_NAME = "data/smartmanufacture.db"


# ==========================================
# DATABASE CONNECTION
# ==========================================

def get_connection():
    folder = os.path.dirname(DB_NAME)

    if folder:
        os.makedirs(folder, exist_ok=True)

    conn = sqlite3.connect(DB_NAME)
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# ==========================================
# INITIALIZE DATABASE
# ==========================================

def initialize_database():

    conn = get_connection()

    try:
        cursor = conn.cursor()

        # MATERIAL MASTER
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                unit TEXT NOT NULL
            )
        """)

        # PRODUCT MASTER
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                pack_size TEXT,
                selling_price_paise INTEGER NOT NULL,
                gst_rate REAL NOT NULL,
                stock_unit TEXT NOT NULL
            )
        """)

        # STOCK LEDGER
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stock_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_type TEXT NOT NULL,
                item_id INTEGER NOT NULL,
                transaction_type TEXT NOT NULL,
                quantity REAL NOT NULL,
                reference TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # CUSTOMERS
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                state TEXT NOT NULL,
                gstin TEXT
            )
        """)

        # SALES ORDERS
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sales_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                status TEXT DEFAULT 'Pending',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(customer_id) REFERENCES customers(id),
                FOREIGN KEY(product_id) REFERENCES products(id)
            )
        """)

        # PRODUCTION RUNS
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS production_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                expected_output INTEGER NOT NULL,
                actual_output INTEGER NOT NULL,
                flour_used REAL NOT NULL,
                oil_used REAL NOT NULL,
                spice_used REAL NOT NULL,
                damaged_pouches INTEGER NOT NULL,
                cartons_used INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(product_id) REFERENCES products(id)
            )
        """)

        # GST INVOICES
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_number TEXT NOT NULL UNIQUE,
                order_id INTEGER NOT NULL UNIQUE,
                taxable_paise INTEGER NOT NULL,
                cgst_paise INTEGER NOT NULL DEFAULT 0,
                sgst_paise INTEGER NOT NULL DEFAULT 0,
                igst_paise INTEGER NOT NULL DEFAULT 0,
                total_paise INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(order_id) REFERENCES sales_orders(id)
            )
        """)

        # ======================================
        # SAMPLE MATERIALS
        # ======================================

        materials = [
            ("Wheat Flour", "kg"),
            ("Cooking Oil", "L"),
            ("Spice Mix", "kg"),
            ("200g Pouches", "pcs"),
            ("Cartons", "pcs")
        ]

        for name, unit in materials:
            cursor.execute("""
                INSERT OR IGNORE INTO materials (name, unit)
                VALUES (?, ?)
            """, (name, unit))

        # ======================================
        # SAMPLE PRODUCT
        # ======================================

        cursor.execute("""
            INSERT OR IGNORE INTO products
            (name, pack_size, selling_price_paise, gst_rate, stock_unit)
            VALUES (?, ?, ?, ?, ?)
        """, (
            "Murukku",
            "200g",
            5000,
            5.0,
            "packets"
        ))

        # ======================================
        # SAMPLE CUSTOMERS
        # ======================================

        customers = [
            ("Retailer A", "Tamil Nadu", "33ABCDE1234F1Z5"),
            ("Distributor B", "Karnataka", "29ABCDE1234F1Z5")
        ]

        for name, state, gstin in customers:
            cursor.execute("""
                INSERT INTO customers (name, state, gstin)
                SELECT ?, ?, ?
                WHERE NOT EXISTS (
                    SELECT 1 FROM customers WHERE name = ?
                )
            """, (name, state, gstin, name))

        # ======================================
        # OPENING STOCK
        # Insert only once
        # ======================================

        cursor.execute("""
            SELECT COUNT(*)
            FROM stock_ledger
            WHERE reference = 'OPENING_STOCK'
        """)

        opening_exists = cursor.fetchone()[0]

        if opening_exists == 0:

            material_ids = {}

            for name in [
                "Wheat Flour",
                "Cooking Oil",
                "Spice Mix",
                "200g Pouches",
                "Cartons"
            ]:
                cursor.execute(
                    "SELECT id FROM materials WHERE name = ?",
                    (name,)
                )
                material_ids[name] = cursor.fetchone()[0]

            cursor.execute("""
                SELECT id FROM products WHERE name = 'Murukku'
            """)

            product_id = cursor.fetchone()[0]

            opening_stock = [
                ("MATERIAL", material_ids["Wheat Flour"], "OPENING", 100),
                ("MATERIAL", material_ids["Cooking Oil"], "OPENING", 30),
                ("MATERIAL", material_ids["Spice Mix"], "OPENING", 5),
                ("MATERIAL", material_ids["200g Pouches"], "OPENING", 500),
                ("MATERIAL", material_ids["Cartons"], "OPENING", 30),
                ("PRODUCT", product_id, "OPENING", 50)
            ]

            cursor.executemany("""
                INSERT INTO stock_ledger
                (item_type, item_id, transaction_type, quantity, reference)
                VALUES (?, ?, ?, ?, 'OPENING_STOCK')
            """, opening_stock)

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# ==========================================
# GET CURRENT STOCK
# ==========================================

def get_stock(item_type, item_id):

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT COALESCE(
                SUM(
                    CASE
                        WHEN transaction_type IN (
                            'OPENING',
                            'PURCHASE',
                            'PRODUCTION_IN'
                        )
                            THEN quantity

                        WHEN transaction_type IN (
                            'ISSUE',
                            'SALE',
                            'DAMAGE',
                            'ADJUSTMENT_OUT'
                        )
                            THEN -quantity

                        ELSE 0
                    END
                ), 0
            )
            FROM stock_ledger
            WHERE item_type = ? AND item_id = ?
        """, (item_type, item_id))

        return cursor.fetchone()[0]

    finally:
        conn.close()
