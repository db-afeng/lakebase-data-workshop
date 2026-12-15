"""Generate app/db/seed.sql (development tool; the generated file is committed).

    python app/db/generate_seed.py

The output is deterministic (fixed random seed), so everyone in the workshop starts from the same data.
Timestamps are written relative to NOW(), so "last 30 days" metrics are meaningful whenever the seed is loaded.
Inserts use ON CONFLICT DO NOTHING, so loading the seed twice never overwrites changes made in the app.
"""

import random
from pathlib import Path

rng = random.Random(2026)
OUT = Path(__file__).with_name("seed.sql")

# (name, category, price, description, review_bias) -- bias: how reviews of the product tend to lean
PRODUCTS = [
    ("Wireless Headphones", "Electronics", 79.99, "Over-ear Bluetooth headphones with 30-hour battery and active noise cancelling.", "positive"),
    ("Portable Speaker", "Electronics", 49.99, "Water-resistant speaker that fits in a backpack pocket.", "positive"),
    ("USB-C Charger", "Electronics", 24.99, "65 W fast charger for laptops and phones.", "negative"),
    ("Smart Watch", "Electronics", 149.99, "Fitness tracking, notifications and a week of battery life.", "mixed"),
    ("Mechanical Keyboard", "Electronics", 89.99, "Hot-swappable switches and a solid aluminium frame.", "positive"),
    ("Webcam HD", "Electronics", 39.99, "1080p webcam with a privacy shutter.", "negative"),
    ("Cotton T-Shirt", "Clothing", 19.99, "Heavyweight organic cotton, relaxed fit.", "positive"),
    ("Lightweight Hoodie", "Clothing", 44.99, "Packable hoodie for cool mornings.", "mixed"),
    ("Running Shoes", "Clothing", 89.99, "Cushioned daily trainers for road running.", "positive"),
    ("Rain Jacket", "Clothing", 99.99, "Seam-sealed shell that packs into its own pocket.", "mixed"),
    ("Wool Socks (3-pack)", "Clothing", 17.99, "Merino blend socks that stay warm when wet.", "positive"),
    ("Coffee Maker", "Home", 59.99, "12-cup drip brewer with a thermal carafe.", "mixed"),
    ("Desk Lamp", "Home", 34.99, "Dimmable LED lamp with a USB charging port.", "positive"),
    ("Chef's Knife", "Home", 64.99, "8-inch high-carbon steel knife.", "positive"),
    ("Cast Iron Skillet", "Home", 39.99, "Pre-seasoned 10-inch skillet.", "positive"),
    ("Air Purifier", "Home", 129.99, "HEPA purifier for rooms up to 40 square metres.", "negative"),
    ("Yoga Mat", "Sports", 29.99, "6 mm non-slip mat with a carry strap.", "positive"),
    ("Adjustable Dumbbells", "Sports", 199.99, "Pair of dumbbells that adjust from 2 to 24 kg.", "mixed"),
    ("Resistance Bands", "Sports", 14.99, "Set of five bands with handles and door anchor.", "positive"),
    ("Jump Rope", "Sports", 12.99, "Ball-bearing speed rope with adjustable cable.", "neutral"),
    ("Foam Roller", "Sports", 24.99, "High-density roller for recovery.", "neutral"),
    ("Insulated Water Bottle", "Outdoors", 22.99, "Keeps drinks cold for 24 hours.", "positive"),
    ("Hiking Backpack", "Outdoors", 69.99, "28-litre daypack with a rain cover.", "positive"),
    ("Camping Tent", "Outdoors", 179.99, "Two-person, three-season tent.", "mixed"),
    ("Headlamp", "Outdoors", 27.99, "Rechargeable 400-lumen headlamp.", "negative"),
    ("Trekking Poles", "Outdoors", 49.99, "Carbon fibre poles with cork grips.", "neutral"),
    ("Notebook Set", "Stationery", 12.99, "Three dotted A5 notebooks.", "positive"),
    ("Fountain Pen", "Stationery", 34.99, "Steel nib fountain pen with converter.", "mixed"),
    ("Desk Organizer", "Stationery", 21.99, "Bamboo organizer with five compartments.", "neutral"),
    ("Sticky Notes Pack", "Stationery", 8.99, "Twelve pads in assorted colours.", "neutral"),
]

FIRST = ["Alice", "Bob", "Charlie", "Diana", "Ethan", "Fatima", "George", "Hana", "Ivan", "Julia", "Kenji", "Laura",
         "Mateo", "Nora", "Omar", "Priya", "Quinn", "Rosa", "Sam", "Tara", "Uma", "Victor", "Wen", "Xavier", "Yara",
         "Zoe", "Aaron", "Bea", "Carlos", "Dev", "Elena", "Finn", "Grace", "Hugo", "Isla", "Jonah", "Kira", "Leo",
         "Maya", "Noah"]
LAST = ["Smith", "Chen", "Davis", "Patel", "Wilson", "Khan", "Brown", "Sato", "Petrov", "Garcia", "Tanaka", "Muller",
        "Rossi", "Kim", "Haddad", "Singh", "Murphy", "Lopez", "Taylor", "Nguyen", "Rao", "Silva", "Li", "Dubois",
        "Costa", "Evans", "Cohen", "Ortiz", "Reyes", "Shah", "Ivanova", "Byrne", "Okafor", "Martin", "Fraser",
        "Novak", "Yilmaz", "Moreau", "Ahmed", "Jensen"]

REVIEWS = {
    "positive": [
        ("Love it", "The {p} is excellent. Great quality and it arrived quickly. Would buy again."),
        ("Exceeded expectations", "Honestly better than I expected for the price. The {p} feels well made and works perfectly."),
        ("Five stars", "I use my {p} every day and it has been flawless. Highly recommend."),
        ("Great value", "Fantastic {p}, solid build and does exactly what it says. Very happy with this purchase."),
        ("Perfect gift", "Bought the {p} as a gift and they loved it. Beautiful finish and easy to use."),
    ],
    "negative": [
        ("Stopped working", "The {p} stopped working after two weeks. Really disappointed and the return process was slow."),
        ("Poor quality", "Cheap materials. The {p} feels flimsy and broke the first time I used it. Would not recommend."),
        ("Not as described", "The {p} looks nothing like the photos and performs badly. Waste of money."),
        ("Very frustrating", "Terrible experience with this {p}. It overheats, is unreliable and support never replied."),
        ("Returned it", "Arrived damaged and the replacement {p} had the same defect. Returning it for a refund."),
    ],
    "mixed": [
        ("Good but flawed", "The {p} works well most of the time, but the battery life is much shorter than advertised."),
        ("Mixed feelings", "Love the design of the {p}, hate the setup. Great once it is running, painful to get there."),
        ("Okay with caveats", "Quality of the {p} is good, but it is overpriced for what you get."),
        ("Nice, some issues", "Comfortable and looks great, but the {p} started showing wear after a month."),
    ],
    "neutral": [
        ("Does the job", "The {p} does what it says. Nothing special, nothing wrong."),
        ("As expected", "Standard {p}. Arrived on time and matches the description."),
        ("Average", "It is a {p}. Works fine for basic use."),
    ],
}
RATING = {"positive": (4, 5), "negative": (1, 2), "mixed": (3, 3), "neutral": (3, 4)}
LEAN = {  # how likely each review sentiment is, given the product's bias
    "positive": {"positive": 0.75, "neutral": 0.1, "mixed": 0.1, "negative": 0.05},
    "negative": {"positive": 0.1, "neutral": 0.1, "mixed": 0.2, "negative": 0.6},
    "mixed": {"positive": 0.3, "neutral": 0.15, "mixed": 0.35, "negative": 0.2},
    "neutral": {"positive": 0.25, "neutral": 0.5, "mixed": 0.15, "negative": 0.1},
}


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


def ago(minutes):
    return f"NOW() - INTERVAL '{int(minutes)} minutes'"


lines = [
    "-- Generated by app/db/generate_seed.py. Do not edit by hand; re-run the generator instead.",
    "-- Safe to load more than once: every insert is ON CONFLICT DO NOTHING.",
    "",
]


def insert(table, cols, rows, conflict="id"):
    lines.append(f"INSERT INTO ecommerce.{table} ({', '.join(cols)}) VALUES")
    lines.append(",\n".join("  (" + ", ".join(r) + ")" for r in rows))
    lines.append(f"ON CONFLICT ({conflict}) DO NOTHING;")
    lines.append("")


DAY = 24 * 60
HISTORY_DAYS = 120

# Customers. Customer 1 is the local-development shopper; deployed apps add one customer per signed-in user.
customers = [(1, "Demo Shopper", "demo.shopper@example.com", 200 * DAY)]
for i in range(2, 41):
    f, l = FIRST[i - 1], LAST[i - 1]
    customers.append((i, f"{f} {l}", f"{f.lower()}.{l.lower()}@example.com", rng.randint(130, 400) * DAY))
insert("customers", ["id", "name", "email", "created_at"],
       [[str(c[0]), q(c[1]), q(c[2]), ago(c[3])] for c in customers])

# Products and inventory.
# SKUs: category prefix + running number, e.g. ELE-101 (the ERP extract in step 5 uses the same scheme).
CATEGORY_SKU = {"Electronics": "ELE", "Clothing": "CLO", "Home": "HOM", "Sports": "SPO", "Outdoors": "OUT",
                "Stationery": "STA"}
skus, per_cat = [], {}
for p in PRODUCTS:
    per_cat[p[1]] = per_cat.get(p[1], 0) + 1
    skus.append(f"{CATEGORY_SKU[p[1]]}-{100 + per_cat[p[1]]:03d}")
insert("products", ["id", "sku", "name", "description", "category", "price", "created_at"],
       [[str(i), q(skus[i - 1]), q(p[0]), q(p[3]), q(p[1]), f"{p[2]:.2f}", ago(300 * DAY)]
        for i, p in enumerate(PRODUCTS, 1)])

# Popularity drives orders: cheaper and well-reviewed products sell more.
popularity = []
for name, cat, price, _, bias in PRODUCTS:
    base = {"positive": 3.0, "mixed": 1.8, "neutral": 1.5, "negative": 1.0}[bias]
    popularity.append(base * (1.0 if price < 60 else 0.6 if price < 150 else 0.35) * rng.uniform(0.7, 1.3))

inventory = []
for i, (name, *_rest) in enumerate(PRODUCTS, 1):
    qty = rng.randint(25, 140)
    if name in ("USB-C Charger", "Camping Tent", "Fountain Pen"):
        qty = rng.randint(3, 8)  # low stock
    if name in ("Adjustable Dumbbells",):
        qty = 0  # sold out
    inventory.append([str(i), str(qty), "10", q(rng.choice(["US-East", "US-East", "US-West"])), ago(rng.randint(1, 20) * DAY)])
insert("inventory", ["product_id", "quantity", "reorder_level", "warehouse", "updated_at"], inventory, conflict="product_id")

# Orders: ~600 over the last 120 days, growing over time. Older orders are delivered; recent ones are still moving.
orders, items = [], []
item_id = 1
for order_id in range(1, 601):
    # skew towards recent days (growth)
    days_ago = HISTORY_DAYS * (1 - rng.random() ** 0.8)
    minutes = int(days_ago * DAY) + rng.randint(0, 600)
    cust = rng.randint(1, 40)
    n_lines = rng.choices([1, 2, 3], weights=[6, 3, 1])[0]
    chosen = set()
    while len(chosen) < n_lines:
        chosen.add(rng.choices(range(1, len(PRODUCTS) + 1), weights=popularity)[0])
    total = 0.0
    for pid in sorted(chosen):
        qty = rng.choices([1, 2, 3], weights=[8, 3, 1])[0]
        price = PRODUCTS[pid - 1][2]
        line = round(price * qty, 2)
        total += line
        items.append([str(item_id), str(order_id), str(pid), str(qty), f"{price:.2f}", f"{line:.2f}", ago(minutes)])
        item_id += 1
    if days_ago > 10:
        status = rng.choices(["delivered", "cancelled"], weights=[95, 5])[0]
    elif days_ago > 4:
        status = rng.choice(["shipped", "delivered", "delivered"])
    else:
        status = rng.choice(["pending", "confirmed", "shipped"])
    updated = max(0, minutes - rng.randint(60, 5 * DAY)) if status != "pending" else minutes
    orders.append([str(order_id), str(cust), q(status), f"{total:.2f}", "'USD'", ago(minutes), ago(updated)])
insert("orders", ["id", "customer_id", "status", "total", "currency", "created_at", "updated_at"], orders)
insert("order_items", ["id", "order_id", "product_id", "quantity", "unit_price", "line_total", "created_at"], items)

# Reviews: ~250, leaning the way each product's bias says.
reviews = []
for review_id in range(1, 251):
    pid = rng.choices(range(1, len(PRODUCTS) + 1), weights=popularity)[0]
    name, _, _, _, bias = PRODUCTS[pid - 1]
    lean = LEAN[bias]
    sentiment = rng.choices(list(lean), weights=list(lean.values()))[0]
    title, body = rng.choice(REVIEWS[sentiment])
    lo, hi = RATING[sentiment]
    reviews.append([str(review_id), str(pid), str(rng.randint(2, 40)), str(rng.randint(lo, hi)), q(title),
                    q(body.format(p=name)), ago(int(HISTORY_DAYS * DAY * rng.random()))])
insert("reviews", ["id", "product_id", "customer_id", "rating", "title", "body", "created_at"], reviews)

# Move every SERIAL sequence past the seeded ids, so new rows from the app do not collide.
for table in ("customers", "products", "orders", "order_items", "reviews"):
    lines.append(
        f"SELECT setval(pg_get_serial_sequence('ecommerce.{table}', 'id'), "
        f"GREATEST((SELECT COALESCE(MAX(id), 1) FROM ecommerce.{table}), "
        f"(SELECT last_value FROM ecommerce.{table}_id_seq)));"
    )

OUT.write_text("\n".join(lines) + "\n")
print(f"Wrote {OUT}: {len(customers)} customers, {len(PRODUCTS)} products, {len(orders)} orders, "
      f"{len(items)} order items, {len(reviews)} reviews")
