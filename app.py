
import streamlit as st
import sqlite3
import csv
import io
import html
from datetime import date

from database import (
    initialize_database,
    get_connection,
    get_stock
)


# ==========================================
# 1. PAGE CONFIGURATION
# ==========================================

st.set_page_config(
    page_title="SmartManufacture",
    page_icon="🏭",
    layout="wide",
    initial_sidebar_state="expanded"
)

initialize_database()


# Create the dispatch table safely. Existing application data is not deleted.
def initialize_dispatch_table():
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS dispatches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL UNIQUE,
                dispatch_number TEXT NOT NULL UNIQUE,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                dispatched_at TEXT DEFAULT CURRENT_TIMESTAMP,
                notes TEXT,
                FOREIGN KEY(order_id) REFERENCES sales_orders(id)
            )
        """)
        conn.commit()
    finally:
        conn.close()


initialize_dispatch_table()


# Create the payments table safely. Existing invoices and stock records remain unchanged.
def initialize_payments_table():
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL,
                amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
                payment_mode TEXT NOT NULL,
                payment_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reference TEXT,
                notes TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(invoice_id) REFERENCES invoices(id)
            )
        """)
        conn.commit()
    finally:
        conn.close()


initialize_payments_table()


# Supplier and detailed purchase records. CREATE IF NOT EXISTS preserves existing data.
def initialize_purchase_tables():
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS suppliers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                state TEXT NOT NULL,
                gstin TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS purchase_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id INTEGER NOT NULL,
                supplier_invoice_number TEXT NOT NULL,
                material_id INTEGER NOT NULL,
                quantity REAL NOT NULL CHECK(quantity > 0),
                unit_rate_paise INTEGER NOT NULL CHECK(unit_rate_paise >= 0),
                gst_rate REAL NOT NULL DEFAULT 0,
                taxable_paise INTEGER NOT NULL,
                cgst_paise INTEGER NOT NULL DEFAULT 0,
                sgst_paise INTEGER NOT NULL DEFAULT 0,
                igst_paise INTEGER NOT NULL DEFAULT 0,
                total_paise INTEGER NOT NULL,
                purchase_date TEXT NOT NULL,
                notes TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(supplier_id) REFERENCES suppliers(id),
                FOREIGN KEY(material_id) REFERENCES materials(id),
                UNIQUE(supplier_id, supplier_invoice_number, material_id)
            )
        """)
        conn.commit()
    finally:
        conn.close()


initialize_purchase_tables()


# Configurable Bill of Materials (BOM) and production costing tables.
def initialize_production_tables():
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS production_bom (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                material_id INTEGER NOT NULL,
                quantity_per_batch REAL NOT NULL CHECK(quantity_per_batch >= 0),
                batch_output INTEGER NOT NULL CHECK(batch_output > 0),
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(product_id, material_id),
                FOREIGN KEY(product_id) REFERENCES products(id),
                FOREIGN KEY(material_id) REFERENCES materials(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS production_run_costs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL UNIQUE,
                material_cost_paise INTEGER NOT NULL DEFAULT 0,
                labour_cost_paise INTEGER NOT NULL DEFAULT 0,
                overhead_cost_paise INTEGER NOT NULL DEFAULT 0,
                total_cost_paise INTEGER NOT NULL DEFAULT 0,
                cost_per_packet_paise INTEGER NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(run_id) REFERENCES production_runs(id)
            )
        """)

        # Add the benchmark BOM once, without overwriting user-configured BOM lines.
        product = conn.execute("SELECT id FROM products WHERE name = 'Murukku'").fetchone()
        if product:
            product_id = product[0]
            benchmark = {
                'Wheat Flour': 40.0,
                'Cooking Oil': 10.0,
                'Spice Mix': 1.2,
                '200g Pouches': 200.0,
                'Cartons': 10.0
            }
            for material_name, quantity in benchmark.items():
                material = conn.execute(
                    "SELECT id FROM materials WHERE name = ?", (material_name,)
                ).fetchone()
                if material:
                    conn.execute("""
                        INSERT OR IGNORE INTO production_bom
                        (product_id, material_id, quantity_per_batch, batch_output)
                        VALUES (?, ?, ?, 200)
                    """, (product_id, material[0], quantity))
        conn.commit()
    finally:
        conn.close()


initialize_production_tables()


# ==========================================
# 2. DATABASE HELPERS
# ==========================================

def fetch_all(query, params=()):

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute(query, params)

        return cursor.fetchall()

    finally:
        conn.close()


def fetch_one(query, params=()):

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute(query, params)

        return cursor.fetchone()

    finally:
        conn.close()


def execute_query(query, params=()):

    conn = get_connection()

    try:
        cursor = conn.cursor()
        cursor.execute(query, params)
        conn.commit()

    finally:
        conn.close()


def get_materials():

    return fetch_all("""
        SELECT id, name, unit
        FROM materials
        ORDER BY name
    """)


def get_products():

    return fetch_all("""
        SELECT id, name, pack_size,
               selling_price_paise, gst_rate
        FROM products
        ORDER BY name
    """)


def rupees(paise):

    return f"₹{paise / 100:,.2f}"


# ==========================================
# 3. HTML TABLE DISPLAY
# Does not use pandas
# ==========================================



def show_table(rows, headers=None):
    """Render dictionaries, tuples, or lists as a readable HTML table."""
    if not rows:
        st.info("No records found.")
        return

    first_row = rows[0]

    if isinstance(first_row, dict):
        if headers is None:
            headers = list(first_row.keys())
        table_rows = [
            [row.get(header, "") for header in headers]
            for row in rows
        ]
    else:
        table_rows = [list(row) for row in rows]
        if headers is None:
            headers = [
                f"Column {index + 1}"
                for index in range(len(table_rows[0]))
            ]

    header_html = "".join(
        f"<th>{html.escape(str(header))}</th>"
        for header in headers
    )

    body_html = []
    for row in table_rows:
        cells = "".join(
            "<td>" + html.escape(str(value if value is not None else "")) + "</td>"
            for value in row
        )
        body_html.append(f"<tr>{cells}</tr>")

    table_html = (
        "<div style='width:100%; overflow-x:auto;'>"
        "<table style='width:100%; border-collapse:collapse; "
        "background:#ffffff; font-size:14px;'>"
        "<thead><tr style='background:#eaf1f8; text-align:left;'>"
        + header_html +
        "</tr></thead><tbody>"
        + "".join(body_html) +
        "</tbody></table></div>"
    )

    st.markdown(table_html, unsafe_allow_html=True)



# ==========================================
# 4. STOCK SUMMARY
# ==========================================

def get_stock_summary():

    rows = []

    for material_id, name, unit in get_materials():

        quantity = get_stock("MATERIAL", material_id)

        rows.append({
            "Item": name,
            "Category": "Raw Material",
            "Available Stock": round(quantity, 2),
            "Unit": unit
        })

    for product_id, name, pack_size, price, gst in get_products():

        quantity = get_stock("PRODUCT", product_id)

        rows.append({
            "Item": name,
            "Category": "Finished Product",
            "Available Stock": round(quantity, 2),
            "Unit": "packets"
        })

    return rows


# ==========================================
# 5. CSV EXPORT HELPER
# ==========================================

def make_csv(rows):

    if not rows:
        return ""

    output = io.StringIO()

    writer = csv.DictWriter(
        output,
        fieldnames=list(rows[0].keys())
    )

    writer.writeheader()
    writer.writerows(rows)

    return output.getvalue()


# ==========================================
# 6. CUSTOM DESIGN
# ==========================================

st.markdown("""
<style>

.stApp {
    background-color: #f5f7fb;
}

[data-testid="stSidebar"] {
    min-width: 270px;
    max-width: 270px;
    background-color: #10243a;
}

[data-testid="stSidebar"] * {
    color: white;
}

.block-container {
    padding-top: 2rem;
    padding-bottom: 2rem;
}

h1, h2, h3 {
    color: #17365d;
    line-height: 1.35;
    white-space: normal;
}

[data-testid="stMetric"] {
    background-color: white;
    border: 1px solid #e3e9f2;
    padding: 18px;
    border-radius: 12px;
}

div.stButton > button {
    background-color: #1769aa;
    color: white;
    border-radius: 8px;
    border: none;
    padding: 8px 18px;
}

div.stButton > button:hover {
    background-color: #104d80;
    color: white;
}

</style>
""", unsafe_allow_html=True)


# ==========================================
# 7. SIDEBAR NAVIGATION
# ==========================================

st.sidebar.title("🏭 SmartManufacture")

st.sidebar.caption(
    "Order-to-Audit Management"
)

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Sales & Orders",
        "Inventory",
        "Production",
        "Purchases",
        "Finance",
        "Payments",
        "Dispatch",
        "Reports"
    ]
)

st.sidebar.divider()

st.sidebar.caption(
    "Manufacturing Management System"
)


# ==========================================
# 8. DASHBOARD
# ==========================================

if page == "Dashboard":

    st.title("Owner Dashboard")
    st.write("A live overview of sales, collections, production and inventory.")

    # SALES AND COLLECTIONS
    invoice_summary = fetch_one("""
        SELECT COUNT(*), COALESCE(SUM(total_paise), 0)
        FROM invoices
    """)
    invoice_count = int(invoice_summary[0] or 0)
    invoiced_value = int(invoice_summary[1] or 0)

    payment_total = fetch_one("""
        SELECT COALESCE(SUM(amount_paise), 0) FROM payments
    """)[0] or 0
    payment_total = int(payment_total)
    outstanding_total = max(invoiced_value - payment_total, 0)

    order_count = fetch_one("SELECT COUNT(*) FROM sales_orders")[0] or 0
    pending_orders = fetch_one("""
        SELECT COUNT(*) FROM sales_orders WHERE status = 'Pending'
    """)[0] or 0
    approved_orders = fetch_one("""
        SELECT COUNT(*) FROM sales_orders WHERE status = 'Approved'
    """)[0] or 0
    invoiced_orders = fetch_one("""
        SELECT COUNT(*) FROM sales_orders WHERE status = 'Invoiced'
    """)[0] or 0
    dispatched_orders = fetch_one("""
        SELECT COUNT(*) FROM sales_orders WHERE status = 'Dispatched'
    """)[0] or 0

    total_production, average_yield = fetch_one("""
        SELECT COALESCE(SUM(actual_output), 0),
               COALESCE(AVG(
                   CASE WHEN expected_output > 0
                   THEN actual_output * 100.0 / expected_output END
               ), 0)
        FROM production_runs
    """)
    total_production = int(total_production or 0)
    average_yield = float(average_yield or 0)

    total_dispatch_quantity = fetch_one("""
        SELECT COALESCE(SUM(quantity), 0) FROM dispatches
    """)[0] or 0

    st.subheader("Business Snapshot")
    metric_cols = st.columns(4)
    metric_cols[0].metric("Total Orders", int(order_count))
    metric_cols[1].metric("Invoiced Sales", rupees(invoiced_value))
    metric_cols[2].metric("Payments Received", rupees(payment_total))
    metric_cols[3].metric("Outstanding", rupees(outstanding_total))

    second_cols = st.columns(4)
    second_cols[0].metric("Production Output", total_production)
    second_cols[1].metric("Average Yield", f"{average_yield:.1f}%")
    second_cols[2].metric("Dispatched Packets", int(total_dispatch_quantity))
    second_cols[3].metric("Invoices Created", invoice_count)

    st.divider()
    left, right = st.columns(2)

    with left:
        st.subheader("Order Pipeline")
        order_status_rows = [
            {"Status": "Pending", "Orders": int(pending_orders)},
            {"Status": "Approved", "Orders": int(approved_orders)},
            {"Status": "Invoiced", "Orders": int(invoiced_orders)},
            {"Status": "Dispatched", "Orders": int(dispatched_orders)}
        ]
        show_table(order_status_rows)

        st.subheader("Recent Orders")
        recent_orders = fetch_all("""
            SELECT so.id, c.name, p.name, so.quantity, so.status, so.created_at
            FROM sales_orders so
            JOIN customers c ON c.id = so.customer_id
            JOIN products p ON p.id = so.product_id
            ORDER BY so.id DESC LIMIT 8
        """)
        show_table([
            {"Order ID": r[0], "Customer": r[1], "Product": r[2],
             "Quantity": r[3], "Status": r[4], "Date": r[5]}
            for r in recent_orders
        ])

    with right:
        st.subheader("Sales Trend – Recent 6 Months")
        monthly_sales = fetch_all("""
            SELECT substr(created_at, 1, 7) AS sales_month,
                   COALESCE(SUM(total_paise), 0) AS sales_paise
            FROM invoices
            WHERE date(created_at) >= date('now', 'start of month', '-5 months')
            GROUP BY substr(created_at, 1, 7)
            ORDER BY sales_month
        """)
        if monthly_sales:
            max_sales = max(int(r[1] or 0) for r in monthly_sales) or 1
            trend_html = ["<div style='display:flex;flex-direction:column;gap:12px;'>"]
            for month, amount in monthly_sales:
                amount = int(amount or 0)
                width_pct = max(2, round(amount * 100 / max_sales))
                trend_html.append(
                    "<div><div style='display:flex;justify-content:space-between;gap:12px;font-size:13px;margin-bottom:4px;'><b>" + html.escape(str(month)) +
                    "</b><span>" + html.escape(rupees(amount)) + "</span></div>"
                    "<div style='height:12px;background:#e8eef6;border-radius:8px;overflow:hidden;'>"
                    "<div style='height:12px;width:" + str(width_pct) +
                    "%;background:#2878b8;border-radius:8px;'></div></div></div>"
                )
            trend_html.append("</div>")
            st.markdown("".join(trend_html), unsafe_allow_html=True)
        else:
            st.info("No invoices are available for the recent six-month period yet.")

        st.subheader("Production Performance")
        production_rows = fetch_all("""
            SELECT pr.id, p.name, pr.expected_output, pr.actual_output,
                   COALESCE(c.total_cost_paise, 0),
                   COALESCE(c.cost_per_packet_paise, 0), pr.created_at
            FROM production_runs pr
            JOIN products p ON p.id = pr.product_id
            LEFT JOIN production_run_costs c ON c.run_id = pr.id
            ORDER BY pr.id DESC LIMIT 8
        """)
        production_display = []
        for r in production_rows:
            yield_pct = (float(r[3]) / float(r[2]) * 100) if r[2] else 0
            production_display.append({
                "Run": r[0], "Product": r[1], "Expected": r[2],
                "Good Output": r[3], "Yield (%)": round(yield_pct, 2),
                "Total Cost": rupees(int(r[4] or 0)),
                "Cost / Packet": rupees(int(r[5] or 0)), "Date": r[6]
            })
        show_table(production_display)

    st.divider()
    stock_col, alerts_col = st.columns(2)

    with stock_col:
        st.subheader("Current Inventory")
        stock_rows = get_stock_summary()
        show_table(stock_rows)

    with alerts_col:
        st.subheader("Business Alerts")
        zero_stock = [
            item for item in stock_rows
            if float(item.get("Available Stock", 0) or 0) <= 0
        ]
        if zero_stock:
            for item in zero_stock:
                st.error(
                    f"{item['Item']} has no available stock. Replenishment or production may be required."
                )
        else:
            st.success("No inventory item currently has zero or negative stock.")

        overdue_balance_rows = fetch_all("""
            SELECT i.invoice_number, c.name, i.total_paise,
                   COALESCE(SUM(pay.amount_paise), 0) AS paid_paise,
                   i.created_at
            FROM invoices i
            JOIN sales_orders so ON so.id = i.order_id
            JOIN customers c ON c.id = so.customer_id
            LEFT JOIN payments pay ON pay.invoice_id = i.id
            GROUP BY i.id
            HAVING i.total_paise > COALESCE(SUM(pay.amount_paise), 0)
            ORDER BY i.created_at ASC
            LIMIT 8
        """)
        if overdue_balance_rows:
            st.caption("Invoices with an outstanding balance (oldest first)")
            show_table([
                {"Invoice": r[0], "Customer": r[1],
                 "Outstanding": rupees(int(r[2] or 0) - int(r[3] or 0)),
                 "Invoice Date": r[4]}
                for r in overdue_balance_rows
            ])
        else:
            st.success("All recorded invoices are fully paid.")

    st.caption(
        "Dashboard figures are calculated from the current database. "
        "Sales figures use generated invoices; collections use recorded payments."
    )

elif page == "Sales & Orders":

    st.title("Sales & Orders")

    st.write(
        "Create and manage customer orders."
    )

    customers = fetch_all("""
        SELECT id, name
        FROM customers
        ORDER BY name
    """)

    products = get_products()

    st.subheader("Create New Order")

    if not customers:

        st.warning("No customers available.")

    elif not products:

        st.warning("No products available.")

    else:

        customer_options = {
            name: customer_id
            for customer_id, name in customers
        }

        product_options = {
            name: product_id
            for product_id, name, pack_size, price, gst in products
        }

        with st.form("order_form"):

            customer_name = st.selectbox(
                "Select Customer",
                list(customer_options.keys())
            )

            product_name = st.selectbox(
                "Select Product",
                list(product_options.keys())
            )

            quantity = st.number_input(
                "Order Quantity",
                min_value=1,
                step=1
            )

            submitted = st.form_submit_button(
                "Create Order"
            )

            if submitted:

                execute_query("""
                    INSERT INTO sales_orders
                    (customer_id, product_id, quantity, status)
                    VALUES (?, ?, ?, 'Pending')
                """, (
                    customer_options[customer_name],
                    product_options[product_name],
                    quantity
                ))

                st.success("Order created successfully!")

                st.rerun()

    st.divider()

    # ALL ORDERS

    st.subheader("All Customer Orders")

    orders = fetch_all("""
        SELECT so.id, c.name, p.name,
               so.quantity, so.status, so.created_at
        FROM sales_orders so
        JOIN customers c ON so.customer_id = c.id
        JOIN products p ON so.product_id = p.id
        ORDER BY so.id DESC
    """)

    order_data = []

    for row in orders:

        order_data.append({
            "Order ID": row[0],
            "Customer": row[1],
            "Product": row[2],
            "Quantity": row[3],
            "Status": row[4],
            "Created At": row[5]
        })

    show_table(order_data)

    st.divider()

    # ADMIN APPROVAL

    st.subheader("Admin Order Approval")

    pending_orders = fetch_all("""
        SELECT so.id, c.name, p.name, so.quantity
        FROM sales_orders so
        JOIN customers c ON so.customer_id = c.id
        JOIN products p ON so.product_id = p.id
        WHERE so.status = 'Pending'
        ORDER BY so.id
    """)

    if pending_orders:

        order_options = {
            f"Order #{row[0]} - {row[1]} - {row[2]} ({row[3]} packets)": row[0]
            for row in pending_orders
        }

        selected_order = st.selectbox(
            "Select Pending Order",
            list(order_options.keys())
        )

        col1, col2 = st.columns(2)

        with col1:

            if st.button("Approve Order"):

                execute_query("""
                    UPDATE sales_orders
                    SET status = 'Approved'
                    WHERE id = ?
                """, (order_options[selected_order],))

                st.success("Order approved!")

                st.rerun()

        with col2:

            if st.button("Reject Order"):

                execute_query("""
                    UPDATE sales_orders
                    SET status = 'Rejected'
                    WHERE id = ?
                """, (order_options[selected_order],))

                st.warning("Order rejected.")

                st.rerun()

    else:

        st.info("There are no pending orders.")


# ==========================================
# 10. INVENTORY
# ==========================================

elif page == "Inventory":

    st.title("Inventory Management")

    st.write(
        "Monitor raw materials and finished product stock."
    )

    st.subheader("Current Stock")

    show_table(get_stock_summary())

    st.divider()

    st.divider()
    st.info(
        "To receive new raw materials, use Purchases in the sidebar. "
        "The Purchases page records supplier details, invoice number, unit rate, "
        "GST and updates the stock ledger together."
    )


# ==========================================
# 11. PRODUCTION
# ==========================================

elif page == "Production":

    st.title("Production Management")
    st.write(
        "Configure product recipes (BOM), record material consumption, "
        "calculate production cost and monitor the 3% variance tolerance."
    )

    products = get_products()
    materials = get_materials()

    if not products or not materials:
        st.warning("Products or materials are missing from the database.")
    else:
        product_map = {
            f"{name} ({pack_size or 'No pack size'})": product_id
            for product_id, name, pack_size, price, gst in products
        }
        material_map = {
            f"{name} ({unit})": (material_id, name, unit)
            for material_id, name, unit in materials
        }

        # ------------------------------
        # BOM CONFIGURATION
        # ------------------------------
        st.subheader("1. Bill of Materials (BOM) Configuration")
        st.caption(
            "A BOM defines the material quantity needed for a standard production batch. "
            "The default Murukku recipe is 200 packets."
        )

        with st.expander("Add or update a BOM material", expanded=False):
            with st.form("bom_config_form"):
                bom_product_label = st.selectbox(
                    "Product", list(product_map.keys()), key="bom_product"
                )
                bom_material_label = st.selectbox(
                    "Material", list(material_map.keys()), key="bom_material"
                )
                bom_quantity = st.number_input(
                    "Material quantity for the batch", min_value=0.0, value=1.0, step=0.1,
                    key="bom_quantity"
                )
                bom_batch_output = st.number_input(
                    "Standard batch output (packets)", min_value=1, value=200, step=1,
                    key="bom_batch_output"
                )
                save_bom = st.form_submit_button("Save BOM Line")

                if save_bom:
                    selected_product_id = product_map[bom_product_label]
                    selected_material_id = material_map[bom_material_label][0]
                    conn = get_connection()
                    try:
                        conn.execute("""
                            INSERT INTO production_bom
                            (product_id, material_id, quantity_per_batch, batch_output, updated_at)
                            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                            ON CONFLICT(product_id, material_id) DO UPDATE SET
                                quantity_per_batch = excluded.quantity_per_batch,
                                batch_output = excluded.batch_output,
                                updated_at = CURRENT_TIMESTAMP
                        """, (selected_product_id, selected_material_id, bom_quantity, bom_batch_output))
                        conn.commit()
                        st.success("BOM line saved successfully.")
                    except Exception as error:
                        conn.rollback()
                        st.error(f"Could not save BOM: {error}")
                    finally:
                        conn.close()
                    st.rerun()

        selected_bom_product_label = st.selectbox(
            "View BOM for", list(product_map.keys()), key="view_bom_product"
        )
        selected_bom_product_id = product_map[selected_bom_product_label]
        bom_rows = fetch_all("""
            SELECT m.name, m.unit, b.quantity_per_batch, b.batch_output
            FROM production_bom b
            JOIN materials m ON m.id = b.material_id
            WHERE b.product_id = ?
            ORDER BY m.name
        """, (selected_bom_product_id,))
        bom_display = [
            {
                "Material": row[0],
                "Unit": row[1],
                "Quantity per batch": row[2],
                "Batch output": row[3]
            } for row in bom_rows
        ]
        if bom_display:
            show_table(bom_display)
        else:
            st.info("No BOM configured for this product. Add BOM lines above before recording production.")

        st.divider()

        # ------------------------------
        # RECORD PRODUCTION RUN
        # ------------------------------
        st.subheader("2. Record Production Run")
        production_product_label = st.selectbox(
            "Production product", list(product_map.keys()), key="production_product"
        )
        production_product_id = product_map[production_product_label]
        run_bom = fetch_all("""
            SELECT b.material_id, m.name, m.unit, b.quantity_per_batch, b.batch_output
            FROM production_bom b
            JOIN materials m ON m.id = b.material_id
            WHERE b.product_id = ?
            ORDER BY m.name
        """, (production_product_id,))

        if not run_bom:
            st.warning("Configure at least one BOM line for this product before recording a production run.")
        else:
            with st.form("production_form"):
                expected_output = st.number_input(
                    "Expected output (packets)", min_value=1, value=200, step=1
                )
                actual_output = st.number_input(
                    "Actual good output (packets)", min_value=0, value=188, step=1
                )
                damaged_pouches = st.number_input(
                    "Damaged pouches (pieces)", min_value=0, value=6, step=1
                )

                st.markdown("**Actual material consumption**")
                st.caption("Expected quantities are calculated from the selected product's BOM. Adjust actual quantities to record wastage or variance.")
                actual_materials = {}
                expected_materials = {}
                for material_id, material_name, unit, per_batch, batch_output in run_bom:
                    expected_qty = float(per_batch) * float(expected_output) / float(batch_output)
                    expected_materials[material_id] = expected_qty
                    default_actual = expected_qty
                    if material_name == "200g Pouches":
                        default_actual = float(actual_output + damaged_pouches)
                    actual_materials[material_id] = st.number_input(
                        f"{material_name} used ({unit})",
                        min_value=0.0,
                        value=float(default_actual),
                        step=0.1 if unit in ("kg", "L") else 1.0,
                        key=f"actual_material_{material_id}"
                    )

                labour_cost = st.number_input(
                    "Labour cost (₹)", min_value=0.0, value=1200.0, step=50.0
                )
                overhead_cost = st.number_input(
                    "Gas / power / other overhead (₹)", min_value=0.0, value=600.0, step=50.0
                )
                production_notes = st.text_input("Production notes (optional)")
                save_production = st.form_submit_button("Save Production Run")

                if save_production:
                    if actual_output > expected_output:
                        st.error("Actual good output cannot exceed expected output.")
                    elif actual_output <= 0:
                        st.error("Actual good output must be greater than zero.")
                    else:
                        conn = get_connection()
                        try:
                            cursor = conn.cursor()
                            cursor.execute("BEGIN IMMEDIATE")
                            insufficient = []
                            for material_id, material_name, unit, per_batch, batch_output in run_bom:
                                cursor.execute("""
                                    SELECT COALESCE(SUM(CASE
                                        WHEN transaction_type IN ('OPENING','PURCHASE','PRODUCTION_IN') THEN quantity
                                        WHEN transaction_type IN ('ISSUE','SALE','DAMAGE','ADJUSTMENT_OUT') THEN -quantity
                                        ELSE 0 END), 0)
                                    FROM stock_ledger
                                    WHERE item_type = 'MATERIAL' AND item_id = ?
                                """, (material_id,))
                                available = float(cursor.fetchone()[0] or 0)
                                needed = float(actual_materials[material_id])
                                if needed > available:
                                    insufficient.append(
                                        f"{material_name}: need {needed:g} {unit}, available {available:g} {unit}"
                                    )

                            if insufficient:
                                conn.rollback()
                                st.error("Insufficient material stock. Production was not saved.")
                                for message in insufficient:
                                    st.write("• " + message)
                            else:
                                # Keep legacy columns populated for compatibility with existing reports.
                                used_by_name = {row[1]: float(actual_materials[row[0]]) for row in run_bom}
                                cursor.execute("""
                                    INSERT INTO production_runs
                                    (product_id, expected_output, actual_output, flour_used, oil_used,
                                     spice_used, damaged_pouches, cartons_used)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """, (
                                    production_product_id, int(expected_output), int(actual_output),
                                    used_by_name.get("Wheat Flour", 0.0),
                                    used_by_name.get("Cooking Oil", 0.0),
                                    used_by_name.get("Spice Mix", 0.0),
                                    int(damaged_pouches),
                                    int(round(used_by_name.get("Cartons", 0.0)))
                                ))
                                run_id = cursor.lastrowid
                                reference = f"PRODUCTION-{run_id}"

                                for material_id, material_name, unit, per_batch, batch_output in run_bom:
                                    quantity = float(actual_materials[material_id])
                                    if quantity > 0:
                                        cursor.execute("""
                                            INSERT INTO stock_ledger
                                            (item_type, item_id, transaction_type, quantity, reference)
                                            VALUES ('MATERIAL', ?, 'ISSUE', ?, ?)
                                        """, (material_id, quantity, reference))

                                cursor.execute("""
                                    INSERT INTO stock_ledger
                                    (item_type, item_id, transaction_type, quantity, reference)
                                    VALUES ('PRODUCT', ?, 'PRODUCTION_IN', ?, ?)
                                """, (production_product_id, int(actual_output), reference))

                                # Use the most recent recorded purchase rate for each material.
                                material_cost_paise = 0
                                materials_without_purchase_rate = []
                                for material_id, material_name, unit, per_batch, batch_output in run_bom:
                                    cursor.execute("""
                                        SELECT unit_rate_paise FROM purchase_entries
                                        WHERE material_id = ? ORDER BY purchase_date DESC, id DESC LIMIT 1
                                    """, (material_id,))
                                    rate_row = cursor.fetchone()
                                    unit_rate = int(rate_row[0]) if rate_row else 0
                                    if rate_row is None and float(actual_materials[material_id]) > 0:
                                        materials_without_purchase_rate.append(material_name)
                                    material_cost_paise += round(float(actual_materials[material_id]) * unit_rate)

                                labour_paise = round(float(labour_cost) * 100)
                                overhead_paise = round(float(overhead_cost) * 100)
                                total_cost_paise = material_cost_paise + labour_paise + overhead_paise
                                cost_per_packet_paise = round(total_cost_paise / int(actual_output)) if actual_output else 0
                                cursor.execute("""
                                    INSERT INTO production_run_costs
                                    (run_id, material_cost_paise, labour_cost_paise, overhead_cost_paise,
                                     total_cost_paise, cost_per_packet_paise)
                                    VALUES (?, ?, ?, ?, ?, ?)
                                """, (run_id, material_cost_paise, labour_paise, overhead_paise,
                                      total_cost_paise, cost_per_packet_paise))
                                conn.commit()
                                st.success(f"Production run #{run_id} saved successfully.")
                                st.info(f"Estimated total production cost: ₹{total_cost_paise / 100:,.2f} | Cost per good packet: ₹{cost_per_packet_paise / 100:,.2f}")
                                if materials_without_purchase_rate:
                                    st.warning(
                                        "No purchase rate was found for: "
                                        + ", ".join(materials_without_purchase_rate)
                                        + ". Their material cost is currently treated as ₹0. Record purchases with unit rates for more complete costing."
                                    )

                                # Report material and yield variances against the configured BOM.
                                yield_variance = ((float(actual_output) - float(expected_output)) / float(expected_output)) * 100
                                alerts = []
                                if yield_variance < -3:
                                    alerts.append(f"Yield variance is {yield_variance:.2f}% (below the -3% tolerance).")
                                for material_id, material_name, unit, per_batch, batch_output in run_bom:
                                    expected_qty = expected_materials[material_id]
                                    actual_qty = float(actual_materials[material_id])
                                    if expected_qty > 0:
                                        variance_pct = ((actual_qty - expected_qty) / expected_qty) * 100
                                        if variance_pct > 3:
                                            alerts.append(f"{material_name} over-consumption is {variance_pct:.2f}% (above the 3% tolerance).")
                                if alerts:
                                    for alert in alerts:
                                        st.warning(alert)
                                elif yield_variance >= -3:
                                    st.success("Production is within the configured 3% variance tolerance.")
                        except Exception as error:
                            conn.rollback()
                            st.error(f"Could not save production: {error}")
                        finally:
                            conn.close()

        st.divider()

        # ------------------------------
        # COSTING AND VARIANCE HISTORY
        # ------------------------------
        st.subheader("3. Production Costing & Variance History")
        cost_rows = fetch_all("""
            SELECT pr.id, p.name, pr.expected_output, pr.actual_output,
                   COALESCE(c.material_cost_paise, 0),
                   COALESCE(c.labour_cost_paise, 0),
                   COALESCE(c.overhead_cost_paise, 0),
                   COALESCE(c.total_cost_paise, 0),
                   COALESCE(c.cost_per_packet_paise, 0), pr.created_at
            FROM production_runs pr
            JOIN products p ON p.id = pr.product_id
            LEFT JOIN production_run_costs c ON c.run_id = pr.id
            ORDER BY pr.id DESC
        """)
        cost_history = []
        for row in cost_rows:
            expected, actual = row[2], row[3]
            yield_variance = ((actual - expected) / expected * 100) if expected else 0
            cost_history.append({
                "Run ID": row[0], "Product": row[1],
                "Expected Output": expected, "Good Output": actual,
                "Yield Variance (%)": round(yield_variance, 2),
                "Material Cost": f"₹{row[4] / 100:,.2f}",
                "Labour Cost": f"₹{row[5] / 100:,.2f}",
                "Overhead": f"₹{row[6] / 100:,.2f}",
                "Total Cost": f"₹{row[7] / 100:,.2f}",
                "Cost / Packet": f"₹{row[8] / 100:,.2f}",
                "Date": row[9]
            })
        if cost_history:
            show_table(cost_history)
        else:
            st.info("No production runs recorded yet.")

        st.subheader("3% Variance Alerts")
        variance_alerts = []
        for row in cost_rows:
            if row[2]:
                variance = ((row[3] - row[2]) / row[2]) * 100
                if variance < -3:
                    variance_alerts.append({
                        "Run ID": row[0], "Product": row[1],
                        "Yield Variance (%)": round(variance, 2),
                        "Alert": "Yield below 3% tolerance"
                    })
        if variance_alerts:
            show_table(variance_alerts)
        else:
            st.success("No recorded production yield breaches the 3% tolerance.")


# ==========================================
# 12. PURCHASES
# ==========================================

elif page == "Purchases":

    st.title("Purchase Management")
    st.write(
        "Record supplier invoices, material receipts, purchase rates and input GST. "
        "Every confirmed purchase updates the stock ledger automatically."
    )

    materials = get_materials()
    if not materials:
        st.warning("Create material records before recording purchases.")
    else:
        material_options = {
            f"{name} ({unit})": (material_id, unit)
            for material_id, name, unit in materials
        }

        st.subheader("Record New Purchase")
        st.caption(
            "Enter one material line per supplier invoice. If an invoice contains multiple materials, submit one entry per material "
            "using the same supplier invoice number. A supplier invoice cannot "
            "repeat the same material line twice."
        )

        with st.form("detailed_purchase_form"):
            col1, col2 = st.columns(2)
            with col1:
                supplier_name = st.text_input("Supplier Name", placeholder="Example: ABC Foods Supplier")
                supplier_state = st.selectbox(
                    "Supplier State",
                    ["Tamil Nadu", "Karnataka", "Kerala", "Andhra Pradesh", "Telangana", "Other"]
                )
                supplier_gstin = st.text_input("Supplier GSTIN (optional)", placeholder="15-character GSTIN")
                supplier_invoice = st.text_input("Supplier Invoice Number", placeholder="Example: SUP-INV-001")
            with col2:
                purchase_date = st.date_input("Purchase Date", value=date.today())
                selected_material = st.selectbox("Material", list(material_options.keys()))
                quantity_received = st.number_input("Quantity Received", min_value=0.01, value=1.0, step=1.0)
                unit_rate_rupees = st.number_input("Rate per Unit (₹, before GST)", min_value=0.0, value=45.0, step=1.0)
                purchase_gst_rate = st.number_input("GST Rate (%)", min_value=0.0, max_value=100.0, value=5.0, step=0.5)
            purchase_notes = st.text_input("Notes (optional)", placeholder="Batch number, delivery note, etc.")
            save_purchase = st.form_submit_button("Save Purchase & Update Stock")

        if save_purchase:
            material_id, material_unit = material_options[selected_material]
            clean_supplier = supplier_name.strip()
            clean_invoice = supplier_invoice.strip()
            clean_gstin = supplier_gstin.strip().upper()

            if not clean_supplier:
                st.error("Enter the supplier name.")
            elif not clean_invoice:
                st.error("Enter the supplier invoice number.")
            elif clean_gstin and len(clean_gstin) != 15:
                st.error("GSTIN must contain 15 characters, or leave it blank.")
            else:
                taxable_paise = int(round(quantity_received * round(unit_rate_rupees * 100)))
                total_gst_paise = int(round(taxable_paise * purchase_gst_rate / 100))
                is_intrastate = supplier_state.strip().lower() == "tamil nadu"
                cgst_paise = total_gst_paise // 2 if is_intrastate else 0
                sgst_paise = total_gst_paise - cgst_paise if is_intrastate else 0
                igst_paise = 0 if is_intrastate else total_gst_paise
                total_paise = taxable_paise + total_gst_paise

                conn = get_connection()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    cursor = conn.cursor()
                    cursor.execute("""
                        INSERT INTO suppliers (name, state, gstin)
                        VALUES (?, ?, ?)
                        ON CONFLICT(name) DO UPDATE SET
                            state = excluded.state,
                            gstin = excluded.gstin
                    """, (clean_supplier, supplier_state, clean_gstin or None))
                    cursor.execute("SELECT id FROM suppliers WHERE name = ?", (clean_supplier,))
                    supplier_id = cursor.fetchone()[0]

                    cursor.execute("""
                        INSERT INTO purchase_entries (
                            supplier_id, supplier_invoice_number, material_id,
                            quantity, unit_rate_paise, gst_rate, taxable_paise,
                            cgst_paise, sgst_paise, igst_paise, total_paise,
                            purchase_date, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        supplier_id, clean_invoice, material_id,
                        float(quantity_received), int(round(unit_rate_rupees * 100)),
                        float(purchase_gst_rate), taxable_paise,
                        cgst_paise, sgst_paise, igst_paise, total_paise,
                        purchase_date.isoformat(), purchase_notes.strip() or None
                    ))
                    purchase_id = cursor.lastrowid
                    purchase_reference = f"PURCHASE-{purchase_id:05d}"
                    cursor.execute("""
                        INSERT INTO stock_ledger (
                            item_type, item_id, transaction_type, quantity, reference
                        ) VALUES ('MATERIAL', ?, 'PURCHASE', ?, ?)
                    """, (material_id, float(quantity_received), purchase_reference))
                    conn.commit()
                    st.success(
                        f"Purchase {clean_invoice} saved. {quantity_received:g} "
                        f"{material_unit} of {selected_material.split(' (')[0]} added to stock. "
                        f"Invoice total: {rupees(total_paise)}."
                    )
                    st.rerun()
                except sqlite3.IntegrityError as error:
                    conn.rollback()
                    if "supplier_invoice_number" in str(error).lower():
                        st.error("That supplier invoice already contains this material. Use a different material line or check the existing entry.")
                    else:
                        st.error(f"Could not save purchase: {error}")
                except Exception as error:
                    conn.rollback()
                    st.error(f"Purchase failed: {error}")
                finally:
                    conn.close()

    st.divider()
    st.subheader("Purchase Register")
    detailed_rows = fetch_all("""
        SELECT pe.id, s.name, s.state, s.gstin,
               pe.supplier_invoice_number, m.name, m.unit,
               pe.quantity, pe.unit_rate_paise, pe.gst_rate,
               pe.taxable_paise, pe.cgst_paise, pe.sgst_paise,
               pe.igst_paise, pe.total_paise, pe.purchase_date,
               pe.notes
        FROM purchase_entries pe
        JOIN suppliers s ON s.id = pe.supplier_id
        JOIN materials m ON m.id = pe.material_id
        ORDER BY pe.id DESC
    """)

    purchase_display = []
    for row in detailed_rows:
        purchase_display.append({
            "Entry ID": row[0],
            "Supplier": row[1],
            "Supplier State": row[2],
            "Supplier GSTIN": row[3] or "-",
            "Invoice Number": row[4],
            "Material": row[5],
            "Quantity": f"{row[7]:g} {row[6]}",
            "Rate per Unit": rupees(row[8]),
            "GST Rate (%)": row[9],
            "Taxable Value": rupees(row[10]),
            "CGST": rupees(row[11]),
            "SGST": rupees(row[12]),
            "IGST": rupees(row[13]),
            "Invoice Total": rupees(row[14]),
            "Purchase Date": row[15],
            "Notes": row[16] or "-"
        })
    show_table(purchase_display)

    if purchase_display:
        st.download_button(
            "Download Purchase Register CSV",
            data=make_csv(purchase_display),
            file_name="detailed_purchase_register.csv",
            mime="text/csv",
            key="detailed_purchase_csv"
        )

    st.subheader("Legacy Manual Stock Receipts")
    st.caption(
        "Older stock receipts entered through Inventory are shown separately. "
        "They do not contain supplier, rate or GST details. Use the form above "
        "for all new supplier purchases."
    )
    legacy_rows = fetch_all("""
        SELECT sl.id, m.name, m.unit, sl.quantity, sl.reference, sl.created_at
        FROM stock_ledger sl
        JOIN materials m ON m.id = sl.item_id
        WHERE sl.item_type = 'MATERIAL'
          AND sl.transaction_type = 'PURCHASE'
          AND (sl.reference IS NULL OR sl.reference NOT LIKE 'PURCHASE-%')
        ORDER BY sl.id DESC
    """)
    legacy_display = [
        {
            "Ledger Entry": row[0],
            "Material": row[1],
            "Quantity": f"{row[3]:g} {row[2]}",
            "Reference": row[4] or "-",
            "Date": row[5]
        }
        for row in legacy_rows
    ]
    show_table(legacy_display)


# ==========================================
# 13. FINANCE & GST INVOICES
# ==========================================

elif page == "Finance":

    st.title("Finance & GST Invoices")

    st.write(
        "Generate GST invoices for approved customer orders."
    )

    approved_orders = fetch_all("""
        SELECT so.id, c.name, c.state, p.name,
               so.quantity, p.selling_price_paise, p.gst_rate
        FROM sales_orders so
        JOIN customers c ON so.customer_id = c.id
        JOIN products p ON so.product_id = p.id
        LEFT JOIN invoices i ON i.order_id = so.id
        WHERE so.status = 'Approved'
          AND i.id IS NULL
        ORDER BY so.id
    """)

    st.subheader("Generate Invoice")

    if approved_orders:

        order_options = {
            f"Order #{row[0]} - {row[1]} - {row[3]} ({row[4]} packets)": row
            for row in approved_orders
        }

        selected_label = st.selectbox(
            "Select Approved Order",
            list(order_options.keys())
        )

        order = order_options[selected_label]

        order_id = order[0]
        customer_name = order[1]
        customer_state = order[2]
        product_name = order[3]
        quantity = order[4]
        unit_price_paise = order[5]
        gst_rate = order[6]

        taxable_paise = quantity * unit_price_paise

        gst_paise = round(
            taxable_paise * gst_rate / 100
        )

        factory_state = "Tamil Nadu"

        if customer_state.strip().lower() == factory_state.lower():

            cgst_paise = gst_paise // 2
            sgst_paise = gst_paise - cgst_paise
            igst_paise = 0

        else:

            cgst_paise = 0
            sgst_paise = 0
            igst_paise = gst_paise

        total_paise = (
            taxable_paise
            + cgst_paise
            + sgst_paise
            + igst_paise
        )

        st.divider()

        st.subheader("Invoice Preview")

        col1, col2 = st.columns(2)

        with col1:

            st.write("**Customer:**", customer_name)
            st.write("**Customer State:**", customer_state)
            st.write("**Product:**", product_name)

        with col2:

            st.write("**Order ID:**", order_id)
            st.write("**Quantity:**", quantity)
            st.write("**GST Rate:**", f"{gst_rate}%")

        st.divider()

        st.write(
            "Taxable Amount:",
            rupees(taxable_paise)
        )

        if igst_paise > 0:

            st.write(
                "IGST:",
                rupees(igst_paise)
            )

        else:

            st.write(
                "CGST:",
                rupees(cgst_paise)
            )

            st.write(
                "SGST:",
                rupees(sgst_paise)
            )

        st.markdown(
            f"### Invoice Total: {rupees(total_paise)}"
        )

        if st.button("Generate GST Invoice"):

            conn = get_connection()

            try:

                cursor = conn.cursor()

                invoice_number = f"INV-{order_id:04d}"

                cursor.execute("""
                    INSERT INTO invoices
                    (
                        invoice_number,
                        order_id,
                        taxable_paise,
                        cgst_paise,
                        sgst_paise,
                        igst_paise,
                        total_paise
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    invoice_number,
                    order_id,
                    taxable_paise,
                    cgst_paise,
                    sgst_paise,
                    igst_paise,
                    total_paise
                ))

                cursor.execute("""
                    UPDATE sales_orders
                    SET status = 'Invoiced'
                    WHERE id = ?
                """, (order_id,))

                conn.commit()

                st.success(
                    f"Invoice {invoice_number} generated successfully!"
                )

            except sqlite3.IntegrityError:

                conn.rollback()

                st.error(
                    "An invoice already exists for this order."
                )

            except Exception as error:

                conn.rollback()

                st.error(
                    f"Invoice generation failed: {error}"
                )

            finally:

                conn.close()

            st.rerun()

    else:

        st.info(
            "No approved orders are waiting for invoices."
        )

    st.divider()

    st.subheader("Generated Invoice History")

    invoices = fetch_all("""
        SELECT i.invoice_number,
               c.name,
               so.id,
               i.taxable_paise,
               i.cgst_paise,
               i.sgst_paise,
               i.igst_paise,
               i.total_paise,
               i.created_at
        FROM invoices i
        JOIN sales_orders so ON i.order_id = so.id
        JOIN customers c ON so.customer_id = c.id
        ORDER BY i.id DESC
    """)

    invoice_data = []

    for row in invoices:

        invoice_data.append({
            "Invoice Number": row[0],
            "Customer": row[1],
            "Order ID": row[2],
            "Taxable Amount": rupees(row[3]),
            "CGST": rupees(row[4]),
            "SGST": rupees(row[5]),
            "IGST": rupees(row[6]),
            "Total": rupees(row[7]),
            "Date": row[8]
        })

    show_table(invoice_data)




# ==========================================
# 14. PAYMENTS & OUTSTANDING BALANCES
# ==========================================

elif page == "Payments":

    st.title("Payments & Outstanding Balances")
    st.write(
        "Record customer payments, track invoice balances, "
        "and review payment history."
    )

    # Invoice-wise payment summary. All amounts are stored in paise.
    invoice_balances = fetch_all("""
        SELECT
            i.id,
            i.invoice_number,
            so.id,
            c.name,
            i.total_paise,
            COALESCE(SUM(pm.amount_paise), 0) AS paid_paise,
            i.total_paise - COALESCE(SUM(pm.amount_paise), 0) AS outstanding_paise
        FROM invoices i
        JOIN sales_orders so ON so.id = i.order_id
        JOIN customers c ON c.id = so.customer_id
        LEFT JOIN payments pm ON pm.invoice_id = i.id
        GROUP BY i.id, i.invoice_number, so.id, c.name, i.total_paise
        ORDER BY i.id DESC
    """)

    st.subheader("Invoice Payment Summary")

    if invoice_balances:
        summary_rows = []
        for row in invoice_balances:
            summary_rows.append({
                "Invoice": row[1],
                "Order ID": row[2],
                "Customer": row[3],
                "Invoice Amount": rupees(row[4]),
                "Paid": rupees(row[5]),
                "Outstanding": rupees(row[6])
            })
        show_table(summary_rows)

        total_invoiced = sum(int(row[4]) for row in invoice_balances)
        total_paid = sum(int(row[5]) for row in invoice_balances)
        total_outstanding = sum(int(row[6]) for row in invoice_balances)

        metric1, metric2, metric3 = st.columns(3)
        metric1.metric("Total Invoiced", rupees(total_invoiced))
        metric2.metric("Payments Received", rupees(total_paid))
        metric3.metric("Total Outstanding", rupees(total_outstanding))

    else:
        st.info("No invoices are available. Generate an invoice in the Finance page first.")

    st.divider()
    st.subheader("Record Customer Payment")

    unpaid_invoices = [row for row in invoice_balances if int(row[6]) > 0]

    if unpaid_invoices:
        invoice_options = {
            f"{row[1]} — {row[3]} — Outstanding {rupees(row[6])}": row
            for row in unpaid_invoices
        }

        selected_invoice_label = st.selectbox(
            "Select invoice",
            list(invoice_options.keys()),
            key="payment_invoice_select"
        )
        selected_invoice = invoice_options[selected_invoice_label]

        invoice_id = int(selected_invoice[0])
        invoice_number = selected_invoice[1]
        order_id = int(selected_invoice[2])
        customer_name = selected_invoice[3]
        invoice_total = int(selected_invoice[4])
        already_paid = int(selected_invoice[5])
        outstanding = int(selected_invoice[6])

        col1, col2, col3 = st.columns(3)
        col1.metric("Invoice Total", rupees(invoice_total))
        col2.metric("Already Paid", rupees(already_paid))
        col3.metric("Balance Due", rupees(outstanding))

        with st.form("record_payment_form"):
            payment_amount = st.number_input(
                "Payment amount (₹)",
                min_value=0.01,
                max_value=outstanding / 100,
                value=min(4000.00, outstanding / 100),
                step=100.00,
                format="%.2f"
            )
            payment_mode = st.selectbox(
                "Payment mode",
                ["Cash", "UPI", "Bank Transfer", "Cheque"]
            )
            payment_date = st.date_input(
                "Payment date",
                value=date.today()
            )
            payment_reference = st.text_input(
                "Transaction / cheque reference (optional)"
            )
            payment_notes = st.text_input(
                "Notes (optional)",
                placeholder="e.g. Part payment received"
            )
            save_payment = st.form_submit_button("Record Payment")

        if save_payment:
            amount_paise = int(round(float(payment_amount) * 100))

            if amount_paise <= 0:
                st.error("Enter a payment amount greater than zero.")
            elif amount_paise > outstanding:
                st.error("Payment cannot exceed the outstanding balance.")
            else:
                conn = get_connection()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    cursor = conn.cursor()

                    cursor.execute("""
                        SELECT i.total_paise,
                               COALESCE(SUM(pm.amount_paise), 0)
                        FROM invoices i
                        LEFT JOIN payments pm ON pm.invoice_id = i.id
                        WHERE i.id = ?
                        GROUP BY i.id, i.total_paise
                    """, (invoice_id,))
                    latest_balance = cursor.fetchone()

                    if latest_balance is None:
                        raise ValueError("The selected invoice could not be found.")

                    latest_outstanding = int(latest_balance[0]) - int(latest_balance[1])

                    if amount_paise > latest_outstanding:
                        raise ValueError(
                            "The outstanding balance changed. Refresh the page "
                            "and enter an amount within the latest balance."
                        )

                    cursor.execute("""
                        INSERT INTO payments
                        (invoice_id, amount_paise, payment_mode, payment_date, reference, notes)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        invoice_id,
                        amount_paise,
                        payment_mode,
                        payment_date.isoformat(),
                        payment_reference.strip() or None,
                        payment_notes.strip() or None
                    ))

                    conn.commit()
                    st.success(
                        f"Payment of {rupees(amount_paise)} recorded for "
                        f"{customer_name} ({invoice_number})."
                    )
                    st.rerun()

                except Exception as error:
                    conn.rollback()
                    st.error(f"Could not record payment: {error}")
                finally:
                    conn.close()
    else:
        st.info("There are no outstanding invoices to receive payment for.")

    st.divider()
    st.subheader("Payment History")

    payment_history = fetch_all("""
        SELECT
            pm.id,
            i.invoice_number,
            c.name,
            pm.amount_paise,
            pm.payment_mode,
            pm.payment_date,
            pm.reference,
            pm.notes
        FROM payments pm
        JOIN invoices i ON i.id = pm.invoice_id
        JOIN sales_orders so ON so.id = i.order_id
        JOIN customers c ON c.id = so.customer_id
        ORDER BY pm.id DESC
    """)

    history_rows = [
        {
            "Payment ID": row[0],
            "Invoice": row[1],
            "Customer": row[2],
            "Amount": rupees(row[3]),
            "Mode": row[4],
            "Payment Date": row[5],
            "Reference": row[6] or "-",
            "Notes": row[7] or "-"
        }
        for row in payment_history
    ]
    show_table(history_rows)


# ==========================================
# 15. DISPATCH MANAGEMENT
# ==========================================

elif page == "Dispatch":

    st.title("Dispatch Management")
    st.write(
        "Dispatch invoiced orders, record delivery details, "
        "and update finished-product stock automatically."
    )

    pending_dispatches = fetch_all("""
        SELECT
            so.id,
            c.name,
            p.name,
            so.quantity,
            i.invoice_number,
            p.id
        FROM sales_orders so
        JOIN customers c ON c.id = so.customer_id
        JOIN products p ON p.id = so.product_id
        JOIN invoices i ON i.order_id = so.id
        LEFT JOIN dispatches d ON d.order_id = so.id
        WHERE so.status = 'Invoiced'
          AND d.id IS NULL
        ORDER BY so.id
    """)

    st.subheader("Orders Ready for Dispatch")

    if pending_dispatches:
        pending_display = [
            {
                "Order ID": row[0],
                "Customer": row[1],
                "Product": row[2],
                "Quantity": row[3],
                "Invoice": row[4]
            }
            for row in pending_dispatches
        ]
        show_table(pending_display)

        order_options = {
            f"Order #{row[0]} — {row[1]} — {row[2]} ({row[3]} packets)": row
            for row in pending_dispatches
        }

        selected_label = st.selectbox(
            "Choose an invoiced order",
            list(order_options.keys()),
            key="dispatch_order_select"
        )
        selected = order_options[selected_label]

        order_id = selected[0]
        customer_name = selected[1]
        product_name = selected[2]
        ordered_quantity = int(selected[3])
        product_id = selected[5]

        available_stock = get_stock("PRODUCT", product_id)
        remaining_after_dispatch = available_stock - ordered_quantity

        metric1, metric2, metric3 = st.columns(3)
        metric1.metric("Order Quantity", f"{ordered_quantity:,} packets")
        metric2.metric("Available Stock", f"{available_stock:,.0f} packets")
        metric3.metric(
            "Balance After Dispatch",
            f"{max(remaining_after_dispatch, 0):,.0f} packets"
        )

        if available_stock >= ordered_quantity:
            st.success("Sufficient finished-product stock is available.")
        else:
            shortage = ordered_quantity - available_stock
            st.error(
                f"Dispatch blocked: {shortage:,.0f} additional packets "
                "are required."
            )

        with st.form("confirm_dispatch_form"):
            dispatch_notes = st.text_input(
                "Dispatch notes (optional)",
                placeholder="Vehicle number, delivery reference, etc."
            )
            confirm_dispatch = st.form_submit_button(
                "Confirm Dispatch",
                disabled=available_stock < ordered_quantity
            )

        if confirm_dispatch:
            conn = get_connection()
            try:
                # Lock the SQLite write transaction and recheck all conditions.
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.cursor()

                cursor.execute("""
                    SELECT so.quantity, so.product_id, so.status, d.id
                    FROM sales_orders so
                    JOIN invoices i ON i.order_id = so.id
                    LEFT JOIN dispatches d ON d.order_id = so.id
                    WHERE so.id = ?
                """, (order_id,))
                current_order = cursor.fetchone()

                if current_order is None:
                    raise ValueError("Order or invoice could not be found.")

                if current_order[2] != "Invoiced":
                    raise ValueError(
                        "Only invoiced orders can be dispatched."
                    )

                if current_order[3] is not None:
                    raise ValueError("This order has already been dispatched.")

                current_quantity = int(current_order[0])
                current_product_id = current_order[1]

                cursor.execute("""
                    SELECT COALESCE(SUM(
                        CASE
                            WHEN transaction_type IN
                                ('OPENING', 'PURCHASE', 'PRODUCTION_IN')
                                THEN quantity
                            WHEN transaction_type IN
                                ('ISSUE', 'SALE', 'DAMAGE', 'ADJUSTMENT_OUT')
                                THEN -quantity
                            ELSE 0
                        END
                    ), 0)
                    FROM stock_ledger
                    WHERE item_type = 'PRODUCT'
                      AND item_id = ?
                """, (current_product_id,))
                latest_stock = cursor.fetchone()[0]

                if latest_stock < current_quantity:
                    raise ValueError(
                        f"Insufficient stock. Available: {latest_stock:g}; "
                        f"required: {current_quantity}."
                    )

                dispatch_number = f"DISP-{order_id:04d}"

                cursor.execute("""
                    INSERT INTO dispatches
                    (order_id, dispatch_number, quantity, notes)
                    VALUES (?, ?, ?, ?)
                """, (
                    order_id,
                    dispatch_number,
                    current_quantity,
                    dispatch_notes.strip() or None
                ))

                # SALE is the stock-ledger transaction for dispatched goods.
                cursor.execute("""
                    INSERT INTO stock_ledger
                    (item_type, item_id, transaction_type, quantity, reference)
                    VALUES ('PRODUCT', ?, 'SALE', ?, ?)
                """, (
                    current_product_id,
                    current_quantity,
                    dispatch_number
                ))

                cursor.execute("""
                    UPDATE sales_orders
                    SET status = 'Dispatched'
                    WHERE id = ? AND status = 'Invoiced'
                """, (order_id,))

                if cursor.rowcount != 1:
                    raise ValueError(
                        "Order status changed. Please refresh and try again."
                    )

                conn.commit()
                st.success(
                    f"Dispatch {dispatch_number} completed for "
                    f"{customer_name}: {current_quantity} packets."
                )
                st.rerun()

            except Exception as error:
                conn.rollback()
                st.error(f"Dispatch failed: {error}")
            finally:
                conn.close()

    else:
        st.info("There are no invoiced orders waiting for dispatch.")

    st.divider()
    st.subheader("Dispatch History")

    dispatch_history = fetch_all("""
        SELECT
            d.dispatch_number,
            d.order_id,
            c.name,
            p.name,
            d.quantity,
            d.dispatched_at,
            d.notes
        FROM dispatches d
        JOIN sales_orders so ON so.id = d.order_id
        JOIN customers c ON c.id = so.customer_id
        JOIN products p ON p.id = so.product_id
        ORDER BY d.id DESC
    """)

    history_display = [
        {
            "Dispatch Number": row[0],
            "Order ID": row[1],
            "Customer": row[2],
            "Product": row[3],
            "Quantity": row[4],
            "Dispatch Date": row[5],
            "Notes": row[6] or "-"
        }
        for row in dispatch_history
    ]
    show_table(history_display)


# ==========================================
# 16. BUSINESS REPORTS
# ==========================================


elif page == "Reports":

    st.title("Business Reports & Exports")
    st.write(
        "Review sales, GST, purchases, inventory, production, "
        "payments and dispatch activity."
    )

    # --------------------------------------------------
    # 1. STOCK SUMMARY
    # --------------------------------------------------

    st.subheader("1. Stock Summary")
    stock_rows = get_stock_summary()
    show_table(stock_rows)

    if stock_rows:
        st.download_button(
            "Download Stock Summary CSV",
            data=make_csv(stock_rows),
            file_name="stock_summary.csv",
            mime="text/csv",
            key="report_stock_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 2. STOCK LEDGER
    # --------------------------------------------------

    st.subheader("2. Stock Ledger")

    ledger_rows = fetch_all("""
        SELECT id, item_type, item_id, transaction_type,
               quantity, reference, created_at
        FROM stock_ledger
        ORDER BY id DESC
    """)

    material_names = {
        material_id: name
        for material_id, name, unit in get_materials()
    }
    product_names = {
        product_id: name
        for product_id, name, pack_size, price, gst in get_products()
    }

    ledger_data = []
    for row in ledger_rows:
        if row[1] == "MATERIAL":
            item_name = material_names.get(row[2], "Unknown Material")
        else:
            item_name = product_names.get(row[2], "Unknown Product")

        ledger_data.append({
            "Entry ID": row[0],
            "Item Type": row[1],
            "Item": item_name,
            "Transaction": row[3],
            "Quantity": row[4],
            "Reference": row[5] or "-",
            "Date": row[6]
        })

    show_table(ledger_data)
    if ledger_data:
        st.download_button(
            "Download Stock Ledger CSV",
            data=make_csv(ledger_data),
            file_name="stock_ledger.csv",
            mime="text/csv",
            key="report_ledger_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 3. SALES REGISTER
    # --------------------------------------------------

    st.subheader("3. Sales Register")

    sales_rows = fetch_all("""
        SELECT
            so.id,
            i.invoice_number,
            c.name,
            c.state,
            p.name,
            so.quantity,
            i.taxable_paise,
            i.cgst_paise,
            i.sgst_paise,
            i.igst_paise,
            i.total_paise,
            so.status,
            i.created_at
        FROM sales_orders so
        JOIN customers c ON c.id = so.customer_id
        JOIN products p ON p.id = so.product_id
        LEFT JOIN invoices i ON i.order_id = so.id
        ORDER BY so.id DESC
    """)

    sales_report = []
    for row in sales_rows:
        sales_report.append({
            "Order ID": row[0],
            "Invoice Number": row[1] or "Not invoiced",
            "Customer": row[2],
            "State": row[3],
            "Product": row[4],
            "Quantity": row[5],
            "Taxable Value": rupees(row[6]) if row[6] is not None else "-",
            "CGST": rupees(row[7]) if row[7] is not None else "-",
            "SGST": rupees(row[8]) if row[8] is not None else "-",
            "IGST": rupees(row[9]) if row[9] is not None else "-",
            "Invoice Total": rupees(row[10]) if row[10] is not None else "-",
            "Order Status": row[11],
            "Invoice Date": row[12] or "-"
        })

    show_table(sales_report)
    if sales_report:
        st.download_button(
            "Download Sales Register CSV",
            data=make_csv(sales_report),
            file_name="sales_register.csv",
            mime="text/csv",
            key="report_sales_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 4. GST OUTWARD REGISTER
    # --------------------------------------------------

    st.subheader("4. GST Outward Register")

    gst_rows = fetch_all("""
        SELECT
            i.invoice_number,
            i.created_at,
            c.name,
            c.state,
            c.gstin,
            p.name,
            so.quantity,
            i.taxable_paise,
            i.cgst_paise,
            i.sgst_paise,
            i.igst_paise,
            i.total_paise
        FROM invoices i
        JOIN sales_orders so ON so.id = i.order_id
        JOIN customers c ON c.id = so.customer_id
        JOIN products p ON p.id = so.product_id
        ORDER BY i.id DESC
    """)

    gst_report = [
        {
            "Invoice Number": row[0],
            "Invoice Date": row[1],
            "Customer": row[2],
            "Place of Supply": row[3],
            "Customer GSTIN": row[4] or "-",
            "Product": row[5],
            "Quantity": row[6],
            "Taxable Value": rupees(row[7]),
            "CGST": rupees(row[8]),
            "SGST": rupees(row[9]),
            "IGST": rupees(row[10]),
            "Invoice Total": rupees(row[11])
        }
        for row in gst_rows
    ]

    show_table(gst_report)
    if gst_report:
        st.download_button(
            "Download GST Outward CSV",
            data=make_csv(gst_report),
            file_name="gst_outward_register.csv",
            mime="text/csv",
            key="report_gst_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 5. PURCHASE REGISTER
    # --------------------------------------------------

    st.subheader("5. Purchase Register")

    detailed_purchase_rows = fetch_all("""
        SELECT pe.id, s.name, s.state, s.gstin,
               pe.supplier_invoice_number, m.name, m.unit,
               pe.quantity, pe.unit_rate_paise, pe.gst_rate,
               pe.taxable_paise, pe.cgst_paise, pe.sgst_paise,
               pe.igst_paise, pe.total_paise, pe.purchase_date
        FROM purchase_entries pe
        JOIN suppliers s ON s.id = pe.supplier_id
        JOIN materials m ON m.id = pe.material_id
        ORDER BY pe.id DESC
    """)

    purchase_report = [
        {
            "Purchase ID": row[0],
            "Supplier": row[1],
            "Supplier State": row[2],
            "Supplier GSTIN": row[3] or "-",
            "Supplier Invoice": row[4],
            "Material": row[5],
            "Quantity": f"{row[7]:g} {row[6]}",
            "Rate per Unit": rupees(row[8]),
            "GST Rate (%)": row[9],
            "Taxable Value": rupees(row[10]),
            "CGST": rupees(row[11]),
            "SGST": rupees(row[12]),
            "IGST": rupees(row[13]),
            "Invoice Total": rupees(row[14]),
            "Date": row[15]
        }
        for row in detailed_purchase_rows
    ]

    legacy_purchase_rows = fetch_all("""
        SELECT sl.id, m.name, m.unit, sl.quantity, sl.reference, sl.created_at
        FROM stock_ledger sl
        JOIN materials m ON m.id = sl.item_id
        WHERE sl.item_type = 'MATERIAL'
          AND sl.transaction_type = 'PURCHASE'
          AND (sl.reference IS NULL OR sl.reference NOT LIKE 'PURCHASE-%')
        ORDER BY sl.id DESC
    """)
    for row in legacy_purchase_rows:
        purchase_report.append({
            "Purchase ID": f"LEGACY-{row[0]}",
            "Supplier": "Not recorded",
            "Supplier State": "-",
            "Supplier GSTIN": "-",
            "Supplier Invoice": row[4] or "-",
            "Material": row[1],
            "Quantity": f"{row[3]:g} {row[2]}",
            "Rate per Unit": "-",
            "GST Rate (%)": "-",
            "Taxable Value": "-",
            "CGST": "-",
            "SGST": "-",
            "IGST": "-",
            "Invoice Total": "-",
            "Date": row[5]
        })

    show_table(purchase_report)
    st.caption(
        "New entries include supplier, invoice, purchase rate and GST details. "
        "Older manual stock receipts remain visible but have no historical price or tax data."
    )
    if purchase_report:
        st.download_button(
            "Download Purchase Register CSV",
            data=make_csv(purchase_report),
            file_name="purchase_register.csv",
            mime="text/csv",
            key="report_purchase_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 6. PRODUCTION VARIANCE
    # --------------------------------------------------

    st.subheader("6. Production Variance & Wastage")

    production_rows = fetch_all("""
        SELECT
            pr.id,
            p.name,
            pr.expected_output,
            pr.actual_output,
            pr.flour_used,
            pr.oil_used,
            pr.spice_used,
            pr.damaged_pouches,
            pr.cartons_used,
            pr.created_at
        FROM production_runs pr
        JOIN products p ON p.id = pr.product_id
        ORDER BY pr.id DESC
    """)

    production_report = []
    for row in production_rows:
        expected = int(row[2] or 0)
        actual = int(row[3] or 0)
        variance = (
            ((actual - expected) / expected) * 100
            if expected else 0
        )
        production_report.append({
            "Run ID": row[0],
            "Product": row[1],
            "Expected Output": expected,
            "Actual Good Output": actual,
            "Yield Variance (%)": round(variance, 2),
            "Flour Used (kg)": row[4],
            "Oil Used (L)": row[5],
            "Spice Used (kg)": row[6],
            "Damaged Pouches": row[7],
            "Cartons Used": row[8],
            "Date": row[9]
        })

    show_table(production_report)
    if production_report:
        st.download_button(
            "Download Production Variance CSV",
            data=make_csv(production_report),
            file_name="production_variance_report.csv",
            mime="text/csv",
            key="report_production_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 7. PAYMENTS & OUTSTANDING
    # --------------------------------------------------

    st.subheader("7. Payments & Outstanding Balances")

    balance_rows = fetch_all("""
        SELECT
            i.invoice_number,
            c.name,
            i.total_paise,
            COALESCE(SUM(pm.amount_paise), 0) AS paid_paise,
            i.total_paise - COALESCE(SUM(pm.amount_paise), 0) AS due_paise
        FROM invoices i
        JOIN sales_orders so ON so.id = i.order_id
        JOIN customers c ON c.id = so.customer_id
        LEFT JOIN payments pm ON pm.invoice_id = i.id
        GROUP BY i.id, i.invoice_number, c.name, i.total_paise
        ORDER BY i.id DESC
    """)

    outstanding_report = [
        {
            "Invoice Number": row[0],
            "Customer": row[1],
            "Invoice Amount": rupees(row[2]),
            "Amount Received": rupees(row[3]),
            "Outstanding Balance": rupees(row[4]),
            "Payment Status": "Paid" if int(row[4]) <= 0 else (
                "Partially Paid" if int(row[3]) > 0 else "Unpaid"
            )
        }
        for row in balance_rows
    ]

    show_table(outstanding_report)

    if balance_rows:
        total_invoice_paise = sum(int(row[2]) for row in balance_rows)
        total_received_paise = sum(int(row[3]) for row in balance_rows)
        total_due_paise = sum(int(row[4]) for row in balance_rows)

        m1, m2, m3 = st.columns(3)
        m1.metric("Total Invoiced", rupees(total_invoice_paise))
        m2.metric("Total Received", rupees(total_received_paise))
        m3.metric("Total Outstanding", rupees(total_due_paise))

    if outstanding_report:
        st.download_button(
            "Download Outstanding Report CSV",
            data=make_csv(outstanding_report),
            file_name="payments_outstanding_report.csv",
            mime="text/csv",
            key="report_outstanding_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 8. DISPATCH REPORT
    # --------------------------------------------------

    st.subheader("8. Dispatch Report")

    dispatch_rows = fetch_all("""
        SELECT
            d.dispatch_number,
            so.id,
            c.name,
            p.name,
            d.quantity,
            d.dispatched_at,
            d.notes
        FROM dispatches d
        JOIN sales_orders so ON so.id = d.order_id
        JOIN customers c ON c.id = so.customer_id
        JOIN products p ON p.id = so.product_id
        ORDER BY d.id DESC
    """)

    dispatch_report = [
        {
            "Dispatch Number": row[0],
            "Order ID": row[1],
            "Customer": row[2],
            "Product": row[3],
            "Quantity Dispatched": row[4],
            "Dispatch Date": row[5],
            "Notes": row[6] or "-"
        }
        for row in dispatch_rows
    ]

    show_table(dispatch_report)
    if dispatch_report:
        st.download_button(
            "Download Dispatch Report CSV",
            data=make_csv(dispatch_report),
            file_name="dispatch_report.csv",
            mime="text/csv",
            key="report_dispatch_csv"
        )

    st.divider()

    # --------------------------------------------------
    # 9. COMBINED EXCEL & PDF EXPORTS
    # --------------------------------------------------

    st.subheader("9. Combined Reports Export")

    report_sheets = {
        "Stock Summary": stock_rows,
        "Stock Ledger": ledger_data,
        "Sales Register": sales_report,
        "GST Outward": gst_report,
        "Purchase Register": purchase_report,
        "Production Variance": production_report,
        "Payments Outstanding": outstanding_report,
        "Dispatch Report": dispatch_report
    }

    export_col1, export_col2 = st.columns(2)

    with export_col1:
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill, Alignment

            excel_buffer = io.BytesIO()
            workbook = Workbook()
            default_sheet = workbook.active
            workbook.remove(default_sheet)

            for sheet_name, records in report_sheets.items():
                worksheet = workbook.create_sheet(title=sheet_name[:31])
                if records:
                    headers = list(records[0].keys())
                    worksheet.append(headers)
                    for record in records:
                        worksheet.append([record.get(header, "") for header in headers])

                    for cell in worksheet[1]:
                        cell.font = Font(bold=True, color="FFFFFF")
                        cell.fill = PatternFill(
                            fill_type="solid",
                            fgColor="17365D"
                        )
                        cell.alignment = Alignment(horizontal="center")

                    worksheet.freeze_panes = "A2"
                    worksheet.auto_filter.ref = worksheet.dimensions

                    for column_cells in worksheet.columns:
                        max_length = max(
                            len(str(cell.value or ""))
                            for cell in column_cells
                        )
                        worksheet.column_dimensions[
                            column_cells[0].column_letter
                        ].width = min(max(max_length + 2, 12), 35)
                else:
                    worksheet.append(["No records available"])

            workbook.save(excel_buffer)
            excel_buffer.seek(0)

            st.download_button(
                "Download All Reports (Excel)",
                data=excel_buffer.getvalue(),
                file_name="smartmanufacture_business_reports.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="report_all_excel"
            )
        except ImportError:
            st.warning(
                "Excel export requires openpyxl. Install it using "
                "`python -m pip install openpyxl`."
            )

    with export_col2:
        try:
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import landscape, A4
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.platypus import (
                SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                PageBreak
            )

            pdf_buffer = io.BytesIO()
            document = SimpleDocTemplate(
                pdf_buffer,
                pagesize=landscape(A4),
                rightMargin=24,
                leftMargin=24,
                topMargin=24,
                bottomMargin=24
            )
            styles = getSampleStyleSheet()
            story = [
                Paragraph("SmartManufacture - Business Reports", styles["Title"]),
                Spacer(1, 12)
            ]

            for sheet_name, records in report_sheets.items():
                story.append(Paragraph(sheet_name, styles["Heading2"]))
                if records:
                    headers = list(records[0].keys())
                    table_data = [headers]
                    for record in records:
                        table_data.append([
                            str(record.get(header, "")) for header in headers
                        ])

                    pdf_table = Table(table_data, repeatRows=1)
                    pdf_table.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17365D")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                        ("FONTSIZE", (0, 0), (-1, -1), 6),
                        ("LEADING", (0, 0), (-1, -1), 8),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                            colors.white, colors.HexColor("#F1F5F9")
                        ])
                    ]))
                    story.append(pdf_table)
                else:
                    story.append(Paragraph("No records available.", styles["BodyText"]))
                story.append(Spacer(1, 14))

            document.build(story)
            pdf_buffer.seek(0)

            st.download_button(
                "Download All Reports (PDF)",
                data=pdf_buffer.getvalue(),
                file_name="smartmanufacture_business_reports.pdf",
                mime="application/pdf",
                key="report_all_pdf"
            )
        except ImportError:
            st.warning(
                "PDF export requires reportlab. Install it using "
                "`python -m pip install reportlab`."
            )
