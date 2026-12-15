-- DataCart storefront schema.
--
-- One file, two consumers:
--   * the app runs it at startup against its in-memory PGlite database (notebook 01), and
--   * notebook 02 runs it against your Lakebase project, as you, before seeding.
--
-- Every column type here is supported by Lakehouse Sync and by Lakehouse//RT (notebook 04 and 05), and every table
-- has a primary key so the pipeline can rebuild its current state from the change feed.
--
-- A few columns, the purchase_orders table and the functions at the end are only used from step 5 on (the Command
-- Centre and the traffic notebook). The storefront ignores them, and they're here from the start so the schema never
-- changes under Lakehouse Sync: altering a synced table makes it re-snapshot its change history.

CREATE SCHEMA IF NOT EXISTS ecommerce;

CREATE TABLE IF NOT EXISTS ecommerce.customers (
  id          SERIAL PRIMARY KEY,
  name        VARCHAR(100) NOT NULL,
  email       VARCHAR(255) NOT NULL UNIQUE,
  created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ecommerce.products (
  id           SERIAL PRIMARY KEY,
  sku          VARCHAR(20)   UNIQUE,  -- item number in the ERP extract (step 5)
  name         VARCHAR(200)  NOT NULL,
  description  TEXT          NOT NULL DEFAULT '',
  category     VARCHAR(50)   NOT NULL,
  price        NUMERIC(10,2) NOT NULL CHECK (price >= 0),
  created_at   TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ecommerce.inventory (
  product_id     INTEGER     PRIMARY KEY REFERENCES ecommerce.products (id),
  quantity       INTEGER     NOT NULL DEFAULT 0 CHECK (quantity >= 0),
  reorder_level  INTEGER     NOT NULL DEFAULT 10,
  warehouse      VARCHAR(50) NOT NULL DEFAULT 'US-East',
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ecommerce.orders (
  id           SERIAL PRIMARY KEY,
  customer_id  INTEGER       NOT NULL REFERENCES ecommerce.customers (id),
  status       VARCHAR(20)   NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'confirmed', 'shipped', 'delivered', 'cancelled')),
  total        NUMERIC(10,2) NOT NULL,
  currency     VARCHAR(3)    NOT NULL DEFAULT 'USD',
  channel      VARCHAR(20)   NOT NULL DEFAULT 'web',  -- web / mobile / marketplace (step 5)
  campaign_id  VARCHAR(32),                           -- ad campaign the order is attributed to; NULL = organic (step 5)
  created_at   TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ecommerce.order_items (
  id          SERIAL PRIMARY KEY,
  order_id    INTEGER       NOT NULL REFERENCES ecommerce.orders (id) ON DELETE CASCADE,
  product_id  INTEGER       NOT NULL REFERENCES ecommerce.products (id),
  quantity    INTEGER       NOT NULL CHECK (quantity > 0),
  unit_price  NUMERIC(10,2) NOT NULL,
  line_total  NUMERIC(10,2) NOT NULL,
  created_at  TIMESTAMPTZ   NOT NULL DEFAULT NOW()  -- when the line was sold, for velocity without a join (step 5)
);
CREATE INDEX IF NOT EXISTS order_items_order ON ecommerce.order_items (order_id);
CREATE INDEX IF NOT EXISTS order_items_product ON ecommerce.order_items (product_id);

CREATE TABLE IF NOT EXISTS ecommerce.cart_items (
  customer_id  INTEGER     NOT NULL REFERENCES ecommerce.customers (id),
  product_id   INTEGER     NOT NULL REFERENCES ecommerce.products (id),
  quantity     INTEGER     NOT NULL CHECK (quantity > 0),
  added_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (customer_id, product_id)
);

CREATE TABLE IF NOT EXISTS ecommerce.reviews (
  id           SERIAL PRIMARY KEY,
  product_id   INTEGER      NOT NULL REFERENCES ecommerce.products (id),
  customer_id  INTEGER      NOT NULL REFERENCES ecommerce.customers (id),
  rating       SMALLINT     NOT NULL CHECK (rating BETWEEN 1 AND 5),
  title        VARCHAR(120) NOT NULL,
  body         TEXT         NOT NULL,
  created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS reviews_product ON ecommerce.reviews (product_id, created_at DESC);

-- Replenishment (step 5): a purchase order is raised when stock drops below the reorder level and received after the
-- supplier's lead time (from the ERP extract in the lakehouse).
CREATE TABLE IF NOT EXISTS ecommerce.purchase_orders (
  id           SERIAL PRIMARY KEY,
  product_id   INTEGER     NOT NULL REFERENCES ecommerce.products (id),
  quantity     INTEGER     NOT NULL CHECK (quantity > 0),
  status       VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'received')),
  ordered_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  eta          TIMESTAMPTZ NOT NULL,
  received_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS purchase_orders_open ON ecommerce.purchase_orders (product_id) WHERE status = 'open';

-- ---------------------------------------------------------------------------------------------------------------------
-- Functions for the traffic notebook (step 6). The storefront doesn't call them.

-- place_order: one checkout in one statement, so each simulated order costs one round trip.
-- Same semantics as the storefront's checkout transaction: lock the inventory rows (in product order, so concurrent
-- checkouts can't deadlock), refuse the whole order if any item is short, insert the order and its lines at the
-- current price, decrement stock, and optionally clear the shopper's cart.
--   p_items: JSON array of {"p": product_id, "q": quantity}
--   returns: the new order id, or -1 if an item is out of stock (a lost sale)
CREATE OR REPLACE FUNCTION ecommerce.place_order(
  p_customer   integer,
  p_items      json,
  p_campaign   text DEFAULT NULL,
  p_channel    text DEFAULT 'web',
  p_clear_cart boolean DEFAULT false
) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
  v_pids  integer[];
  v_qtys  integer[];
  v_short integer;
  v_total numeric(12,2);
  v_order integer;
BEGIN
  SELECT array_agg(pid ORDER BY pid), array_agg(qty ORDER BY pid)
    INTO v_pids, v_qtys
    FROM (SELECT (e->>'p')::int AS pid, sum((e->>'q')::int)::int AS qty
            FROM json_array_elements(p_items) e GROUP BY 1) r;
  IF v_pids IS NULL THEN
    RETURN -1;
  END IF;

  PERFORM 1 FROM ecommerce.inventory WHERE product_id = ANY (v_pids) ORDER BY product_id FOR UPDATE;

  SELECT count(*) INTO v_short
    FROM unnest(v_pids, v_qtys) AS r(pid, qty)
    LEFT JOIN ecommerce.inventory i ON i.product_id = r.pid
   WHERE i.quantity IS NULL OR i.quantity < r.qty;
  IF v_short > 0 THEN
    RETURN -1;
  END IF;

  SELECT sum(p.price * r.qty) INTO v_total
    FROM unnest(v_pids, v_qtys) AS r(pid, qty) JOIN ecommerce.products p ON p.id = r.pid;

  INSERT INTO ecommerce.orders (customer_id, status, total, channel, campaign_id)
  VALUES (p_customer, 'pending', v_total, coalesce(p_channel, 'web'), p_campaign)
  RETURNING id INTO v_order;

  INSERT INTO ecommerce.order_items (order_id, product_id, quantity, unit_price, line_total)
  SELECT v_order, r.pid, r.qty, p.price, p.price * r.qty
    FROM unnest(v_pids, v_qtys) AS r(pid, qty) JOIN ecommerce.products p ON p.id = r.pid;

  UPDATE ecommerce.inventory i
     SET quantity = i.quantity - r.qty, updated_at = now()
    FROM unnest(v_pids, v_qtys) AS r(pid, qty)
   WHERE i.product_id = r.pid;

  IF p_clear_cart THEN
    DELETE FROM ecommerce.cart_items WHERE customer_id = p_customer;
  END IF;
  RETURN v_order;
END;
$$;

-- advance_orders: move recent orders along the fulfilment pipeline (the traffic notebook calls it every second).
-- p_since_id bounds the work to a primary-key range scan over recent orders, so the status column needs no index.
-- Only simulated customers' orders move, so a real storefront order keeps its status. Returns the number changed.
CREATE OR REPLACE FUNCTION ecommerce.advance_orders(
  p_since_id      integer,
  p_sim_min       integer,
  p_sim_max       integer,
  p_confirm_after interval DEFAULT '3 seconds',
  p_ship_after    interval DEFAULT '20 seconds',
  p_deliver_after interval DEFAULT '90 seconds',
  p_cancel_rate   double precision DEFAULT 0.02
) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
  n integer;
BEGIN
  UPDATE ecommerce.orders o
     SET status = CASE
                    WHEN o.status = 'pending' AND random() < p_cancel_rate THEN 'cancelled'
                    WHEN o.status = 'pending' THEN 'confirmed'
                    WHEN o.status = 'confirmed' THEN 'shipped'
                    ELSE 'delivered' END,
         updated_at = now()
   WHERE o.id >= p_since_id
     AND o.customer_id BETWEEN p_sim_min AND p_sim_max
     AND ((o.status = 'pending'   AND o.created_at < now() - p_confirm_after)
       OR (o.status = 'confirmed' AND o.created_at < now() - p_ship_after)
       OR (o.status = 'shipped'   AND o.created_at < now() - p_deliver_after));
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END;
$$;

-- replenish: receive purchase orders whose ETA has passed, then raise one for each product below its reorder level
-- that has none open. Lead times (minutes) and restock sizes come from the caller (the ERP data):
--   p_lead: JSON object {"<product_id>": lead_time_minutes, ...}; p_restock: {"<product_id>": restock_qty, ...}
CREATE OR REPLACE FUNCTION ecommerce.replenish(p_lead json, p_restock json)
RETURNS TABLE (raised integer, received integer)
LANGUAGE plpgsql AS $$
DECLARE
  r1 integer;
  r2 integer;
BEGIN
  WITH due AS (
    UPDATE ecommerce.purchase_orders po SET status = 'received', received_at = now()
     WHERE po.status = 'open' AND po.eta <= now()
    RETURNING po.product_id, po.quantity
  ), agg AS (SELECT product_id, sum(quantity)::int AS qty FROM due GROUP BY 1)
  UPDATE ecommerce.inventory i SET quantity = i.quantity + agg.qty, updated_at = now()
    FROM agg WHERE i.product_id = agg.product_id;
  GET DIAGNOSTICS r2 = ROW_COUNT;

  INSERT INTO ecommerce.purchase_orders (product_id, quantity, eta)
  SELECT i.product_id,
         coalesce((p_restock ->> i.product_id::text)::int, 1000),
         now() + make_interval(mins => coalesce((p_lead ->> i.product_id::text)::int, 10))
    FROM ecommerce.inventory i
   WHERE i.quantity < i.reorder_level
     AND NOT EXISTS (SELECT 1 FROM ecommerce.purchase_orders po
                      WHERE po.product_id = i.product_id AND po.status = 'open');
  GET DIAGNOSTICS r1 = ROW_COUNT;
  RETURN QUERY SELECT r1, r2;
END;
$$;
