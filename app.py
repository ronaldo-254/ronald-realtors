
from flask import Flask, render_template, request, abort, url_for, Response
from xml.sax.saxutils import escape

app = Flask(__name__)

# PROPERTY DATABASE
properties = [
    {
        "id": 1,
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
        "id": 2,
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
        "id": 3,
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


# HOMEPAGE AND PROPERTY SEARCH
@app.route("/")
def home():

    location = request.args.get("location", "").lower()
    purpose = request.args.get("purpose", "")
    min_price = request.args.get("min_price", "")
    max_price = request.args.get("max_price", "")
    bedrooms = request.args.get("bedrooms", "")

    filtered_properties = properties

    if location:
        filtered_properties = [
            p for p in filtered_properties
            if location in p["location"].lower()
        ]

    if purpose:
        filtered_properties = [
            p for p in filtered_properties
            if p["purpose"] == purpose
        ]

    if min_price:
        filtered_properties = [
            p for p in filtered_properties
            if p["price"] >= int(min_price)
        ]

    if max_price:
        filtered_properties = [
            p for p in filtered_properties
            if p["price"] <= int(max_price)
        ]

    if bedrooms:
        filtered_properties = [
            p for p in filtered_properties
            if p["bedrooms"] == int(bedrooms)
        ]

    return render_template(
        "index.html",
        properties=filtered_properties
    )


# INDIVIDUAL PROPERTY DETAILS
@app.route("/property/<int:property_id>")
def property_details(property_id):

    selected_property = next(
        (p for p in properties if p["id"] == property_id),
        None
    )

    if selected_property is None:
        abort(404)

    return render_template(
        "property.html",
        property=selected_property
    )


# XML SITEMAP FOR GOOGLE
@app.route("/sitemap.xml")
def sitemap():

    pages = [url_for("home", _external=True)]

    for property in properties:
        pages.append(
            url_for(
                "property_details",
                property_id=property["id"],
                _external=True
            )
        )

    xml = '<?xml version="1.0" encoding="UTF-8"?>'
    xml += '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'

    for page in pages:
        xml += f"<url><loc>{escape(page)}</loc></url>"

    xml += "</urlset>"

    return Response(xml, mimetype="application/xml")


# ROBOTS.TXT - ALLOW SEARCH ENGINES
@app.route("/robots.txt")
def robots():

    robots_text = (
        "User-agent: *\n"
        "Allow: /\n"
        "Sitemap: https://ronaldo-realtors.onrender.com/sitemap.xml\n"
    )

    return Response(robots_text, mimetype="text/plain")


if __name__ == "__main__":
    app.run(debug=True)
