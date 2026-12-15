# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 6: Black Friday traffic (runs until you stop it)
# MAGIC
# MAGIC This notebook plays thousands of shoppers. It writes straight into your Lakebase `ecommerce` tables, the same
# MAGIC tables the storefront uses, while the **DataCart Command Centre** (step 5) reads them live through the Real-Time
# MAGIC warehouse.
# MAGIC
# MAGIC ![The workshop map: Lakebase project (0), the app on PGlite (1), seeded Lakebase tables (2), the app on Lakebase (3), the lakehouse loop with a pipeline and synced tables (4), live analytics with a Real-Time warehouse (5) and simulated traffic (6), with step 6 highlighted](./images/workshop_step6.png)
# MAGIC
# MAGIC First it gets the store ready, every run:
# MAGIC * **Stocks the shelves** for `TRAFFIC_ORDERS_PER_SECOND`: enough that normal traffic never runs out, while a flash
# MAGIC   sale can.
# MAGIC * **Fills in the history gap**: simulated orders from the end of the last run (at most `TRAFFIC_BACKFILL_HOURS`
# MAGIC   back) up to now, so the Command Centre's "today" and "vs last year" don't have a hole in them. The first run
# MAGIC   loads the full `TRAFFIC_BACKFILL_HOURS` (~50k orders an hour at the default rate, in seconds).
# MAGIC
# MAGIC Then it runs the store:
# MAGIC
# MAGIC | Every | What it does |
# MAGIC |---|---|
# MAGIC | order | `SELECT ecommerce.place_order(...)`: one checkout, one transaction, one round trip. Out of stock = a lost sale |
# MAGIC | 0.25 s | Fills carts (about a third of the order rate). 30% check out a few seconds later, the rest are abandoned |
# MAGIC | 1 s | Moves recent orders along: pending > confirmed > shipped > delivered (2% cancelled) |
# MAGIC | 2 s | Raises purchase orders below the reorder level and receives them after the supplier's lead time |
# MAGIC | 15 s | Sweeps carts abandoned for 10 minutes |
# MAGIC
# MAGIC Scheduled scenarios (minutes after start, from `workshop_variables`):
# MAGIC * **Flash sale** (`TRAFFIC_FLASH_SALES_AT`): 90 seconds of 3x traffic on one category, attributed to the `FLASHSALE` campaign.
# MAGIC * **Stockout pressure** (`TRAFFIC_STOCKOUT_AT`): one long-lead product (the Camping Tent first) is hammered for 3
# MAGIC   minutes and runs out well before its purchase order arrives.
# MAGIC
# MAGIC Only simulated customers (ids 1,000,001 to 1,050,000) place these orders, and only their orders change status, so
# MAGIC your own storefront orders are left alone.
# MAGIC
# MAGIC **Action:** **Run all**, then switch to the Command Centre. The last cell runs for `TRAFFIC_MINUTES` (default 10;
# MAGIC `0` = no limit) and prints a status line every 10 seconds. **To stop early, press Interrupt** (or **Cancel**
# MAGIC on the cell). Run it again any time; nothing needs resetting.

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary,pool]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

# MAGIC %run ./_ltap_config

# COMMAND ----------

import statistics
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import psycopg
from psycopg_pool import ConnectionPool

target = lakebase_target(PROJECT_NAME, BRANCH)
with pg_connect(target) as conn:
    if not conn.execute("SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname = 'ecommerce' AND p.proname = 'place_order'").fetchone():
        raise RuntimeError("ecommerce.place_order() is missing: your tables come from an older 02_seed_lakebase. "
                           "Run 99_cleanup, then steps 0-4 again.")

_token = {"value": None, "at": 0.0}
_token_lock = threading.Lock()


def lakebase_token():
    """OAuth tokens last an hour; mint a new one every 15 minutes so long runs keep connecting."""
    with _token_lock:
        if _token["value"] is None or time.time() - _token["at"] > 900:
            _token["value"] = w.postgres.generate_database_credential(endpoint=target["endpoint"]).token
            _token["at"] = time.time()
        return _token["value"]


class LakebaseConnection(psycopg.Connection):
    """Every new pooled connection logs in with a current token."""

    @classmethod
    def connect(cls, conninfo="", **kwargs):
        kwargs["password"] = lakebase_token()
        return super().connect(conninfo, **kwargs)


# COMMAND ----------

# MAGIC %md
# MAGIC ### Get the store ready: stock and history

# COMMAND ----------

# Where the last run (or backfill) ended: the newest simulated order with at least 30 others in the minute before it.
# Isolated orders, like the freshness check in 05, don't count as traffic.
LAST_RUN_SQL = """
    SELECT extract(epoch FROM now() - max(created_at)) FROM (
      SELECT created_at, count(*) OVER (ORDER BY created_at RANGE BETWEEN interval '60 seconds' PRECEDING AND CURRENT ROW) AS n
        FROM ecommerce.orders
       WHERE customer_id BETWEEN %s AND %s AND created_at >= now() - make_interval(secs => %s)) x
     WHERE n >= 30"""
with pg_connect(target) as conn:
    conn.execute(pg_restock_statement(TRAFFIC_ORDERS_PER_SECOND))
    last_sim = conn.execute(LAST_RUN_SQL, (SIM_CUSTOMER_MIN, SIM_CUSTOMER_MAX, TRAFFIC_BACKFILL_HOURS * 3600)).fetchone()[0]
print(f"Shelves stocked for {TRAFFIC_ORDERS_PER_SECOND:g} orders/s.")

gap_s = min(float(last_sim) if last_sim is not None else float("inf"), TRAFFIC_BACKFILL_HOURS * 3600)
if gap_s >= 60:
    t0 = time.time()
    with pg_connect(target) as conn:
        with conn.transaction():
            for stmt in pg_backfill_statements(gap_s, TRAFFIC_ORDERS_PER_SECOND * 0.92):
                conn.execute(stmt)
        conn.execute("ANALYZE ecommerce.orders")
        conn.execute("ANALYZE ecommerce.order_items")
    print(f"Filled in {int(TRAFFIC_ORDERS_PER_SECOND * 0.92 * gap_s):,} simulated orders over the last "
          f"{gap_s / 60:.0f} min in {time.time() - t0:.0f}s.")
else:
    print("No history gap to fill." if TRAFFIC_BACKFILL_HOURS else "TRAFFIC_BACKFILL_HOURS = 0: no history fill.")

# COMMAND ----------

FLASH_SECONDS, FLASH_MULTIPLIER, STOCKOUT_SECONDS = 90, 3.0, 180
CART_RATE_FRACTION, CART_CONVERSION = 0.35, 0.30
FLASH_CYCLE = ["Outdoors", "Electronics", "Sports", "Home", "Clothing"]
STOCKOUT_CYCLE = sorted([p for p in PRODUCTS if p.lead_time_min >= 11], key=lambda p: -p.lead_time_min)


class Traffic:
    """Weighted choices that mirror expected_mix(), so the lakehouse history lines up with this traffic."""

    def __init__(self):
        self.rng = random.Random()
        self.p_weights = [p.weight for p in PRODUCTS]
        by_tier = {t: [] for t, _, _ in TIERS}
        for cid in range(SIM_CUSTOMER_MIN, SIM_CUSTOMER_MAX + 1):
            by_tier[tier_of(cid)].append(cid)
        self.tiers = [(t, by_tier[t]) for t, _, _ in TIERS]
        self.tier_weights = [s * f for _, s, f in TIERS]
        self.campaigns = [c for c in CAMPAIGNS if c.always_on]

    def customer(self):
        return self.rng.choice(self.rng.choices(self.tiers, self.tier_weights)[0][1])

    def _n(self, dist):
        return self.rng.choices([v for v, _ in dist], [w_ for _, w_ in dist])[0]

    def items(self, category=None, focus=0.6):
        out = []
        for _ in range(self._n(ITEMS_PER_ORDER)):
            if category and self.rng.random() < focus:
                pool = [p for p in PRODUCTS if p.category == category]
                p = self.rng.choices(pool, [x.weight for x in pool])[0]
            else:
                p = self.rng.choices(PRODUCTS, self.p_weights)[0]
            out.append({"p": p.id, "q": self._n(QTY_PER_ITEM)})
        return out

    def campaign(self):
        return self.rng.choices(self.campaigns, [c.weight for c in self.campaigns])[0].id

    def channel(self):
        return self.rng.choices([c for c, _ in CHANNELS], [w_ for _, w_ in CHANNELS])[0]


class LoadGen:
    def __init__(self, rate, workers=24):
        self.rate, self.running, self.t0 = rate, True, time.time()
        self.flash = self.stockout = None  # (until, category or product)
        self.n_flash = self.n_stockout = 0
        self.tr = Traffic()
        self.lock = threading.Lock()
        self.placed = self.lost = self.errors = self.carts = self.advanced = self.pos_raised = self.pos_received = 0
        self.last_error = ""
        self.latencies = deque(maxlen=4000)
        self.ready_carts = deque()
        self.lead_json, self.restock_json = replenish_params(rate)
        self.pool = ConnectionPool(
            kwargs=dict(host=target["host"], port=5432, dbname=PG_DATABASE, user=USER_EMAIL, sslmode="require",
                        application_name="datacart-traffic", autocommit=True,
                        # Simulated traffic only: don't wait for each commit's WAL flush while holding inventory locks.
                        options="-c synchronous_commit=off"),
            connection_class=LakebaseConnection, min_size=8, max_size=workers + 4, max_lifetime=1800, open=False)
        self.executor = ThreadPoolExecutor(max_workers=workers)
        self.inflight = 0

    def error(self, e):
        with self.lock:
            self.errors += 1
            self.last_error = str(e).splitlines()[0][:160]

    # ---- rate model ----
    def current_rates(self):
        now = time.time()
        t = now - self.t0
        organic = max(0.0, self.rate * (1 + 0.07 * math.sin(t / 37) + 0.04 * math.sin(t / 11.3)))
        flash = 0.0
        if self.flash and now < self.flash[0]:
            left = self.flash[0] - now
            flash = self.rate * (FLASH_MULTIPLIER - 1) * max(0.0, min(1.0, (FLASH_SECONDS - left) / 5, left / 15))
        elif self.flash:
            self.flash = None
        stockout = 0.0
        if self.stockout and now < self.stockout[0]:
            stockout = max(5.0, self.rate * 0.4)
        elif self.stockout:
            self.stockout = None
        return {"organic": organic, "flash": flash, "stockout": stockout}

    def start_flash(self):
        category = FLASH_CYCLE[self.n_flash % len(FLASH_CYCLE)]
        self.n_flash += 1
        self.flash = (time.time() + FLASH_SECONDS, category)
        print(f">>> FLASH SALE: {category}, 3x traffic for {FLASH_SECONDS}s (campaign FLASHSALE)")

    def start_stockout(self):
        product = STOCKOUT_CYCLE[self.n_stockout % len(STOCKOUT_CYCLE)]
        self.n_stockout += 1
        self.stockout = (time.time() + STOCKOUT_SECONDS, product)
        print(f">>> STOCKOUT PRESSURE: {product.name} ({product.sku}, {product.lead_time_min} min lead time) "
              f"for {STOCKOUT_SECONDS // 60} min")

    # ---- workers ----
    def place(self, customer, items, campaign, channel, clear_cart):
        t = time.perf_counter()
        try:
            with self.pool.connection() as conn:
                oid = conn.execute("SELECT ecommerce.place_order(%s, %s::json, %s, %s, %s)",
                                   (customer, json.dumps(items), campaign, channel, clear_cart)).fetchone()[0]
            with self.lock:
                self.latencies.append((time.perf_counter() - t) * 1000)
                if oid and oid > 0:
                    self.placed += 1
                else:
                    self.lost += 1
        except Exception as e:  # keep going; the status line shows the latest error
            self.error(e)
        finally:
            with self.lock:
                self.inflight -= 1

    def spawn(self, kind):
        if self.inflight > 200:  # backpressure: shed rather than queue forever
            self.error("too many orders in flight (Lakebase is slower than the target rate)")
            return
        tr = self.tr
        if kind == "flash" and self.flash:
            args = (tr.customer(), tr.items(self.flash[1]), "FLASHSALE", tr.rng.choice(["mobile", "mobile", "web"]), False)
        elif kind == "stockout" and self.stockout:
            args = (tr.customer(), [{"p": self.stockout[1].id, "q": tr.rng.choice([2, 3, 4, 5])}], tr.campaign(),
                    tr.channel(), False)
        elif self.ready_carts and tr.rng.random() < 0.5:
            customer, items = self.ready_carts.popleft()
            args = (customer, items, tr.campaign(), tr.channel(), True)
        else:
            args = (tr.customer(), tr.items(), tr.campaign(), tr.channel(), False)
        with self.lock:
            self.inflight += 1
        self.executor.submit(self.place, *args)

    def order_scheduler(self):
        """Open loop: orders are due at the target rate whether or not earlier ones have finished."""
        owed, last = {"organic": 0.0, "flash": 0.0, "stockout": 0.0}, time.perf_counter()
        while self.running:
            time.sleep(0.01)
            now = time.perf_counter()
            dt, last = now - last, now
            for kind, r in self.current_rates().items():
                owed[kind] += r * dt
                while owed[kind] >= 1:
                    owed[kind] -= 1
                    self.spawn(kind)

    def cart_worker(self):
        pending, owed, last = deque(), 0.0, time.perf_counter()
        while self.running:
            time.sleep(0.25)
            now = time.perf_counter()
            dt, last = now - last, now
            owed += self.current_rates()["organic"] * CART_RATE_FRACTION * dt
            batch = []
            while owed >= 1:
                owed -= 1
                customer, items = self.tr.customer(), self.tr.items()
                batch.append((customer, items))
                if self.tr.rng.random() < CART_CONVERSION:
                    pending.append((time.time() + self.tr.rng.uniform(4, 45), customer, items))
            while pending and pending[0][0] <= time.time():
                _, customer, items = pending.popleft()
                self.ready_carts.append((customer, items))
            if not batch:
                continue
            rows = {}
            for customer, items in batch:
                for it in items:
                    rows[(customer, it["p"])] = rows.get((customer, it["p"]), 0) + it["q"]
            values = ",".join(f"({c},{p},{q})" for (c, p), q in rows.items())
            try:
                with self.pool.connection() as conn:
                    conn.execute(f"""INSERT INTO ecommerce.cart_items (customer_id, product_id, quantity) VALUES {values}
                        ON CONFLICT (customer_id, product_id)
                        DO UPDATE SET quantity = LEAST(ecommerce.cart_items.quantity + EXCLUDED.quantity, 99), added_at = now()""")
                with self.lock:
                    self.carts += len(batch)
            except Exception as e:
                self.error(e)

    def housekeeping(self):
        tick, marks = 0, deque()  # (time, max order id): status updates only scan the last few minutes of orders
        while self.running:
            time.sleep(1.0)
            tick += 1
            try:
                with self.pool.connection() as conn:
                    if tick % 10 == 1:
                        marks.append((time.time(), conn.execute("SELECT coalesce(max(id), 0) FROM ecommerce.orders").fetchone()[0]))
                        while len(marks) > 1 and marks[1][0] < time.time() - 180:
                            marks.popleft()
                    since = max(0, marks[0][1] - int(self.rate * 30)) if marks else 0
                    n = conn.execute("SELECT ecommerce.advance_orders(%s, %s, %s)",
                                     (since, SIM_CUSTOMER_MIN, SIM_CUSTOMER_MAX)).fetchone()[0] or 0
                    with self.lock:
                        self.advanced += n
                    if tick % 2 == 0:
                        raised, received = conn.execute("SELECT * FROM ecommerce.replenish(%s::json, %s::json)",
                                                        (self.lead_json, self.restock_json)).fetchone()
                        with self.lock:
                            self.pos_raised += raised or 0
                            self.pos_received += received or 0
                    if tick % 15 == 0:
                        conn.execute("DELETE FROM ecommerce.cart_items WHERE added_at < now() - interval '10 minutes' "
                                     "AND customer_id BETWEEN %s AND %s", (SIM_CUSTOMER_MIN, SIM_CUSTOMER_MAX))
            except Exception as e:
                self.error(e)

    def status(self):
        with self.lock:
            lat = sorted(self.latencies)
            self.latencies.clear()
        p = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))] if lat else 0  # noqa: E731
        rates = self.current_rates()
        scen = []
        if self.flash:
            scen.append(f"FLASH SALE {self.flash[1]} {self.flash[0] - time.time():.0f}s left")
        if self.stockout:
            scen.append(f"STOCKOUT {self.stockout[1].name} {self.stockout[0] - time.time():.0f}s left")
        return (f"[{time.strftime('%H:%M:%S')}] target {sum(rates.values()):5.1f}/s | {self.placed:,} orders, "
                f"{self.lost:,} lost | p50 {p(0.5):.0f} ms p95 {p(0.95):.0f} ms | {self.carts:,} carts | "
                f"{self.advanced:,} status updates | POs {self.pos_raised} raised {self.pos_received} received"
                + (f" | {' | '.join(scen)}" if scen else "")
                + (f" | {self.errors} errors, last: {self.last_error}" if self.errors else ""))


# COMMAND ----------

# MAGIC %md
# MAGIC ### Run the traffic
# MAGIC Press **Interrupt** at the top of the notebook (or **Cancel** on this cell) to stop early.

# COMMAND ----------

gen = LoadGen(TRAFFIC_ORDERS_PER_SECOND)
print(f"Opening connections to {target['host'].split('.')[0]} ...")
gen.pool.open(wait=True, timeout=120)
flash_due, stockout_due = list(TRAFFIC_FLASH_SALES_AT), list(TRAFFIC_STOCKOUT_AT)
limit = f"for {TRAFFIC_MINUTES:g} min" if TRAFFIC_MINUTES > 0 else "until you interrupt it"
print(f"Traffic: {TRAFFIC_ORDERS_PER_SECOND:g} orders/s {limit}; flash sales at {flash_due or 'never'} min, "
      f"stockout at {stockout_due or 'never'} min")
threads = [threading.Thread(target=f, daemon=True) for f in (gen.order_scheduler, gen.cart_worker, gen.housekeeping)]
for t in threads:
    t.start()
gen.t0 = start = time.time()
try:
    next_status = start + 10
    while TRAFFIC_MINUTES <= 0 or time.time() - start < TRAFFIC_MINUTES * 60:
        time.sleep(0.5)
        minutes = (time.time() - start) / 60
        if flash_due and minutes >= flash_due[0]:
            flash_due.pop(0)
            gen.start_flash()
        if stockout_due and minutes >= stockout_due[0]:
            stockout_due.pop(0)
            gen.start_stockout()
        if time.time() >= next_status:
            print(gen.status())
            next_status += 10
except KeyboardInterrupt:
    print("Interrupted.")
finally:
    gen.running = False
    for t in threads:
        t.join(timeout=5)
    gen.executor.shutdown(wait=True, cancel_futures=True)
    gen.pool.close()
    elapsed = time.time() - start
    print(f"Stopped after {elapsed / 60:.1f} min: {gen.placed:,} orders placed ({gen.placed / max(elapsed, 1):.1f}/s), "
          f"{gen.lost:,} lost to stockouts, {gen.errors:,} errors.")
