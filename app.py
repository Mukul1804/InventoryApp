from flask import Flask, render_template, request, redirect, url_for, session, Response
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import func, or_
from decimal import Decimal
import os
from datetime import datetime

# ----------------
# App + config
# ----------------
app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///shop.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,  # True only in production (HTTPS)
)

db = SQLAlchemy(app)

# ----------------
# Models
# ----------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(40), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(50))
    size = db.Column(db.String(20))
    color = db.Column(db.String(20))
    on_hand = db.Column(db.Integer, default=0, nullable=False)
    reorder_point = db.Column(db.Integer, default=5)
    price = db.Column(db.Numeric(10, 2), default=0, nullable=False)
    photo_url = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def available(self):
        return self.on_hand

# Sales models
class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class SalesOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"))
    order_date = db.Column(db.DateTime, default=datetime.utcnow)
    total_amount = db.Column(db.Numeric(12, 2), default=0)
    status = db.Column(db.String(30), default="CONFIRMED")
    source = db.Column(db.String(30), default="direct")

    customer = db.relationship("Customer", backref="orders")
    items = db.relationship("SalesOrderItem", backref="order",
                            cascade="all, delete-orphan")

class SalesOrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"))
    qty = db.Column(db.Integer, nullable=False, default=1)
    price_each = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    line_total = db.Column(db.Numeric(12, 2), nullable=False, default=0)

    product = db.relationship("Product")

# Maintenance codes
class MaintCode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ref_no = db.Column(db.String(40))
    code_type = db.Column(db.String(20), nullable=False)    # CATEGORY / COLOR / SIZE / FIT
    code = db.Column(db.String(80), nullable=False)         # e.g., ANIME / BLACK / XL
    description = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('code_type', 'code', name='uix_code_type_code'),
    )

CODE_TYPES = ["CATEGORY", "COLOR", "SIZE", "FIT"]

# ----------------
# Auth / Basic
# ----------------
@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password_hash, password):
            session["user_id"] = user.id
            session["user"] = user.username
            return redirect(url_for("dashboard"))
        return Response("Please check your id and password", status=401)
    return render_template("login.html", title="Inventory App - Login")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ----------------
# KPIs / Dashboard
# ----------------
def compute_kpis():
    total_value = db.session.query(
        func.coalesce(func.sum(Product.on_hand * Product.price), 0)
    ).scalar()

    total_units = db.session.query(
        func.coalesce(func.sum(Product.on_hand), 0)
    ).scalar()

    low_stock_count = Product.query.filter(Product.on_hand <= Product.reorder_point).count()
    stockout_count = Product.query.filter(Product.on_hand <= 0).count()

    return {
        "total_value": float(total_value or 0),
        "total_units": int(total_units or 0),
        "low_stock_count": low_stock_count,
        "stockout_count": stockout_count,
        "incoming_this_week": 0,
    }

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    kpis = compute_kpis()
    return render_template(
        "dashboard.html",
        title="Dashboard",
        active="dashboard",
        kpis=kpis,
        low_stock=[], incoming_pos=[], recent_orders=[], recent_adjustments=[],
    )

# ----------------
# Maint Codes
# ----------------

@app.route("/suppliers", methods=["GET"])
def suppliers():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("suppliers.html", title="Suppliers", active="suppliers")

@app.route("/settings", methods=["GET"])
def settings():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("settings.html", title="Settings", active="settings")



@app.route("/maint", methods=["GET", "POST"])
def maint():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        code_type = (request.form.get("code_type") or "").strip().upper()
        code      = (request.form.get("code") or "").strip().upper()
        ref_no    = (request.form.get("ref_no") or "").strip()
        desc      = (request.form.get("description") or "").strip()
        is_active = request.form.get("is_active") == "on"

        if not code_type or not code:
            return Response("code_type and code are required", status=400)

        exists = MaintCode.query.filter_by(code_type=code_type, code=code).first()
        if exists:
            return Response("Code already exists for this type", status=409)

        db.session.add(MaintCode(
            ref_no=ref_no, code_type=code_type, code=code,
            description=desc, is_active=is_active
        ))
        db.session.commit()
        return redirect(url_for("maint"))

    codes_by_type = {t: MaintCode.query.filter_by(code_type=t)
                               .order_by(MaintCode.code).all()
                     for t in CODE_TYPES}

    return render_template("maint.html",
                           title="Maintenance Codes",
                           active="settings",
                           code_types=CODE_TYPES,
                           codes_by_type=codes_by_type)

@app.route("/maint/<int:code_id>/edit", methods=["GET", "POST"])
def maint_edit(code_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    c = MaintCode.query.get_or_404(code_id)

    if request.method == "POST":
        code_type = (request.form.get("code_type") or "").strip().upper()
        code      = (request.form.get("code") or "").strip().upper()
        ref_no    = (request.form.get("ref_no") or "").strip()
        desc      = (request.form.get("description") or "").strip()
        is_active = request.form.get("is_active") == "on"

        if not code_type or not code:
            return Response("code_type and code are required", status=400)

        exists = MaintCode.query.filter_by(code_type=code_type, code=code).first()
        if exists and exists.id != c.id:
            return Response("Code already exists for this type", status=409)

        c.ref_no = ref_no
        c.code_type = code_type
        c.code = code
        c.description = desc
        c.is_active = is_active

        db.session.commit()
        return redirect(url_for("maint"))

    return render_template("maint_edit.html",
                           title="Edit Code",
                           active="settings",
                           code=c,
                           code_types=CODE_TYPES)

@app.route("/maint/<int:code_id>/delete", methods=["POST"])
def maint_delete(code_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    c = MaintCode.query.get_or_404(code_id)
    db.session.delete(c)
    db.session.commit()
    return redirect(url_for("maint"))

# ----------------
# Products
# ----------------
@app.route("/products", methods=["GET"])
def products():
    if "user_id" not in session:
        return redirect(url_for("login"))
    items = Product.query.order_by(Product.name).all()
    return render_template("products.html", title="Products", active="products", products=items)

@app.route("/products/new", methods=["GET", "POST"])
def product_new():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        skus       = request.form.getlist("sku[]")
        names      = request.form.getlist("name[]")
        categories = request.form.getlist("category[]")
        sizes      = request.form.getlist("size[]")
        colors     = request.form.getlist("color[]")
        on_hands   = request.form.getlist("on_hand[]")
        prices     = request.form.getlist("price[]")
        photo_urls = request.form.getlist("photo_url[]")

        new_products = []
        for i in range(len(skus)):
            sku  = (skus[i] or "").strip().upper()
            name = (names[i] or "").strip()
            if not sku or not name:
                continue
            if Product.query.filter_by(sku=sku).first():
                continue

            p = Product(
                sku=sku,
                name=name,
                category=(categories[i] or "").strip() if i < len(categories) else None,
                size=(sizes[i] or "").strip() if i < len(sizes) else None,
                color=(colors[i] or "").strip() if i < len(colors) else None,
                on_hand=int(on_hands[i] or 0) if i < len(on_hands) else 0,
                price=float(prices[i] or 0) if i < len(prices) else 0,
                photo_url=(photo_urls[i] or "").strip() if i < len(photo_urls) else None,
            )
            new_products.append(p)

        if new_products:
            db.session.add_all(new_products)
            db.session.commit()
        return redirect(url_for("products"))

    cat_options   = MaintCode.query.filter_by(code_type="CATEGORY", is_active=True).order_by(MaintCode.code).all()
    color_options = MaintCode.query.filter_by(code_type="COLOR",    is_active=True).order_by(MaintCode.code).all()
    size_options  = MaintCode.query.filter_by(code_type="SIZE",     is_active=True).order_by(MaintCode.code).all()
    fit_options   = MaintCode.query.filter_by(code_type="FIT",      is_active=True).order_by(MaintCode.code).all()

    return render_template("product_new.html",
                           title="Add products",
                           active="products",
                           cat_options=cat_options,
                           color_options=color_options,
                           size_options=size_options,
                           fit_options=fit_options)

@app.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
def product_edit(product_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    p = Product.query.get_or_404(product_id)

    if request.method == "POST":
        sku       = (request.form.get("sku") or "").strip().upper()
        name      = (request.form.get("name") or "").strip()
        category  = (request.form.get("category") or "").strip()
        size      = (request.form.get("size") or "").strip()
        color     = (request.form.get("color") or "").strip()
        on_hand   = int(request.form.get("on_hand") or 0)
        price     = float(request.form.get("price") or 0)
        photo_url = (request.form.get("photo_url") or "").strip() or None

        if not sku or not name:
            return Response("SKU and Name are required.", status=400)

        existing = Product.query.filter_by(sku=sku).first()
        if existing and existing.id != p.id:
            return Response("This SKU already exists.", status=409)

        p.sku = sku
        p.name = name
        p.category = category or None
        p.size = size or None
        p.color = color or None
        p.on_hand = on_hand
        p.price = price
        p.photo_url = photo_url

        db.session.commit()
        return redirect(url_for("products"))

    cat_options   = MaintCode.query.filter_by(code_type="CATEGORY", is_active=True).order_by(MaintCode.code).all()
    size_options  = MaintCode.query.filter_by(code_type="SIZE",     is_active=True).order_by(MaintCode.code).all()
    color_options = MaintCode.query.filter_by(code_type="COLOR",    is_active=True).order_by(MaintCode.code).all()

    return render_template("product_edit.html",
                           title="Edit product",
                           active="products",
                           p=p,
                           cat_options=cat_options,
                           size_options=size_options,
                           color_options=color_options)

@app.route("/products/<int:product_id>/delete", methods=["POST"])
def product_delete(product_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    p = Product.query.get_or_404(product_id)
    db.session.delete(p)
    db.session.commit()
    return redirect(url_for("products"))

# ----------------
# Inventory Ops
# ----------------
@app.route("/inventory", methods=["GET"])
def inventory():
    if "user_id" not in session:
        return redirect(url_for("login"))
    items = Product.query.order_by(Product.name).all()
    return render_template("inventory_adjust.html", title="Inventory", active="inventory", products=items)

def update_stock(product_id: int, delta: int):
    p = Product.query.get_or_404(product_id)
    if delta < 0 and p.on_hand + delta < 0:
        return Response("Insufficient stock", status=400)
    p.on_hand += delta
    db.session.commit()
    return redirect(url_for("inventory"))

@app.route("/inventory/receive", methods=["POST"])
def inventory_receive():
    return update_stock(int(request.form["product_id"]), +int(request.form["qty"]))

@app.route("/sales/ship", methods=["POST"])
def sales_ship():
    return update_stock(int(request.form["product_id"]), -int(request.form["qty"]))

@app.route("/inventory/adjust", methods=["POST"])
def inventory_adjust():
    return update_stock(int(request.form["product_id"]), int(request.form["delta"]))

# ----------------
# Sales (staff) - by SKU (matches your sales.html)
# ----------------
@app.route("/sales", methods=["GET", "POST"])
def sales():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        buyer_name  = (request.form.get("buyer_name") or "").strip()
        buyer_email = (request.form.get("buyer_email") or "").strip()
        buyer_phone = (request.form.get("buyer_phone") or "").strip()
        if not buyer_name:
            return Response("Buyer name is required", status=400)

        # upsert customer
        customer = None
        if buyer_email:
            customer = Customer.query.filter_by(email=buyer_email).first()
        if not customer and buyer_phone:
            customer = Customer.query.filter_by(phone=buyer_phone).first()
        if not customer:
            customer = Customer(name=buyer_name, email=buyer_email or None, phone=buyer_phone or None)
            db.session.add(customer); db.session.flush()

        skus   = request.form.getlist("sku[]")
        qtys   = request.form.getlist("qty[]")
        prices = request.form.getlist("price[]")

        lines, total = [], Decimal("0")
        for i in range(len(skus)):
            sku = (skus[i] or "").strip().upper()
            if not sku:
                continue
            qty = int(qtys[i] or 0)
            if qty <= 0:
                continue

            p = Product.query.filter_by(sku=sku).first()
            if not p:
                return Response(f"SKU not found: {sku}", status=400)
            if (p.on_hand or 0) < qty:
                return Response(f"Insufficient stock for {p.sku} ({p.name})", status=400)

            price_each = Decimal(str(prices[i] or p.price or 0))
            line_total = price_each * qty
            total += line_total
            lines.append((p, qty, price_each, line_total))

        if not lines:
            return Response("Add at least one item", status=400)

        order = SalesOrder(customer_id=customer.id,
                           total_amount=total,
                           status="CONFIRMED",
                           source="direct")
        db.session.add(order); db.session.flush()

        for p, qty, price_each, line_total in lines:
            db.session.add(SalesOrderItem(order_id=order.id,
                                          product_id=p.id,
                                          qty=qty,
                                          price_each=price_each,
                                          line_total=line_total))
            p.on_hand = (p.on_hand or 0) - qty

        db.session.commit()
        return redirect(url_for("invoice", order_id=order.id))

    # GET
    products = Product.query.order_by(Product.sku).all()
    return render_template("sales.html", title="Sales", active="sales", products=products)

# ----------------
# Public Sell (optional) - by product id
# ----------------
@app.route("/sell", methods=["GET", "POST"])
def sell():
    # no login check (public)
    if request.method == "POST":
        buyer_name  = (request.form.get("buyer_name") or "").strip()
        buyer_email = (request.form.get("buyer_email") or "").strip()
        buyer_phone = (request.form.get("buyer_phone") or "").strip()

        if not buyer_name:
            return Response("Name is required", status=400)

        # upsert customer
        customer = None
        if buyer_email:
            customer = Customer.query.filter_by(email=buyer_email).first()
        if not customer and buyer_phone:
            customer = Customer.query.filter_by(phone=buyer_phone).first()
        if not customer:
            customer = Customer(name=buyer_name, email=buyer_email or None, phone=buyer_phone or None)
            db.session.add(customer)
            db.session.flush()

        product_ids = request.form.getlist("product_id[]")
        qtys        = request.form.getlist("qty[]")
        prices      = request.form.getlist("price[]")

        lines = []
        total = Decimal("0")
        for i in range(len(product_ids)):
            pid = (product_ids[i] or "").strip()
            if not pid:
                continue
            qty = int(qtys[i] or 0)
            if qty <= 0:
                continue

            p = Product.query.get_or_404(int(pid))
            if (p.on_hand or 0) < qty:
                return Response(f"Insufficient stock for {p.sku} ({p.name})", status=400)

            price_each = Decimal(str(prices[i] or p.price or 0))
            line_total = price_each * qty
            lines.append((p, qty, price_each, line_total))
            total += line_total

        if not lines:
            return Response("Add at least one item", status=400)

        order = SalesOrder(customer_id=customer.id, total_amount=total, status="CONFIRMED", source="direct")
        db.session.add(order)
        db.session.flush()

        for p, qty, price_each, line_total in lines:
            db.session.add(SalesOrderItem(order_id=order.id,
                                          product_id=p.id,
                                          qty=qty,
                                          price_each=price_each,
                                          line_total=line_total))
            p.on_hand = (p.on_hand or 0) - qty

        db.session.commit()
        return redirect(url_for("sell_success", order_id=order.id))

    items = Product.query.order_by(Product.name).all()
    return render_template("sell.html", title="Checkout", active=None, products=items)

@app.route("/sell/success/<int:order_id>")
def sell_success(order_id):
    order = SalesOrder.query.get_or_404(order_id)
    return render_template("sell_success.html", title="Order placed", order=order)

# ----------------
# Invoice + Export
# ----------------
@app.route("/invoice/<int:order_id>")
def invoice(order_id):
    order = SalesOrder.query.get_or_404(order_id)
    return render_template("invoice.html",
                           title=f"Invoice #{order.id}",
                           order=order,
                           customer=order.customer,
                           items=order.items)

@app.route("/orders/export.csv")
def orders_export_csv():
    if "user_id" not in session:
        return redirect(url_for("login"))

    rows = (db.session.query(
                SalesOrder.id.label("order_id"),
                SalesOrder.order_date,
                Customer.name.label("customer"),
                Product.sku,
                Product.name.label("product"),
                SalesOrderItem.qty,
                SalesOrderItem.price_each,
                SalesOrderItem.line_total
            )
            .join(Customer, Customer.id == SalesOrder.customer_id)
            .join(SalesOrderItem, SalesOrderItem.order_id == SalesOrder.id)
            .join(Product, Product.id == SalesOrderItem.product_id)
            .order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc())
            .all())

    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["order_id","order_date","customer","sku","product","qty","price_each","line_total"])
    for r in rows:
        w.writerow([
            r.order_id,
            r.order_date.strftime("%Y-%m-%d %H:%M"),
            r.customer,
            r.sku,
            r.product,
            int(r.qty),
            float(r.price_each),
            float(r.line_total),
        ])

    return Response(buf.getvalue(),
                    mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=orders.csv"})

# ----------------
# Reports & Customers (UPDATED)
# ----------------



@app.route("/reports")
def reports():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return redirect(url_for("reports_customers"))


@app.route("/reports/customers")
def reports_customers():
    if "user_id" not in session:
        return redirect(url_for("login"))

    q = (request.args.get("q") or "").strip()
    base = (db.session.query(
                Customer.id,
                Customer.name,
                Customer.email,
                Customer.phone,
                func.count(SalesOrder.id).label("orders"),
                func.coalesce(func.sum(SalesOrder.total_amount), 0).label("spent"),
                func.max(SalesOrder.order_date).label("last_date"),
            )
            .outerjoin(SalesOrder, SalesOrder.customer_id == Customer.id)
            .group_by(Customer.id)
           )

    if q:
        like = f"%{q}%"
        base = base.filter(or_(Customer.name.ilike(like),
                               Customer.email.ilike(like),
                               Customer.phone.ilike(like)))

    rows = base.order_by(func.coalesce(func.sum(SalesOrder.total_amount), 0).desc()).all()

    return render_template("reports_customers.html",
                           title="Customer Report",
                           active="reports",
                           rows=rows,
                           q=q)

@app.route("/reports/customers/export.csv")
def reports_customers_export_csv():
    if "user_id" not in session:
        return redirect(url_for("login"))

    rows = (db.session.query(
                Customer.name,
                Customer.email,
                Customer.phone,
                func.count(SalesOrder.id).label("orders"),
                func.coalesce(func.sum(SalesOrder.total_amount), 0).label("spent"),
                func.max(SalesOrder.order_date).label("last_date"),
            )
            .outerjoin(SalesOrder, SalesOrder.customer_id == Customer.id)
            .group_by(Customer.id)
            .order_by(func.coalesce(func.sum(SalesOrder.total_amount), 0).desc())
            .all())

    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["customer","email","phone","orders","total_spent","last_order"])
    for r in rows:
        w.writerow([
            r.name or "",
            r.email or "",
            r.phone or "",
            int(r.orders or 0),
            float(r.spent or 0),
            r.last_date.strftime("%Y-%m-%d %H:%M") if r.last_date else "",
        ])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=customer_report.csv"})

# Customers list → links to per-customer history
@app.route("/customers")
def customers():
    if "user_id" not in session:
        return redirect(url_for("login"))

    rows = (db.session.query(
                Customer.id,
                Customer.name,
                Customer.email,
                Customer.phone,
                func.count(SalesOrder.id).label("orders"),
                func.coalesce(func.sum(SalesOrder.total_amount), 0).label("spent"),
                func.max(SalesOrder.order_date).label("last_date"),
            )
            .outerjoin(SalesOrder, SalesOrder.customer_id == Customer.id)
            .group_by(Customer.id)
            .order_by(Customer.name.asc())
            .all())

    return render_template("customers.html",
                           title="Customers",
                           active="customers",
                           rows=rows)

# ---- CUSTOMER DETAIL: full purchase history + per-customer export ----
@app.route("/customers/<int:customer_id>")
def customer_detail(customer_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    c = Customer.query.get_or_404(customer_id)

    # Line-level history (one row per item)
    lines = (db.session.query(
                SalesOrder.id.label("order_id"),
                SalesOrder.order_date,
                Product.sku,
                Product.name.label("product"),
                SalesOrderItem.qty,
                SalesOrderItem.price_each,
                SalesOrderItem.line_total,
            )
            .join(SalesOrder, SalesOrder.id == SalesOrderItem.order_id)
            .join(Product, Product.id == SalesOrderItem.product_id)
            .filter(SalesOrder.customer_id == c.id)
            .order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc())
            .all())

    # Aggregates
    totals = (db.session.query(
                func.count(SalesOrder.id),
                func.coalesce(func.sum(SalesOrder.total_amount), 0),
                func.max(SalesOrder.order_date),
                func.coalesce(func.sum(SalesOrderItem.qty), 0),
            )
            .join(SalesOrderItem, SalesOrderItem.order_id == SalesOrder.id)
            .filter(SalesOrder.customer_id == c.id)
            .one_or_none())

    total_orders     = int((totals or [0])[0] or 0)
    total_spent      = float((totals or [0, 0])[1] or 0)
    last_order_date  = (totals or [None, None, None])[2]
    total_qty        = int((totals or [None, None, None, 0])[3] or 0)

    return render_template("customers/customer_detail.html",
                           title=f"Customer · {c.name}",
                           active="customers",
                           customer=c,
                           lines=lines,
                           total_orders=total_orders,
                           total_spent=total_spent,
                           last_order_date=last_order_date,
                           total_qty=total_qty)









@app.route("/customers/<int:customer_id>/export.csv")
def customer_detail_export(customer_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    c = Customer.query.get_or_404(customer_id)
    rows = (db.session.query(
                SalesOrder.id.label("order_id"),
                SalesOrder.order_date,
                Product.sku,
                Product.name.label("product"),
                SalesOrderItem.qty,
                SalesOrderItem.price_each,
                SalesOrderItem.line_total,
            )
            .join(SalesOrder, SalesOrder.id == SalesOrderItem.order_id)
            .join(Product, Product.id == SalesOrderItem.product_id)
            .filter(SalesOrder.customer_id == c.id)
            .order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc())
            .all())

    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["order_id","order_date","sku","product","qty","price_each","line_total"])
    for r in rows:
        w.writerow([
            r.order_id,
            r.order_date.strftime("%Y-%m-%d %H:%M"),
            r.sku, r.product,
            int(r.qty), float(r.price_each), float(r.line_total),
        ])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=customer_{customer_id}_history.csv"})
@app.route("/purchasing", methods=["GET"])
def purchasing():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("purchasing.html", title="Purchasing", active="purchasing")

# ----------------
# Bootstrap DB + seed
# ----------------
if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(username="admin").first():
            db.session.add(User(username="admin",
                                password_hash=generate_password_hash("pass123")))
            db.session.commit()
    app.run(debug=True)
