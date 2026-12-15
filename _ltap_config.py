# Databricks notebook source
# MAGIC %md
# MAGIC # LTAP config (shared by steps 2, 5 and 6)
# MAGIC
# MAGIC **You do not edit or run this notebook.** `02_seed_lakebase`, `05_ltap_command_centre` and `06_ltap_traffic` pull
# MAGIC it in with `%run ./_ltap_config`, after `_workshop_config`.
# MAGIC
# MAGIC It defines DataCart's simulated business **once**: products, suppliers, loyalty tiers, campaigns and the traffic
# MAGIC mix. The simulated shoppers (step 2), the mock lakehouse tables (step 5) and the traffic (step 6) all read it, so last year's sales
# MAGIC history in the lakehouse lines up with today's live traffic in Lakebase (same category mix, same order value,
# MAGIC about 85% of the volume).

# COMMAND ----------

import json
import math
import random
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from databricks.sdk.service import sql as dsql

DEFAULT_RATE = 15.0  # orders/s the history and the inventory plan are calibrated to
HISTORY_LEVEL = 0.85  # last year's volume relative to DEFAULT_RATE (so live traffic reads as roughly +15% YoY)
HISTORY_DAYS = 400  # days of minute-level sales history in the lakehouse
N_SIM_CUSTOMERS = 50_000
# Simulated customers get their own id range, far above the workshop's seed customers and anyone who signs in to
# the storefront before step 5. Everyone outside it is a real shopper (the Command Centre's storefront tile).
SIM_CUSTOMER_MIN = 1_000_001
SIM_CUSTOMER_MAX = SIM_CUSTOMER_MIN + N_SIM_CUSTOMERS - 1

ITEMS_PER_ORDER = [(1, 0.45), (2, 0.30), (3, 0.17), (4, 0.08)]  # (value, weight)
QTY_PER_ITEM = [(1, 0.75), (2, 0.20), (3, 0.05)]


@dataclass(frozen=True)
class Product:
    id: int
    sku: str
    name: str
    category: str
    price: float
    weight: float  # relative popularity in the order mix
    cost_ratio: float  # ERP unit cost / price
    lead_time_min: int  # supplier lead time, demo-scaled to minutes


SUPPLIERS = {
    "Electronics": ("Brightline Electronics", "Taiwan"),
    "Clothing": ("Dhaka Apparel Co.", "Bangladesh"),
    "Home": ("Porto Homeware", "Portugal"),
    "Sports": ("Taipei Fitness Mfg", "Taiwan"),
    "Outdoors": ("Cascade Outdoor Supply", "United States"),
    "Stationery": ("Kyoto Paper Works", "Japan"),
}
CATEGORY_SKU = {"Electronics": "ELE", "Clothing": "CLO", "Home": "HOM", "Sports": "SPO", "Outdoors": "OUT",
                "Stationery": "STA"}

# The 30 products in app/db/seed.sql, in id order: (name, category, price, weight, cost_ratio, lead_time_min)
_PRODUCTS = [
    ("Wireless Headphones", "Electronics", 79.99, 3.2, 0.58, 8), ("Portable Speaker", "Electronics", 49.99, 3.0, 0.55, 8),
    ("USB-C Charger", "Electronics", 24.99, 2.4, 0.42, 6), ("Smart Watch", "Electronics", 149.99, 1.4, 0.66, 12),
    ("Mechanical Keyboard", "Electronics", 89.99, 1.6, 0.60, 10), ("Webcam HD", "Electronics", 39.99, 1.2, 0.57, 8),
    ("Cotton T-Shirt", "Clothing", 19.99, 3.6, 0.30, 5), ("Lightweight Hoodie", "Clothing", 44.99, 2.0, 0.36, 6),
    ("Running Shoes", "Clothing", 89.99, 2.2, 0.45, 9), ("Rain Jacket", "Clothing", 99.99, 1.3, 0.40, 9),
    ("Wool Socks (3-pack)", "Clothing", 17.99, 3.0, 0.28, 5), ("Coffee Maker", "Home", 59.99, 1.5, 0.52, 7),
    ("Desk Lamp", "Home", 34.99, 2.2, 0.46, 6), ("Chef's Knife", "Home", 64.99, 1.9, 0.40, 7),
    ("Cast Iron Skillet", "Home", 39.99, 2.3, 0.38, 7), ("Air Purifier", "Home", 129.99, 0.9, 0.61, 11),
    ("Yoga Mat", "Sports", 29.99, 2.8, 0.35, 6), ("Adjustable Dumbbells", "Sports", 199.99, 0.8, 0.55, 14),
    ("Resistance Bands", "Sports", 14.99, 2.6, 0.25, 5), ("Jump Rope", "Sports", 12.99, 1.8, 0.27, 5),
    ("Foam Roller", "Sports", 24.99, 1.6, 0.33, 6), ("Insulated Water Bottle", "Outdoors", 22.99, 3.1, 0.32, 6),
    ("Hiking Backpack", "Outdoors", 69.99, 1.8, 0.48, 9), ("Camping Tent", "Outdoors", 179.99, 0.9, 0.58, 15),
    ("Headlamp", "Outdoors", 27.99, 1.7, 0.44, 7), ("Trekking Poles", "Outdoors", 49.99, 1.2, 0.47, 8),
    ("Notebook Set", "Stationery", 12.99, 2.6, 0.22, 4), ("Fountain Pen", "Stationery", 34.99, 1.1, 0.35, 6),
    ("Desk Organizer", "Stationery", 21.99, 1.3, 0.30, 5), ("Sticky Notes Pack", "Stationery", 8.99, 2.2, 0.20, 4),
]


def _products():
    out, per_cat = [], {}
    for i, (name, category, price, weight, cost, lead) in enumerate(_PRODUCTS, 1):
        per_cat[category] = per_cat.get(category, 0) + 1
        out.append(Product(i, f"{CATEGORY_SKU[category]}-{100 + per_cat[category]:03d}", name, category, price, weight,
                           cost, lead))
    return out


PRODUCTS = _products()
CATEGORIES = list(dict.fromkeys(p.category for p in PRODUCTS))


@dataclass(frozen=True)
class Campaign:
    id: object  # None = organic / direct
    name: str
    channel: str
    weight: float  # share of normal traffic
    target_roas: float  # sizes the daily budget so ROAS lands near this at DEFAULT_RATE
    always_on: bool = True


CAMPAIGNS = [
    Campaign(None, "Organic / direct", "Organic", 0.38, 0.0),
    Campaign("SRCH-BRAND", "Search - brand terms", "Paid search", 0.14, 14.0),
    Campaign("SRCH-GENERIC", "Search - generic terms", "Paid search", 0.10, 4.2),
    Campaign("SOC-PROSPECT", "Social - prospecting", "Paid social", 0.08, 2.6),
    Campaign("SOC-RETARGET", "Social - retargeting", "Paid social", 0.09, 8.5),
    Campaign("VID-CREATORS", "Video - creator partnerships", "Video", 0.05, 1.6),
    Campaign("EML-WEEKLY", "Email - weekly newsletter", "Email", 0.10, 28.0),
    Campaign("AFF-COUPONS", "Affiliate - coupon sites", "Affiliate", 0.06, 5.5),
    Campaign("FLASHSALE", "Flash sale - 90 minute blitz", "Email + social", 0.0, 9.0, always_on=False),  # flash sales only
]

TIERS = [("Platinum", 0.03, 5.0), ("Gold", 0.12, 2.2), ("Silver", 0.30, 1.2), ("Bronze", 0.55, 0.7)]  # (name, share, frequency)
REGIONS = ["North America", "Europe", "Asia Pacific", "Latin America", "Middle East & Africa"]
REGION_WEIGHTS = [0.42, 0.27, 0.19, 0.08, 0.04]
CHANNELS = [("web", 0.55), ("mobile", 0.35), ("marketplace", 0.10)]
FIRST = ["Alice", "Bob", "Charlie", "Diana", "Ethan", "Fatima", "George", "Hana", "Ivan", "Julia", "Kenji", "Laura",
         "Mateo", "Nora", "Omar", "Priya", "Quinn", "Rosa", "Sam", "Tara", "Uma", "Victor", "Wen", "Xavier", "Yara",
         "Zoe", "Aaron", "Bea", "Carlos", "Dev", "Elena", "Finn", "Grace", "Hugo", "Isla", "Jonah", "Kira", "Leo",
         "Maya", "Noah"]
LAST = ["Smith", "Chen", "Davis", "Patel", "Wilson", "Khan", "Brown", "Sato", "Petrov", "Garcia", "Tanaka", "Muller",
        "Rossi", "Kim", "Haddad", "Singh", "Murphy", "Lopez", "Taylor", "Nguyen", "Rao", "Silva", "Li", "Dubois",
        "Costa", "Evans", "Cohen", "Ortiz", "Reyes", "Shah", "Ivanova", "Byrne", "Okafor", "Martin", "Fraser",
        "Novak", "Yilmaz", "Moreau", "Ahmed", "Jensen"]


def tier_of(customer_id):
    """Deterministic tier; Spark and Postgres compute the same bucket: pmod(id * 2654435761, 1000)."""
    b, acc = (customer_id * 2654435761) % 1000, 0.0
    for name, share, _ in TIERS:
        acc += share * 1000
        if b < acc:
            return name
    return TIERS[-1][0]


def _mean(dist):
    return sum(v * w for v, w in dist) / sum(w for _, w in dist)


def expected_mix():
    """Expected per-order economics of the simulated traffic (calibrates the lakehouse history)."""
    wsum = sum(p.weight for p in PRODUCTS)
    items, qty = _mean(ITEMS_PER_ORDER), _mean(QTY_PER_ITEM)
    avg_price = sum(p.weight * p.price for p in PRODUCTS) / wsum
    by_cat = {}
    for c in CATEGORIES:
        ps = [p for p in PRODUCTS if p.category == c]
        w_ = sum(p.weight for p in ps)
        by_cat[c] = {"order_share": w_ / wsum, "unit_share": w_ / wsum,
                     "revenue_share": sum(p.weight * p.price for p in ps) / (wsum * avg_price)}
    return {"rev_per_order": items * qty * avg_price, "units_per_order": items * qty, "by_category": by_cat}


def inventory_plan(rate=DEFAULT_RATE):
    """Reorder level and restock size per product: normal traffic never stocks out, a flash sale can."""
    mix, wsum = expected_mix(), sum(p.weight for p in PRODUCTS)
    plan = {}
    for p in PRODUCTS:
        v = rate * 60 * mix["units_per_order"] * p.weight / wsum  # units per minute
        reorder, restock = int(v * p.lead_time_min * 1.6), int(v * 40)
        plan[p.id] = {"reorder_level": reorder, "restock_qty": restock, "initial": reorder + restock}
    return plan


def campaign_budgets(rate=DEFAULT_RATE):
    daily_rev = rate * 86400 * expected_mix()["rev_per_order"]
    return {c.id: round(daily_rev * (c.weight if c.always_on else 0.08) / c.target_roas, -2) for c in CAMPAIGNS if c.id}


def replenish_params(rate=DEFAULT_RATE):
    plan = inventory_plan(rate)
    return (json.dumps({str(p.id): p.lead_time_min for p in PRODUCTS}),
            json.dumps({str(p.id): plan[p.id]["restock_qty"] for p in PRODUCTS}))


# COMMAND ----------

# ---- SQL builders (same deterministic names, tiers and regions in Postgres and Spark) ----


def _lit(s):
    return "'" + s.replace("'", "''") + "'"


def _arr(items):
    return "ARRAY[" + ",".join(_lit(i) for i in items) + "]"


def _case_pick(rvar, choices):
    """CASE expression mapping a uniform random value to a weighted choice (values are SQL literals)."""
    tot, acc, parts = sum(w_ for _, w_ in choices), 0.0, []
    for value, w_ in choices[:-1]:
        acc += w_ / tot
        parts.append(f"WHEN {rvar} < {acc:.6f} THEN {value}")
    return f"CASE {' '.join(parts)} ELSE {choices[-1][0]} END"


def tier_case(bucket_expr):
    acc, parts = 0, []
    for name, share, _ in TIERS[:-1]:
        acc += int(round(share * 1000))
        parts.append(f"WHEN {bucket_expr} < {acc} THEN '{name}'")
    return f"CASE {' '.join(parts)} ELSE '{TIERS[-1][0]}' END"


def first_name_expr(id_expr, dialect="pg"):
    if dialect == "pg":
        return f"({_arr(FIRST)})[(({id_expr}) * 7) % 40 + 1]"
    return f"element_at(array({','.join(_lit(x) for x in FIRST)}), CAST(pmod(({id_expr}) * 7, 40) + 1 AS INT))"


def last_name_expr(id_expr, dialect="pg"):
    if dialect == "pg":
        return f"({_arr(LAST)})[((({id_expr}) / 40) * 3 + ({id_expr}) * 13) % 40 + 1]"
    return (f"element_at(array({','.join(_lit(x) for x in LAST)}), "
            f"CAST(pmod((({id_expr}) div 40) * 3 + ({id_expr}) * 13, 40) + 1 AS INT))")


def pg_seed_statements():
    """The simulated customers (step 2). Idempotent; touches no existing customer."""
    fn, ln = first_name_expr("g"), last_name_expr("g")
    return [
        f"""INSERT INTO ecommerce.customers (id, name, email, created_at)
            SELECT g, {fn} || ' ' || {ln}, lower({fn} || '.' || {ln} || g || '@sim.datacart.example'),
                   now() - make_interval(days => (g * 97) % 2500)
              FROM generate_series({SIM_CUSTOMER_MIN}, {SIM_CUSTOMER_MAX}) g
            ON CONFLICT DO NOTHING""",
        # New storefront shoppers continue above the simulated range.
        f"SELECT setval('ecommerce.customers_id_seq', greatest((SELECT max(id) FROM ecommerce.customers), {SIM_CUSTOMER_MAX}))",
    ]


def pg_restock_statement(rate):
    """Stock levels for traffic at `rate` orders/s (step 6): normal traffic never runs out, a flash sale can."""
    plan = inventory_plan(rate)
    inv = ",".join(f"({p.id},{plan[p.id]['initial']},{plan[p.id]['reorder_level']})" for p in PRODUCTS)
    return f"""UPDATE ecommerce.inventory i SET quantity = v.q, reorder_level = v.r, updated_at = now()
                 FROM (VALUES {inv}) AS v(pid, q, r) WHERE i.product_id = v.pid"""


def pg_backfill_statements(seconds, rate):
    """`seconds` of simulated orders at `rate` orders/s, ending now, appended after the existing orders (nothing is
    deleted). Run in one transaction: the table lock keeps the storefront from taking an order id in the middle."""
    n = int(rate * seconds)
    wsum, cum, acc = sum(p.weight for p in PRODUCTS), [], 0.0
    for p in PRODUCTS:  # width_bucket thresholds -> product id 1..30
        cum.append(acc)
        acc += p.weight / wsum
    tier_pick = _case_pick("r_tier", [(_lit(t), s_ * f) for t, s_, f in TIERS])
    camp_pick = _case_pick("r_camp", [(_lit(c.id) if c.id else "NULL", c.weight) for c in CAMPAIGNS if c.always_on])
    chan_pick = _case_pick("r_chan", [(_lit(c), w_) for c, w_ in CHANNELS])
    items_pick = _case_pick("r_items", [(str(v), w_) for v, w_ in ITEMS_PER_ORDER])
    qty_pick = _case_pick("random()", [(str(v), w_) for v, w_ in QTY_PER_ITEM])
    return [
        "SET LOCAL statement_timeout = 0",
        "LOCK TABLE ecommerce.orders IN SHARE ROW EXCLUSIVE MODE",
        f"""CREATE TEMP TABLE bf_cust ON COMMIT DROP AS
            SELECT tier, array_agg(id) AS ids, count(*)::int AS n
              FROM (SELECT id, {tier_case("((id::bigint * 2654435761) % 1000)")} AS tier
                      FROM generate_series({SIM_CUSTOMER_MIN}, {SIM_CUSTOMER_MAX}) id) x
             GROUP BY tier""",
        f"""CREATE TEMP TABLE bf_orders ON COMMIT DROP AS
            SELECT (SELECT coalesce(max(id), 0) FROM ecommerce.orders) + (row_number() OVER (ORDER BY ts))::int AS id,
                   ts, tier, campaign_id, channel, n_items
              FROM (SELECT now() - random() * make_interval(secs => {seconds:.0f}) AS ts,
                           {tier_pick} AS tier, {camp_pick} AS campaign_id, {chan_pick} AS channel,
                           {items_pick} AS n_items
                      FROM (SELECT random() AS r_tier, random() AS r_camp, random() AS r_chan, random() AS r_items
                              FROM generate_series(1, {n})) r) g""",
        f"""CREATE TEMP TABLE bf_items ON COMMIT DROP AS
            SELECT o.id AS order_id, o.ts,
                   width_bucket(random(), ARRAY[{','.join(f'{c:.8f}' for c in cum)}]::float8[]) AS product_id,
                   {qty_pick} AS quantity
              FROM bf_orders o, generate_series(1, o.n_items) k""",
        """INSERT INTO ecommerce.orders (id, customer_id, status, total, channel, campaign_id, created_at, updated_at)
            SELECT o.id, c.ids[1 + floor(random() * c.n)::int],
                   CASE WHEN random() < 0.02 THEN 'cancelled'
                        WHEN now() - o.ts < interval '3 seconds' THEN 'pending'
                        WHEN now() - o.ts < interval '20 seconds' THEN 'confirmed'
                        WHEN now() - o.ts < interval '90 seconds' THEN 'shipped'
                        ELSE 'delivered' END,
                   t.total, o.channel, o.campaign_id, o.ts, o.ts
              FROM bf_orders o
              JOIN bf_cust c ON c.tier = o.tier
              JOIN (SELECT i.order_id, sum(p.price * i.quantity) AS total
                      FROM bf_items i JOIN ecommerce.products p ON p.id = i.product_id GROUP BY 1) t
                ON t.order_id = o.id""",
        """INSERT INTO ecommerce.order_items (order_id, product_id, quantity, unit_price, line_total, created_at)
            SELECT i.order_id, i.product_id, i.quantity, p.price, p.price * i.quantity, i.ts
              FROM bf_items i JOIN ecommerce.products p ON p.id = i.product_id
             ORDER BY i.order_id""",
        "SELECT setval('ecommerce.orders_id_seq', greatest((SELECT max(id) FROM ecommerce.orders), 1))",
    ]


def lakehouse_tables(lh):
    """The mock 'other systems' as CREATE OR REPLACE TABLE ... AS SELECT statements (Spark SQL), by table name."""
    plan, budgets, mix = inventory_plan(), campaign_budgets(), expected_mix()
    erp_rows = ",\n".join(
        f"({p.id}, {_lit(p.sku)}, {_lit(p.name)}, {_lit(p.category)}, {round(p.price * p.cost_ratio, 2):.2f}, "
        f"{p.price:.2f}, {_lit(SUPPLIERS[p.category][0])}, {_lit(SUPPLIERS[p.category][1])}, {p.lead_time_min}, "
        f"{max(10, int(round(plan[p.id]['restock_qty'], -2)))})" for p in PRODUCTS)
    acc, parts = 0, []
    for r, wt in zip(REGIONS[:-1], REGION_WEIGHTS[:-1]):
        acc += int(round(wt * 100))
        parts.append(f"WHEN pmod(id * 69069, 100) < {acc} THEN {_lit(r)}")
    region = f"CASE {' '.join(parts)} ELSE {_lit(REGIONS[-1])} END"
    camp_rows = ",\n".join(
        f"({_lit(c.id)}, {_lit(c.name)}, {_lit(c.channel)}, {budgets[c.id]:.2f}, {c.target_roas}, "
        f"{'true' if c.always_on else 'false'})" for c in CAMPAIGNS if c.id)
    per_min = DEFAULT_RATE * 60
    cats = ",\n".join(
        f"({_lit(c)}, {per_min * v['order_share']:.4f}, {per_min * mix['units_per_order'] * v['unit_share']:.4f}, "
        f"{per_min * mix['rev_per_order'] * v['revenue_share']:.4f})" for c, v in mix["by_category"].items())
    decay = math.log(HISTORY_LEVEL) / 364.0  # level(d) = exp(decay * d): 1.0 yesterday, 0.85 a year ago
    return {
        "erp_product_costs": f"""CREATE OR REPLACE TABLE {lh}.erp_product_costs
COMMENT 'Mock ERP extract: item master (item_number = storefront product id), standard unit cost, supplier and lead time (demo-scaled to minutes).'
AS SELECT CAST(item_number AS INT) AS item_number, sku, product_name, category,
          CAST(unit_cost AS DECIMAL(10,2)) AS unit_cost, CAST(list_price AS DECIMAL(10,2)) AS list_price,
          supplier, supplier_country, CAST(lead_time_minutes AS INT) AS lead_time_minutes,
          CAST(min_order_qty AS INT) AS min_order_qty, 'USD' AS currency, current_timestamp() AS extracted_at
FROM VALUES
{erp_rows}
AS t(item_number, sku, product_name, category, unit_cost, list_price, supplier, supplier_country, lead_time_minutes, min_order_qty)""",
        "crm_customers": f"""CREATE OR REPLACE TABLE {lh}.crm_customers
COMMENT 'Mock CRM extract: loyalty tier, segment, region and lifetime value for every simulated DataCart customer.'
AS SELECT CAST(id AS INT) AS customer_id,
          lower(concat(first_name, '.', last_name, CAST(id AS STRING), '@sim.datacart.example')) AS email,
          concat(first_name, ' ', last_name) AS full_name,
          loyalty_tier,
          CASE WHEN loyalty_tier = 'Platinum' THEN 'VIP'
               WHEN pmod(id * 40503, 100) < 22 THEN 'Deal seeker'
               WHEN pmod(id * 40503, 100) < 47 THEN 'Loyalist'
               WHEN pmod(id * 40503, 100) < 62 THEN 'New customer'
               WHEN pmod(id * 40503, 100) < 75 THEN 'At risk'
               ELSE 'Everyday shopper' END AS segment,
          region,
          CAST(CASE loyalty_tier WHEN 'Platinum' THEN 8000 + pmod(id * 7907, 12000)
                                 WHEN 'Gold' THEN 2500 + pmod(id * 7907, 5500)
                                 WHEN 'Silver' THEN 700 + pmod(id * 7907, 1800)
                                 ELSE 40 + pmod(id * 7907, 660) END AS DECIMAL(12,2)) AS lifetime_value,
          date_sub(current_date(), CAST(pmod(id * 97, 2500) AS INT)) AS signup_date,
          pmod(id * 31, 10) < 7 AS marketing_opt_in,
          current_timestamp() AS extracted_at
FROM (SELECT id, {first_name_expr("id", "spark")} AS first_name, {last_name_expr("id", "spark")} AS last_name,
             {tier_case("pmod(id * 2654435761, 1000)")} AS loyalty_tier, {region} AS region
        FROM range({SIM_CUSTOMER_MIN}, {SIM_CUSTOMER_MAX + 1}) AS r(id))""",
        "marketing_campaigns": f"""CREATE OR REPLACE TABLE {lh}.marketing_campaigns
COMMENT 'Mock ad-platform extract: campaigns, channels, daily budgets and flight dates.'
AS SELECT campaign_id, campaign_name, channel, CAST(daily_budget AS DECIMAL(14,2)) AS daily_budget,
          CAST(target_roas AS DOUBLE) AS target_roas, always_on,
          date_sub(current_date(), 45) AS start_date, date_add(current_date(), 320) AS end_date,
          'USD' AS currency, current_timestamp() AS extracted_at
FROM VALUES
{camp_rows}
AS t(campaign_id, campaign_name, channel, daily_budget, target_roas, always_on)""",
        "sales_history_minute": f"""CREATE OR REPLACE TABLE {lh}.sales_history_minute
CLUSTER BY (sale_date)
COMMENT 'Mock legacy data warehouse: {HISTORY_DAYS} days of DataCart sales by minute of day and category (archived orders).'
AS WITH days AS (
  SELECT date_sub(current_date(), CAST(d AS INT)) AS sale_date, exp({decay:.10f} * d) AS level
    FROM range(1, {HISTORY_DAYS + 1}) AS r(d)
), mins AS (
  SELECT CAST(m AS INT) AS minute_of_day, 1 + 0.06 * sin(2 * pi() * (m - 690) / 1440) AS diurnal
    FROM range(0, 1440) AS r(m)
), cats AS (
  SELECT * FROM VALUES
{cats}
  AS c(category, orders_pm, units_pm, revenue_pm)
), grid AS (
  SELECT d.sale_date, m.minute_of_day, c.category, c.orders_pm, c.units_pm, c.revenue_pm,
         d.level * m.diurnal
           * element_at(array(0.95, 0.96, 0.98, 1.0, 1.02, 1.06, 1.03), dayofweek(d.sale_date))
           * (0.9 + 0.2 * rand(2026)) AS f
    FROM days d CROSS JOIN mins m CROSS JOIN cats c
)
SELECT sale_date, minute_of_day, category,
       CAST(round(orders_pm * f) AS INT) AS orders,
       CAST(round(units_pm * f) AS INT) AS units,
       CAST(round(revenue_pm * f, 2) AS DECIMAL(14,2)) AS revenue
  FROM grid""",
    }


# COMMAND ----------

# ---- Real-Time warehouse and the Command Centre's queries ----

LIVE = f"`{LAKEBASE_CATALOG}`.`{PG_SCHEMA}`"  # live Postgres tables, as Unity Catalog sees them
LAKEHOUSE = f"`{CATALOG}`.`{LTAP_SCHEMA}`" if CATALOG else None  # mock Delta tables
LTAP_PG_TABLES = APP_TABLES
QUERY_DIR = f"{COMMAND_CENTRE_SOURCE_PATH}/server/queries"


def find_warehouse(name=None):
    name = name or RT_WAREHOUSE_NAME
    return next((wh for wh in w.warehouses.list() if wh.name == name), None)


def run_sql(warehouse_id, statement, timeout_s=120):
    """Run one statement through the Statement Execution API (the only API Real-Time warehouses accept).
    Returns (rows as dicts, milliseconds); raises on failure."""
    t0 = time.perf_counter()
    resp = w.statement_execution.execute_statement(
        statement=statement, warehouse_id=warehouse_id, wait_timeout="30s",
        on_wait_timeout=dsql.ExecuteStatementRequestOnWaitTimeout.CONTINUE,
        disposition=dsql.Disposition.INLINE, format=dsql.Format.JSON_ARRAY)
    done = {dsql.StatementState.SUCCEEDED, dsql.StatementState.FAILED, dsql.StatementState.CANCELED,
            dsql.StatementState.CLOSED}
    while resp.status is None or resp.status.state not in done:
        if time.perf_counter() - t0 > timeout_s:
            w.statement_execution.cancel_execution(resp.statement_id)
            raise TimeoutError(f"statement still running after {timeout_s}s")
        time.sleep(0.1)
        resp = w.statement_execution.get_statement(resp.statement_id)
    ms = (time.perf_counter() - t0) * 1000
    if resp.status.state != dsql.StatementState.SUCCEEDED:
        raise RuntimeError(resp.status.error.message if resp.status.error else str(resp.status.state))
    cols = [c.name for c in resp.manifest.schema.columns] if resp.manifest and resp.manifest.schema else []
    rows = [dict(zip(cols, r)) for r in ((resp.result.data_array if resp.result else None) or [])]
    return rows, ms


def template_values(tz=None):
    """Same placeholders as command_centre/server/live/sql.ts, so these are exactly the statements the app runs."""
    now = datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(tz or LTAP_TIMEZONE))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    return {"live": LIVE, "lh": LAKEHOUSE, "today_start": f"TIMESTAMP '{midnight:%Y-%m-%d %H:%M:%S}+00:00'",
            "local_date": f"DATE '{local.date().isoformat()}'", "tz_offset_s": str(int(local.utcoffset().total_seconds())),
            "sim_min": str(SIM_CUSTOMER_MIN), "sim_max": str(SIM_CUSTOMER_MAX)}


def tile_sql(tile, values=None):
    with open(f"{QUERY_DIR}/{tile}.sql") as f:
        sql = f.read()
    for k, v in (values or template_values()).items():
        sql = sql.replace("{{" + k + "}}", v)
    return sql.strip().rstrip(";")


def group_sql(tiles, values=None):
    """One statement per tile group, exactly like combine() in command_centre/server/live/sql.ts."""
    values = values or template_values()
    return "\nUNION ALL\n".join(
        f"SELECT '{t}' AS tile, to_json(struct(*), map('ignoreNullFields', 'false')) AS j FROM (\n{tile_sql(t, values)}\n) q_{t}"
        for t in tiles)


def tile_groups():
    with open(f"{QUERY_DIR}/groups.json") as f:
        return {k: v["tiles"] for k, v in json.load(f).items() if not k.startswith("_")}
