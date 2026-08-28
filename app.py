import os
import json
import uuid
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.utils import secure_filename

from extensions import db, login_manager
from models import CartItem, Order, OrderItem, Product, User

PRODUCT_CATEGORIES = [
    {"value": "electronics", "label": "Electronics"},
    {"value": "books", "label": "Books"},
    {"value": "instruments", "label": "Instruments"},
    {"value": "wearables", "label": "Wearables"},
    {"value": "customs", "label": "Customs"},
]

DEMO_SEED_PRODUCTS = [
    {
        "old_title": "Notebook Pack",
        "title": "Laptop",
        "description": "A lightweight laptop for study, coding, and daily use.",
        "category": "Electronics",
        "price_cents": 54999,
        "image_url": "product-images/image-01.svg",
    },
    {
        "old_title": "Study Lamp",
        "title": "iPhone",
        "description": "A premium smartphone for communication, photography, and apps.",
        "category": "Electronics",
        "price_cents": 89999,
        "image_url": "product-images/image-02.svg",
    },
    {
        "old_title": "Backpack",
        "title": "Smart Watch",
        "description": "A smart watch for fitness tracking, alerts, and everyday convenience.",
        "category": "Electronics",
        "price_cents": 14999,
        "image_url": "product-images/image-14.svg",
    },
    {
        "old_title": None,
        "title": "White Shirt",
        "description": "A clean white shirt for custom styling and everyday wear.",
        "category": "Customs",
        "price_cents": 1299,
        "image_url": "product-images/image-15.svg",
    },
]


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", "sqlite:///student_express.db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    login_manager.init_app(app)

    with app.app_context():
        db.create_all()
        seed_data()

    @app.context_processor
    def inject_cart_count():
        if current_user.is_authenticated and current_user.is_buyer:
            cart_count = (
                db.session.query(db.func.coalesce(db.func.sum(CartItem.quantity), 0))
                .join(Product)
                .filter(CartItem.user_id == current_user.id, Product.is_active.is_(True))
                .scalar()
            )
            return {
                "cart_count": cart_count,
                "image_src": image_src,
                "resolve_product_image": resolve_product_image,
                "product_categories": PRODUCT_CATEGORIES,
            }
        return {
            "cart_count": 0,
            "image_src": image_src,
            "resolve_product_image": resolve_product_image,
            "product_categories": PRODUCT_CATEGORIES,
        }

    def seller_required(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not current_user.is_seller:
                flash("Seller access only.", "warning")
                return redirect(url_for("index"))
            return view(*args, **kwargs)

        return wrapped

    def buyer_required(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not current_user.is_buyer:
                flash("Buyer access only.", "warning")
                return redirect(url_for("index"))
            return view(*args, **kwargs)

        return wrapped

    def cart_map():
        items = (
            CartItem.query.filter_by(user_id=current_user.id)
            .join(Product)
            .filter(Product.is_active.is_(True))
            .order_by(CartItem.created_at.desc())
            .all()
        )
        result = []
        subtotal = 0
        for item in items:
            quantity = max(1, int(item.quantity))
            line_total = item.product.price_cents * quantity
            subtotal += line_total
            result.append(
                {
                    "cart_item": item,
                    "product": item.product,
                    "quantity": quantity,
                    "line_total_cents": line_total,
                }
            )
        shipping = 0 if subtotal == 0 else 499
        total = subtotal + shipping
        return result, subtotal, shipping, total

    @app.route("/")
    def index():
        if current_user.is_authenticated:
            if current_user.is_seller:
                return redirect(url_for("seller_dashboard"))
            if current_user.is_buyer:
                return redirect(url_for("buyer_dashboard"))
        products = (
            Product.query.filter_by(is_active=True)
            .order_by(Product.created_at.desc())
            .all()
        )
        featured = products[:6]
        return render_template("home.html", products=featured)

    @app.route("/products")
    def products():
        category = normalize_category(request.args.get("category", ""))
        query = Product.query.filter_by(is_active=True)
        if category:
            query = query.filter(db.func.lower(Product.category) == category)
        products = query.order_by(Product.created_at.desc()).all()
        return render_template("products.html", products=products, category=category)

    @app.route("/products/<int:product_id>")
    def product_detail(product_id):
        product = db.session.get(Product, product_id)
        if not product or not product.is_active:
            flash("Product not found.", "danger")
            return redirect(url_for("products"))
        return render_template("product_detail.html", product=product)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            role = request.form.get("role", "buyer")

            if not name or not email or not password:
                flash("All fields are required.", "danger")
                return render_template("auth/register.html")
            if role not in {"buyer", "seller"}:
                role = "buyer"
            if User.query.filter_by(email=email).first():
                flash("Email already registered.", "danger")
                return render_template("auth/register.html")

            user = User(name=name, email=email, role=role)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("Account created. Please log in.", "success")
            return redirect(url_for("login"))
        return render_template("auth/register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = User.query.filter_by(email=email).first()
            if not user or not user.check_password(password):
                flash("Invalid email or password.", "danger")
                return render_template("auth/login.html")
            login_user(user)
            flash("Welcome back!", "success")
            next_page = request.args.get("next")
            if next_page:
                return redirect(next_page)
            if user.is_seller:
                return redirect(url_for("seller_dashboard"))
            if user.is_buyer:
                return redirect(url_for("buyer_dashboard"))
            return redirect(url_for("index"))
        return render_template("auth/login.html")

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been signed out.", "info")
        return redirect(url_for("index"))

    @app.route("/seller")
    @app.route("/seller/dashboard")
    @seller_required
    def seller_dashboard():
        products = Product.query.filter_by(seller_id=current_user.id).order_by(Product.created_at.desc()).all()
        order_items = (
            OrderItem.query.filter_by(seller_id=current_user.id)
            .order_by(OrderItem.id.desc())
            .limit(12)
            .all()
        )
        return render_template("seller/dashboard.html", products=products, order_items=order_items)

    @app.route("/buyer")
    @app.route("/buyer/dashboard")
    @buyer_required
    def buyer_dashboard():
        category = normalize_category(request.args.get("category", ""))
        query = Product.query.filter_by(is_active=True)
        if category:
            query = query.filter(db.func.lower(Product.category) == category)
        products = query.order_by(Product.created_at.desc()).limit(8).all()
        cart_items, subtotal, shipping, total = cart_map()
        recent_orders = (
            Order.query.filter_by(buyer_id=current_user.id)
            .order_by(Order.created_at.desc())
            .limit(5)
            .all()
        )
        return render_template(
            "buyer/dashboard.html",
            products=products,
            cart_items=cart_items,
            subtotal=subtotal,
            shipping=shipping,
            total=total,
            recent_orders=recent_orders,
            category=category,
        )

    @app.route("/seller/products/new", methods=["GET", "POST"])
    @seller_required
    def seller_product_new():
        if request.method == "POST":
            uploaded_image = save_uploaded_image(request.files.get("image_file"))
            image_url = uploaded_image or default_image()
            preset_image = request.form.get("preset_image", "").strip()
            if preset_image and not uploaded_image:
                image_url = preset_image
            product = Product(
                seller_id=current_user.id,
                title=request.form.get("title", "").strip(),
                description=request.form.get("description", "").strip(),
                category=normalize_category_label(request.form.get("category", "")),
                price_cents=parse_price_cents(request.form.get("price", "0")),
                image_url=image_url,
                is_active=request.form.get("is_active") == "on",
            )
            if not product.title or not product.description:
                flash("Title and description are required.", "danger")
                return render_template(
                    "seller/product_form.html",
                    product=None,
                    mode="new",
                    product_categories=PRODUCT_CATEGORIES,
                )
            db.session.add(product)
            db.session.commit()
            flash("Product created.", "success")
            return redirect(url_for("seller_dashboard"))
        return render_template(
            "seller/product_form.html",
            product=None,
            mode="new",
            product_categories=PRODUCT_CATEGORIES,
        )

    @app.route("/seller/products/<int:product_id>/edit", methods=["GET", "POST"])
    @seller_required
    def seller_product_edit(product_id):
        product = db.session.get(Product, product_id)
        if not product or product.seller_id != current_user.id:
            flash("Product not found.", "danger")
            return redirect(url_for("seller_dashboard"))
        if request.method == "POST":
            uploaded_image = save_uploaded_image(request.files.get("image_file"))
            preset_image = request.form.get("preset_image", "").strip()
            product.title = request.form.get("title", "").strip()
            product.description = request.form.get("description", "").strip()
            product.category = normalize_category_label(request.form.get("category", ""))
            product.price_cents = parse_price_cents(request.form.get("price", "0"))
            if uploaded_image:
                product.image_url = uploaded_image
            elif preset_image:
                product.image_url = preset_image
            product.is_active = request.form.get("is_active") == "on"
            if not product.title or not product.description:
                flash("Title and description are required.", "danger")
                return render_template(
                    "seller/product_form.html",
                    product=product,
                    mode="edit",
                    product_categories=PRODUCT_CATEGORIES,
                )
            db.session.commit()
            flash("Product updated.", "success")
            return redirect(url_for("seller_dashboard"))
        return render_template(
            "seller/product_form.html",
            product=product,
            mode="edit",
            product_categories=PRODUCT_CATEGORIES,
        )

    @app.route("/seller/products/<int:product_id>/delete", methods=["POST"])
    @seller_required
    def seller_product_delete(product_id):
        product = db.session.get(Product, product_id)
        if not product or product.seller_id != current_user.id:
            flash("Product not found.", "danger")
            return redirect(url_for("seller_dashboard"))
        CartItem.query.filter_by(product_id=product.id).delete(synchronize_session=False)
        db.session.delete(product)
        db.session.commit()
        flash("Product deleted.", "info")
        return redirect(url_for("seller_dashboard"))

    @app.route("/seller/orders")
    @seller_required
    def seller_orders():
        items = (
            OrderItem.query.filter_by(seller_id=current_user.id)
            .order_by(OrderItem.id.desc())
            .all()
        )
        return render_template("seller/orders.html", items=items)

    @app.route("/cart")
    @buyer_required
    def cart_view():
        items, subtotal, shipping, total = cart_map()
        return render_template(
            "cart.html",
            items=items,
            subtotal=subtotal,
            shipping=shipping,
            total=total,
        )

    @app.route("/cart/add/<int:product_id>", methods=["POST"])
    @buyer_required
    def cart_add(product_id):
        product = db.session.get(Product, product_id)
        if not product or not product.is_active:
            flash("Product not available.", "danger")
            return redirect(url_for("products"))
        item = CartItem.query.filter_by(user_id=current_user.id, product_id=product.id).first()
        if item:
            item.quantity += 1
        else:
            item = CartItem(user_id=current_user.id, product_id=product.id, quantity=1)
            db.session.add(item)
        db.session.commit()
        flash("Added to cart.", "success")
        return redirect(request.referrer or url_for("products"))

    @app.route("/cart/update", methods=["POST"])
    @buyer_required
    def cart_update():
        for key, value in request.form.items():
            if not key.startswith("qty_"):
                continue
            product_id = key.replace("qty_", "")
            try:
                qty = int(value)
            except ValueError:
                qty = 0
            product = db.session.get(Product, int(product_id))
            item = CartItem.query.filter_by(user_id=current_user.id, product_id=int(product_id)).first()
            if not product or not item:
                continue
            if qty <= 0:
                db.session.delete(item)
            else:
                item.quantity = qty
        db.session.commit()
        flash("Cart updated.", "success")
        return redirect(url_for("cart_view"))

    @app.route("/cart/remove/<int:product_id>", methods=["POST"])
    @buyer_required
    def cart_remove(product_id):
        item = CartItem.query.filter_by(user_id=current_user.id, product_id=product_id).first()
        if item:
            db.session.delete(item)
            db.session.commit()
        flash("Item removed.", "info")
        return redirect(url_for("cart_view"))

    @app.route("/cart/clear", methods=["POST"])
    @buyer_required
    def cart_clear():
        CartItem.query.filter_by(user_id=current_user.id).delete()
        db.session.commit()
        flash("Cart cleared.", "info")
        return redirect(url_for("cart_view"))

    @app.route("/checkout", methods=["GET", "POST"])
    @buyer_required
    def checkout():
        items, subtotal, shipping, total = cart_map()
        if not items:
            flash("Your cart is empty.", "warning")
            return redirect(url_for("products"))
        if request.method == "POST":
            shipping_name = request.form.get("shipping_name", "").strip()
            shipping_email = request.form.get("shipping_email", "").strip()
            shipping_address = request.form.get("shipping_address", "").strip()
            city = request.form.get("city", "").strip()
            state = request.form.get("state", "").strip()
            postal_code = request.form.get("postal_code", "").strip()
            country = request.form.get("country", "").strip()
            if not all([shipping_name, shipping_email, shipping_address, city, state, postal_code, country]):
                flash("Please complete all shipping details.", "danger")
                return render_template(
                    "checkout.html",
                    items=items,
                    subtotal=subtotal,
                    shipping=shipping,
                    total=total,
                )

            order = Order(
                buyer_id=current_user.id,
                shipping_name=shipping_name,
                shipping_email=shipping_email,
                shipping_address=shipping_address,
                city=city,
                state=state,
                postal_code=postal_code,
                country=country,
                subtotal_cents=subtotal,
                shipping_cents=shipping,
                total_cents=total,
                status="placed",
            )
            db.session.add(order)
            db.session.flush()

            for item in items:
                product = item["product"]
                quantity = item["quantity"]
                order_item = OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    seller_id=product.seller_id,
                    quantity=quantity,
                    unit_price_cents=product.price_cents,
                    line_total_cents=item["line_total_cents"],
                )
                db.session.add(order_item)

            CartItem.query.filter_by(user_id=current_user.id).delete()
            db.session.commit()
            flash("Order placed successfully.", "success")
            return redirect(url_for("order_success", order_id=order.id))

        return render_template(
            "checkout.html",
            items=items,
            subtotal=subtotal,
            shipping=shipping,
            total=total,
        )

    @app.route("/orders")
    @buyer_required
    def buyer_orders():
        orders = Order.query.filter_by(buyer_id=current_user.id).order_by(Order.created_at.desc()).all()
        return render_template("orders.html", orders=orders)

    @app.route("/orders/<int:order_id>")
    @login_required
    def order_success(order_id):
        order = db.session.get(Order, order_id)
        if not order or order.buyer_id != current_user.id:
            flash("Order not found.", "danger")
            return redirect(url_for("index"))
        return render_template("order_success.html", order=order)

    @app.route("/orders/<int:order_id>/cancel", methods=["POST"])
    @buyer_required
    def cancel_order(order_id):
        order = db.session.get(Order, order_id)
        if not order or order.buyer_id != current_user.id:
            flash("Order not found.", "danger")
            return redirect(url_for("buyer_orders"))
        if order.status == "cancelled":
            flash("Order is already cancelled.", "info")
            return redirect(url_for("order_success", order_id=order.id))
        order.status = "cancelled"
        db.session.commit()
        flash("Order cancelled.", "info")
        return redirect(url_for("order_success", order_id=order.id))

    return app


def parse_price_cents(value: str) -> int:
    try:
        return max(0, int(round(float(value) * 100)))
    except ValueError:
        return 0


def default_image() -> str:
    return "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=1200&q=80"


def image_src(image_path: str) -> str:
    if not image_path:
        return default_image()
    if image_path.startswith(("http://", "https://", "/")):
        return image_path
    return url_for("static", filename=image_path)


def resolve_product_image(product) -> str:
    if not product:
        return default_image()
    if not getattr(product, "image_url", "") or product.image_url == default_image():
        return category_image_path(getattr(product, "category", ""))
    return image_src(product.image_url)


def category_image_path(category: str) -> str:
    mapping = {
        "electronics": "product-images/image-01.svg",
        "books": "product-images/image-02.svg",
        "instruments": "product-images/image-03.svg",
        "wearables": "product-images/image-04.svg",
        "customs": "product-images/image-05.svg",
    }
    return mapping.get(normalize_category(category), "product-images/image-06.svg")


def normalize_category(category: str) -> str:
    return (category or "").strip().lower()


def normalize_category_label(category: str) -> str:
    normalized = normalize_category(category)
    for item in PRODUCT_CATEGORIES:
        if item["value"] == normalized:
            return item["label"]
    return "General"


def get_image_catalog():
    catalog_path = os.path.join(os.path.dirname(__file__), "static", "product-images", "catalog.json")
    if not os.path.exists(catalog_path):
        return []
    with open(catalog_path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def allowed_image(filename: str) -> bool:
    allowed_extensions = {"jpg", "jpeg", "png", "gif", "webp"}
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def save_uploaded_image(upload):
    if not upload or not upload.filename:
        return None
    filename = secure_filename(upload.filename)
    if not allowed_image(filename):
        return None
    extension = filename.rsplit(".", 1)[1].lower()
    new_filename = f"{uuid.uuid4().hex}.{extension}"
    upload_dir = os.path.join(os.path.dirname(__file__), "static", "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    file_path = os.path.join(upload_dir, new_filename)
    upload.save(file_path)
    return f"uploads/{new_filename}"


def seed_data():
    seller = User.query.filter_by(email="seller@example.com").first()
    if not seller:
        seller = User(name="Campus Seller", email="seller@example.com", role="seller")
        seller.set_password("Password123!")
        db.session.add(seller)

    buyer = User.query.filter_by(email="buyer@example.com").first()
    if not buyer:
        buyer = User(name="Campus Buyer", email="buyer@example.com", role="buyer")
        buyer.set_password("Password123!")
        db.session.add(buyer)

    db.session.flush()
    sync_demo_products(seller)
    db.session.commit()


def sync_demo_products(seller):
    seller_products = Product.query.filter_by(seller_id=seller.id).all()
    products_by_title = {product.title.lower(): product for product in seller_products}
    used_ids = set()

    for demo in DEMO_SEED_PRODUCTS:
        product = None
        if demo["old_title"]:
            product = products_by_title.get(demo["old_title"].lower())
        if not product:
            product = products_by_title.get(demo["title"].lower())

        if product:
            product.title = demo["title"]
            product.description = demo["description"]
            product.category = demo["category"]
            product.price_cents = demo["price_cents"]
            product.image_url = demo["image_url"]
            product.is_active = True
            used_ids.add(product.id)
        else:
            db.session.add(
                Product(
                    seller_id=seller.id,
                    title=demo["title"],
                    description=demo["description"],
                    category=demo["category"],
                    price_cents=demo["price_cents"],
                    image_url=demo["image_url"],
                    is_active=True,
                )
            )

    for product in seller_products:
        if product.id not in used_ids and product.title in {"Notebook Pack", "Study Lamp", "Backpack"}:
            db.session.delete(product)


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
