
import os
import json
import secrets
from io import BytesIO
from functools import wraps
from xml.sax.saxutils import escape

from dotenv import load_dotenv
from flask import (
    Flask, render_template, request, abort, url_for,
    Response, redirect, session, flash
)
from flask_sqlalchemy import SQLAlchemy
import cloudinary
import cloudinary.uploader
from PIL import Image, ImageOps, UnidentifiedImageError

load_dotenv()

app = Flask(__name__)

# SECURITY SETTINGS
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024

if os.environ.get("FLASK_ENV") == "production":
    app.config["SESSION_COOKIE_SECURE"] = True

# CLOUDINARY SETTINGS
cloudinary.config(
    cloud_name=os.environ.get("CLOUDINARY_CLOUD_NAME"),
    api_key=os.environ.get("CLOUDINARY_API_KEY"),
    api_secret=os.environ.get("CLOUDINARY_API_SECRET"),
    secure=True
)
print("Cloudinary credentials check:")
print("Cloud name loaded:", bool(os.environ.get("CLOUDINARY_CLOUD_NAME")))
print("API key loaded:", bool(os.environ.get("CLOUDINARY_API_KEY")))
print("API secret loaded:", bool(os.environ.get("CLOUDINARY_API_SECRET")))

# DATABASE SETTINGS - NEON POSTGRESQL
database_url = os.environ.get("DATABASE_URL", "").strip()

if not database_url:
    raise RuntimeError(
        "DATABASE_URL is missing. Check your environment variables."
    )

if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql://", 1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

# DATABASE CONNECTION PROTECTION
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,
    "pool_recycle": 300,
    "pool_timeout": 30,
    "connect_args": {
        "connect_timeout": 15
    }
}

db = SQLAlchemy(app)

print("Database configuration loaded successfully.")


# PROPERTY DATABASE MODEL
class Property(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200), nullable=False)
    price = db.Column(db.Integer, nullable=False)
    bedrooms = db.Column(db.Integer, nullable=False)
    type = db.Column(db.String(50), nullable=False)
    purpose = db.Column(db.String(20), nullable=False)
    image = db.Column(db.String(500), nullable=False)
    description = db.Column(db.Text, nullable=False)
    media = db.Column(db.Text, nullable=True)

    def get_media(self):
        try:
            items = json.loads(self.media or "[]")
            if not isinstance(items, list):
                items = []
        except (ValueError, TypeError):
            items = []

        if not items and self.image:
            return [{
                "url": self.image,
                "type": "image",
                "legacy": True
            }]

        return items


# INITIAL LISTINGS
initial_properties = [
    {
        "title": "Luxury 3 Bedroom Apartment",
        "location": "Westlands, Nairobi",
        "price": 200000,
        "bedrooms": 3,
        "type": "Apartment",
        "purpose": "Rent",
        "image": "https://images.unsplash.com/photo-1600607687939-ce8a6c25118c",
        "description": "A spacious luxury apartment featuring modern interiors, elegant finishes and convenient access to shopping centres and business districts."
    },
    {
        "title": "Modern 4 Bedroom House",
        "location": "Runda, Nairobi",
        "price": 350000,
        "bedrooms": 4,
        "type": "House",
        "purpose": "Rent",
        "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c",
        "description": "A beautiful family home in a secure residential neighbourhood, offering spacious living areas and a comfortable environment."
    },
    {
        "title": "Elegant 2 Bedroom Apartment",
        "location": "Kilimani, Nairobi",
        "price": 12000000,
        "bedrooms": 2,
        "type": "Apartment",
        "purpose": "Sale",
        "image": "https://images.unsplash.com/photo-1600566753086-00f18fb6b3ea",
        "description": "A contemporary apartment with elegant finishes, modern design and excellent access to essential amenities."
    }
]


# CREATE TABLES AND PRESERVE EXISTING DATABASE
with app.app_context():
    db.create_all()

    inspector = db.inspect(db.engine)
    columns = [
        column["name"]
        for column in inspector.get_columns("property")
    ]

    if "media" not in columns:
        with db.engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE property ADD COLUMN media TEXT"
            )

    # Only add sample listings when explicitly enabled.
    if (
        os.environ.get("SEED_INITIAL_PROPERTIES", "").lower() == "true"
        and Property.query.count() == 0
    ):
        for item in initial_properties:
            db.session.add(Property(**item))

        db.session.commit()


# ADMIN LOGIN PROTECTION
def admin_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))

        return function(*args, **kwargs)

    return wrapper


# FORM SECURITY
def validate_csrf():
    token = request.form.get("csrf_token", "")

    if not token or token != session.get("csrf_token"):
        abort(400, description="Invalid security token")


# PROPERTY FORM VALIDATION
def get_property_form():
    title = request.form.get("title", "").strip()
    location = request.form.get("location", "").strip()
    description = request.form.get("description", "").strip()
    property_type = request.form.get("type", "").strip()
    purpose = request.form.get("purpose", "").strip()

    try:
        price = int(request.form.get("price", ""))
        bedrooms = int(request.form.get("bedrooms", ""))
    except ValueError:
        abort(400, description="Invalid price or bedroom number")

    if not title or not location or not description:
        abort(400, description="All fields are required")

    if price <= 0 or bedrooms < 0:
        abort(400, description="Invalid price or bedrooms")

    if property_type not in [
        "Apartment", "House", "Villa", "Townhouse"
    ]:
        abort(400, description="Invalid property type")

    if purpose not in ["Rent", "Sale"]:
        abort(400, description="Invalid property purpose")

    return {
        "title": title,
        "location": location,
        "price": price,
        "bedrooms": bedrooms,
        "type": property_type,
        "purpose": purpose,
        "description": description
    }


# IMAGE COMPRESSION
def compress_image(file_storage):
    raw = file_storage.read()

    if not raw:
        abort(400, description="One of the selected files is empty.")

    if len(raw) > 20 * 1024 * 1024:
        abort(413, description="Each photo must be 20 MB or smaller.")

    try:
        with Image.open(BytesIO(raw)) as original:
            original.verify()

        with Image.open(BytesIO(raw)) as original:
            image = ImageOps.exif_transpose(original)
            image.thumbnail(
                (2400, 2400),
                Image.Resampling.LANCZOS
            )

            if image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info
            ):
                image = image.convert("RGBA")
            else:
                image = image.convert("RGB")

            output = BytesIO()

            image.save(
                output,
                format="WEBP",
                quality=82,
                method=6,
                optimize=True
            )

            output.seek(0)
            return output

    except (UnidentifiedImageError, OSError, ValueError):
        abort(
            400,
            description="A selected photo is not a valid supported image."
        )


# UPLOAD PROPERTY MEDIA TO CLOUDINARY
def upload_property_media():
    files = request.files.getlist("media")
    uploaded_media = []

    allowed_images = {
        "image/jpeg",
        "image/png",
        "image/webp"
    }

    allowed_videos = {
        "video/mp4",
        "video/webm",
        "video/quicktime"
    }

    for file in files:
        if not file or not file.filename:
            continue

        content_type = (file.mimetype or "").lower()

        if content_type not in allowed_images | allowed_videos:
            abort(
                400,
                description="Only JPG, PNG, WEBP, MP4, MOV and WEBM files are allowed."
            )

        try:
            public_id = "property_" + secrets.token_hex(12)

            if content_type in allowed_images:
                compressed_file = compress_image(file)

                result = cloudinary.uploader.upload(
                    compressed_file,
                    folder="ronald_realtors/properties",
                    public_id=public_id,
                    resource_type="image",
                    format="webp",
                    overwrite=False
                )

                media_type = "image"

            else:
                result = cloudinary.uploader.upload(
                    file,
                    folder="ronald_realtors/properties",
                    public_id=public_id,
                    resource_type="video",
                    overwrite=False
                )

                media_type = "video"

            uploaded_media.append({
                "url": result["secure_url"],
                "type": media_type,
                "public_id": result.get("public_id")
            })

        except Exception as error:
            app.logger.exception("Cloudinary upload failed")
            app.logger.error(
                "Cloudinary error details: %s: %s",
                type(error).__name__,
                error
            )

            abort(
                502,
                description="Cloudinary upload failed. Check the VS Code terminal for details."
            )

    return uploaded_media


# DELETE CLOUDINARY MEDIA
def delete_cloudinary_media(item):
    public_id = item.get("public_id")

    if not public_id:
        app.logger.warning(
            "Skipped Cloudinary deletion: media has no public_id."
        )
        return

    resource_type = (
        "video" if item.get("type") == "video" else "image"
    )

    try:
        result = cloudinary.uploader.destroy(
            public_id,
            resource_type=resource_type,
            invalidate=True
        )

        if result.get("result") not in ("ok", "not found"):
            app.logger.warning(
                "Cloudinary deletion response: %s",
                result
            )

    except Exception:
        app.logger.exception(
            "Could not delete Cloudinary asset %s",
            public_id
        )


# HOMEPAGE AND PROPERTY SEARCH
@app.route("/")
def home():
    query = Property.query

    location = request.args.get("location", "").strip()
    purpose = request.args.get("purpose", "")
    min_price = request.args.get("min_price", "")
    max_price = request.args.get("max_price", "")
    bedrooms = request.args.get("bedrooms", "")

    if location:
        query = query.filter(
            Property.location.ilike(f"%{location}%")
        )

    if purpose in ["Rent", "Sale"]:
        query = query.filter(Property.purpose == purpose)

    try:
        if min_price:
            query = query.filter(
                Property.price >= int(min_price)
            )

        if max_price:
            query = query.filter(
                Property.price <= int(max_price)
            )

        if bedrooms:
            query = query.filter(
                Property.bedrooms == int(bedrooms)
            )

    except ValueError:
        abort(400, description="Invalid search number")

    filtered_properties = query.order_by(
        Property.id.desc()
    ).all()

    return render_template(
        "index.html",
        properties=filtered_properties
    )


# PROPERTY DETAILS AND GALLERY
@app.route("/property/<int:property_id>")
def property_details(property_id):
    selected_property = db.session.get(Property, property_id)

    if selected_property is None:
        abort(404)

    media = selected_property.get_media()

    gallery_media = [
        item for item in media
        if item.get("url") != selected_property.image
    ]

    return render_template(
        "property.html",
        property=selected_property,
        media=media,
        gallery_media=gallery_media
    )


# ADMIN LOGIN
@app.route("/admin", methods=["GET", "POST"])
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_logged_in"):
        return redirect(url_for("admin_dashboard"))

    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)

    if request.method == "POST":
        validate_csrf()

        admin_password = os.environ.get("ADMIN_PASSWORD")

        if not admin_password:
            abort(
                500,
                description="Admin password is not configured"
            )

        password = request.form.get("password", "")

        if secrets.compare_digest(password, admin_password):
            session.clear()
            session["admin_logged_in"] = True
            session["csrf_token"] = secrets.token_hex(32)

            return redirect(url_for("admin_dashboard"))

        flash("Incorrect password.")

    return render_template("admin_login.html")


# ADMIN DASHBOARD
@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    all_properties = Property.query.order_by(
        Property.id.desc()
    ).all()

    return render_template(
        "admin_dashboard.html",
        properties=all_properties
    )


# ADD PROPERTY
@app.route("/admin/add", methods=["GET", "POST"])
@admin_required
def admin_add_property():
    if request.method == "POST":
        validate_csrf()

        data = get_property_form()
        uploaded_media = upload_property_media()

        photos = [
            item for item in uploaded_media
            if item["type"] == "image"
        ]

        if not photos:
            flash("Please upload at least one property photo.")
            return redirect(url_for("admin_add_property"))

        cover_choice = request.form.get("cover_choice", "")
        selected_cover = None

        if cover_choice.startswith("new:"):
            try:
                index = int(cover_choice.split(":", 1)[1])

                if 0 <= index < len(uploaded_media):
                    candidate = uploaded_media[index]

                    if candidate["type"] == "image":
                        selected_cover = candidate

            except (ValueError, IndexError):
                selected_cover = None

        if selected_cover is None:
            selected_cover = photos[0]

        data["image"] = selected_cover["url"]
        data["media"] = json.dumps(uploaded_media)

        new_property = Property(**data)

        db.session.add(new_property)
        db.session.commit()

        flash("Property added successfully.")

        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_form.html",
        property=None
    )


# EDIT PROPERTY
@app.route("/admin/edit/<int:property_id>", methods=["GET", "POST"])
@admin_required
def admin_edit_property(property_id):
    selected_property = db.session.get(Property, property_id)

    if selected_property is None:
        abort(404)

    if request.method == "POST":
        validate_csrf()

        data = get_property_form()

        existing_media = selected_property.get_media()
        remove_urls = set(request.form.getlist("remove_media"))

        removed_items = [
            item for item in existing_media
            if item.get("url") in remove_urls
        ]

        remaining_media = [
            item for item in existing_media
            if item.get("url") not in remove_urls
        ]

        uploaded_media = upload_property_media()
        combined_media = remaining_media + uploaded_media

        photos = [
            item for item in combined_media
            if item.get("type") == "image"
        ]

        if not photos:
            abort(
                400,
                description="The property must have at least one photo."
            )

        cover_choice = request.form.get("cover_choice", "")
        selected_cover = None

        if cover_choice.startswith("existing:"):
            chosen_url = cover_choice.split(":", 1)[1]

            selected_cover = next(
                (
                    item for item in remaining_media
                    if item.get("url") == chosen_url
                    and item.get("type") == "image"
                ),
                None
            )

        elif cover_choice.startswith("new:"):
            try:
                index = int(cover_choice.split(":", 1)[1])

                if 0 <= index < len(uploaded_media):
                    candidate = uploaded_media[index]

                    if candidate.get("type") == "image":
                        selected_cover = candidate

            except (ValueError, IndexError):
                selected_cover = None

        if selected_cover is None:
            selected_cover = next(
                (
                    item for item in photos
                    if item.get("url") == selected_property.image
                ),
                photos[0]
            )

        data["image"] = selected_cover["url"]
        data["media"] = json.dumps(combined_media)

        for key, value in data.items():
            setattr(selected_property, key, value)

        db.session.commit()

        for item in removed_items:
            delete_cloudinary_media(item)

        flash("Property updated successfully.")

        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_form.html",
        property=selected_property
    )


# DELETE PROPERTY
@app.route("/admin/delete/<int:property_id>", methods=["POST"])
@admin_required
def admin_delete_property(property_id):
    validate_csrf()

    selected_property = db.session.get(Property, property_id)

    if selected_property is None:
        abort(404)

    db.session.delete(selected_property)
    db.session.commit()

    flash("Property deleted successfully.")

    return redirect(url_for("admin_dashboard"))


# ADMIN LOGOUT
@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    validate_csrf()
    session.clear()

    return redirect(url_for("admin_login"))


# GOOGLE XML SITEMAP
@app.route("/sitemap.xml")
def sitemap():
    pages = [url_for("home", _external=True)]

    for property in Property.query.all():
        pages.append(
            url_for(
                "property_details",
                property_id=property.id,
                _external=True
            )
        )

    xml = '<?xml version="1.0" encoding="UTF-8"?>'
    xml += (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    )

    for page in pages:
        xml += f"<url><loc>{escape(page)}</loc></url>"

    xml += "</urlset>"

    return Response(xml, mimetype="application/xml")


# ROBOTS.TXT
@app.route("/robots.txt")
def robots():
    robots_text = (
        "User-agent: *\n"
        "Allow: /\n"
        "Sitemap: https://ronaldo-realtors.onrender.com/sitemap.xml\n"
    )

    return Response(robots_text, mimetype="text/plain")


@app.errorhandler(413)
def upload_too_large(error):
    return (
        "Upload too large. Keep the total submission under 100 MB.",
        413
    )


if __name__ == "__main__":
    app.run(debug=True)
