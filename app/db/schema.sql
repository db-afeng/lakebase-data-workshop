-- DataCart storefront schema.
--
-- One file, two consumers:
--   * the app runs it at startup against its in-memory PGlite database (notebook 01), and
--   * notebook 02 runs it against your Lakebase project, as you, before seeding.
--
-- Every column type here is supported by Lakehouse Sync (notebook 04), and every table has a primary key
-- so the pipeline can rebuild its current state from the change feed.

CREATE SCHEMA IF NOT EXISTS ecommerce;

CREATE TABLE IF NOT EXISTS ecommerce.customers (
  id          SERIAL PRIMARY KEY,
  name        VARCHAR(100) NOT NULL,
  email       VARCHAR(255) NOT NULL UNIQUE,
  created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ecommerce.products (
  id           SERIAL PRIMARY KEY,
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
  created_at   TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ecommerce.order_items (
  id          SERIAL PRIMARY KEY,
  order_id    INTEGER       NOT NULL REFERENCES ecommerce.orders (id) ON DELETE CASCADE,
  product_id  INTEGER       NOT NULL REFERENCES ecommerce.products (id),
  quantity    INTEGER       NOT NULL CHECK (quantity > 0),
  unit_price  NUMERIC(10,2) NOT NULL,
  line_total  NUMERIC(10,2) NOT NULL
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
