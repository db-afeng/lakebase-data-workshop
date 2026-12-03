import type { Application, Request, Response } from 'express';
import { z } from 'zod';
import type { Db, Queryable } from './db';
import {
  ANALYTICS_SCHEMA,
  INSIGHTS_TABLE,
  SENTIMENT_TABLE,
  getFeatures,
  invalidateFeatures,
  qualified,
} from './features';

const S = 'ecommerce';
const DEMO_EMAIL = 'demo.shopper@example.com';

class HttpError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type Handler = (req: Request, res: Response) => Promise<unknown>;

function wrap(fn: Handler) {
  return (req: Request, res: Response) => {
    fn(req, res).catch((e: unknown) => {
      const status = e instanceof HttpError ? e.status : 500;
      if (status === 500) console.error(`[api] ${req.method} ${req.path}:`, e);
      res.status(status).json({ error: (e as Error).message || 'Something went wrong' });
    });
  };
}

// ---------------------------------------------------------------------------------------------------------------
// Shopper identity: the Databricks Apps proxy forwards the signed-in user's email. Each workspace user becomes a
// customer row the first time they visit, so everyone sees their own cart, orders and reviews.
// ---------------------------------------------------------------------------------------------------------------
const customerIds = new Map<string, number>();

function displayName(email: string) {
  return email
    .split('@')[0]
    .split(/[._-]+/)
    .filter(Boolean)
    .map((p) => p[0].toUpperCase() + p.slice(1))
    .join(' ');
}

async function shopper(db: Db, req: Request): Promise<{ id: number; email: string; name: string }> {
  const email = (req.header('x-forwarded-email') || DEMO_EMAIL).toLowerCase();
  let id = customerIds.get(email);
  if (!id) {
    const found = await db.query<{ id: number }>(`SELECT id FROM ${S}.customers WHERE email = $1`, [email]);
    if (found.rows[0]) {
      id = found.rows[0].id;
    } else {
      await db.query(`INSERT INTO ${S}.customers (name, email) VALUES ($1, $2) ON CONFLICT (email) DO NOTHING`, [
        displayName(email),
        email,
      ]);
      const created = await db.query<{ id: number }>(`SELECT id FROM ${S}.customers WHERE email = $1`, [email]);
      id = created.rows[0].id;
    }
    customerIds.set(email, id);
  }
  return { id, email, name: displayName(email) };
}

// ---------------------------------------------------------------------------------------------------------------
// Optional reads from the synced tables. Any failure just means "not available (yet)".
// ---------------------------------------------------------------------------------------------------------------
interface Insight {
  product_id: number;
  sales_rank: number;
  units_sold_30d: number;
  stock_status: string;
}

async function insightsByProduct(db: Db): Promise<Map<number, Insight>> {
  const out = new Map<number, Insight>();
  const name = qualified(INSIGHTS_TABLE);
  if (!name || !(await getFeatures(db)).insights) return out;
  try {
    const { rows } = await db.query<Insight>(
      `SELECT product_id::int AS product_id, sales_rank::int AS sales_rank,
              units_sold_30d::int AS units_sold_30d, stock_status FROM ${name}`
    );
    for (const r of rows) out.set(r.product_id, r);
  } catch {
    invalidateFeatures();
  }
  return out;
}

async function sentimentByReview(db: Db, reviewIds: number[]): Promise<Map<number, string>> {
  const out = new Map<number, string>();
  const name = qualified(SENTIMENT_TABLE);
  if (!name || reviewIds.length === 0 || !(await getFeatures(db)).sentiment) return out;
  try {
    const { rows } = await db.query<{ review_id: number; sentiment: string | null }>(
      `SELECT review_id::int AS review_id, sentiment FROM ${name} WHERE review_id = ANY($1::int[])`,
      [reviewIds]
    );
    for (const r of rows) if (r.sentiment) out.set(r.review_id, r.sentiment);
  } catch {
    invalidateFeatures();
  }
  return out;
}

// ---------------------------------------------------------------------------------------------------------------
// SQL fragments
// ---------------------------------------------------------------------------------------------------------------
const PRODUCT_COLUMNS = `
  p.id, p.name, p.description, p.category, p.price::float8 AS price,
  COALESCE(i.quantity, 0)::int AS stock, COALESCE(i.reorder_level, 10)::int AS reorder_level,
  COALESCE(r.avg_rating, 0)::float8 AS avg_rating, COALESCE(r.review_count, 0)::int AS review_count`;

const PRODUCT_FROM = `
  FROM ${S}.products p
  LEFT JOIN ${S}.inventory i ON i.product_id = p.id
  LEFT JOIN (
    SELECT product_id, AVG(rating) AS avg_rating, COUNT(*) AS review_count
    FROM ${S}.reviews GROUP BY product_id
  ) r ON r.product_id = p.id`;

type ProductRow = {
  id: number;
  name: string;
  description: string;
  category: string;
  price: number;
  stock: number;
  reorder_level: number;
  avg_rating: number;
  review_count: number;
};

async function withInsights(db: Db, products: ProductRow[]) {
  const insights = await insightsByProduct(db);
  return products.map((p) => {
    const i = insights.get(p.id);
    return { ...p, sales_rank: i?.sales_rank ?? null, units_sold_30d: i?.units_sold_30d ?? null };
  });
}

async function cartFor(db: Queryable, customerId: number) {
  const { rows } = await db.query<{
    product_id: number;
    name: string;
    category: string;
    price: number;
    quantity: number;
    stock: number;
  }>(
    `SELECT c.product_id, p.name, p.category, p.price::float8 AS price, c.quantity,
            COALESCE(i.quantity, 0)::int AS stock
     FROM ${S}.cart_items c
     JOIN ${S}.products p ON p.id = c.product_id
     LEFT JOIN ${S}.inventory i ON i.product_id = c.product_id
     WHERE c.customer_id = $1
     ORDER BY c.added_at, c.product_id`,
    [customerId]
  );
  const items = rows.map((r) => ({
    ...r,
    line_total: Math.round(r.price * r.quantity * 100) / 100,
    in_stock: r.stock >= r.quantity,
  }));
  const subtotal = Math.round(items.reduce((s, i) => s + i.line_total, 0) * 100) / 100;
  return { items, subtotal, item_count: items.reduce((s, i) => s + i.quantity, 0) };
}

// ---------------------------------------------------------------------------------------------------------------
// Routes
// ---------------------------------------------------------------------------------------------------------------
export function registerRoutes(app: Application, db: Db) {
  app.get(
    '/api/runtime',
    wrap(async (req, res) => {
      const me = await shopper(db, req);
      const endpoint = (process.env.LAKEBASE_ENDPOINT || '').split('/');
      res.json({
        storage: db.kind,
        project: db.kind === 'lakebase' ? (endpoint[1] ?? null) : null,
        branch: db.kind === 'lakebase' ? (endpoint[3] ?? null) : null,
        analytics_schema: ANALYTICS_SCHEMA || null,
        shopper: me,
      });
    })
  );

  app.get(
    '/api/features',
    wrap(async (_req, res) => {
      res.json(await getFeatures(db));
    })
  );

  app.get(
    '/api/products',
    wrap(async (req, res) => {
      const category = typeof req.query.category === 'string' ? req.query.category : '';
      const search = typeof req.query.search === 'string' ? req.query.search : '';
      const params: unknown[] = [];
      const where: string[] = [];
      if (category) {
        params.push(category);
        where.push(`p.category = $${params.length}`);
      }
      if (search) {
        params.push(`%${search}%`);
        where.push(`p.name ILIKE $${params.length}`);
      }
      const { rows } = await db.query<ProductRow>(
        `SELECT ${PRODUCT_COLUMNS} ${PRODUCT_FROM} ${where.length ? 'WHERE ' + where.join(' AND ') : ''} ORDER BY p.id`,
        params
      );
      const cats = await db.query<{ category: string }>(`SELECT DISTINCT category FROM ${S}.products ORDER BY 1`);
      res.json({ products: await withInsights(db, rows), categories: cats.rows.map((c) => c.category) });
    })
  );

  app.get(
    '/api/products/:id',
    wrap(async (req, res) => {
      const id = Number(req.params.id);
      if (!Number.isInteger(id)) throw new HttpError(400, 'Invalid product id');
      const { rows } = await db.query<ProductRow>(`SELECT ${PRODUCT_COLUMNS} ${PRODUCT_FROM} WHERE p.id = $1`, [id]);
      if (!rows[0]) throw new HttpError(404, 'Product not found');
      const reviews = await db.query<{
        id: number;
        rating: number;
        title: string;
        body: string;
        created_at: string;
        reviewer: string;
      }>(
        `SELECT r.id, r.rating::int AS rating, r.title, r.body, r.created_at, c.name AS reviewer
         FROM ${S}.reviews r JOIN ${S}.customers c ON c.id = r.customer_id
         WHERE r.product_id = $1 ORDER BY r.created_at DESC, r.id DESC LIMIT 100`,
        [id]
      );
      const sentiments = await sentimentByReview(
        db,
        reviews.rows.map((r) => r.id)
      );
      const [product] = await withInsights(db, rows);
      res.json({
        product,
        reviews: reviews.rows.map((r) => ({ ...r, sentiment: sentiments.get(r.id) ?? null })),
      });
    })
  );

  app.get(
    '/api/featured',
    wrap(async (_req, res) => {
      const topRated = await db.query<ProductRow>(
        `SELECT ${PRODUCT_COLUMNS} ${PRODUCT_FROM}
         WHERE r.review_count >= 3 ORDER BY r.avg_rating DESC, r.review_count DESC LIMIT 4`
      );
      const bestSellers = await db.query<ProductRow>(
        `SELECT ${PRODUCT_COLUMNS} ${PRODUCT_FROM}
         JOIN (SELECT product_id, SUM(quantity) AS units FROM ${S}.order_items GROUP BY product_id) s
           ON s.product_id = p.id
         ORDER BY s.units DESC LIMIT 4`
      );
      const counts = await db.query<{ products: number; categories: number }>(
        `SELECT count(*)::int AS products, count(DISTINCT category)::int AS categories FROM ${S}.products`
      );
      res.json({
        top_rated: await withInsights(db, topRated.rows),
        best_sellers: await withInsights(db, bestSellers.rows),
        ...counts.rows[0],
      });
    })
  );

  // --- Cart (persisted in ecommerce.cart_items) ---
  app.get(
    '/api/cart',
    wrap(async (req, res) => {
      const me = await shopper(db, req);
      res.json(await cartFor(db, me.id));
    })
  );

  const CartBody = z.object({ product_id: z.number().int().positive(), quantity: z.number().int().min(0).max(99) });

  app.post(
    '/api/cart/items',
    wrap(async (req, res) => {
      const body = CartBody.safeParse({ quantity: 1, ...req.body });
      if (!body.success) throw new HttpError(400, 'Invalid cart item');
      const me = await shopper(db, req);
      const { product_id, quantity } = body.data;
      const stock = await db.query<{ stock: number }>(
        `SELECT COALESCE(i.quantity, 0)::int AS stock FROM ${S}.products p
         LEFT JOIN ${S}.inventory i ON i.product_id = p.id WHERE p.id = $1`,
        [product_id]
      );
      if (!stock.rows[0]) throw new HttpError(404, 'Product not found');
      if (stock.rows[0].stock < 1) throw new HttpError(409, 'This product is sold out');
      await db.query(
        `INSERT INTO ${S}.cart_items (customer_id, product_id, quantity) VALUES ($1, $2, $3)
         ON CONFLICT (customer_id, product_id) DO UPDATE
           SET quantity = LEAST(${S}.cart_items.quantity + EXCLUDED.quantity, 99)`,
        [me.id, product_id, Math.max(quantity, 1)]
      );
      res.json(await cartFor(db, me.id));
    })
  );

  app.put(
    '/api/cart/items',
    wrap(async (req, res) => {
      const body = CartBody.safeParse(req.body);
      if (!body.success) throw new HttpError(400, 'Invalid cart item');
      const me = await shopper(db, req);
      const { product_id, quantity } = body.data;
      if (quantity === 0) {
        await db.query(`DELETE FROM ${S}.cart_items WHERE customer_id = $1 AND product_id = $2`, [me.id, product_id]);
      } else {
        await db.query(`UPDATE ${S}.cart_items SET quantity = $3 WHERE customer_id = $1 AND product_id = $2`, [
          me.id,
          product_id,
          quantity,
        ]);
      }
      res.json(await cartFor(db, me.id));
    })
  );

  app.delete(
    '/api/cart',
    wrap(async (req, res) => {
      const me = await shopper(db, req);
      await db.query(`DELETE FROM ${S}.cart_items WHERE customer_id = $1`, [me.id]);
      res.json(await cartFor(db, me.id));
    })
  );

  // --- Checkout: one order with line items, stock decremented, all in one transaction ---
  app.post(
    '/api/checkout',
    wrap(async (req, res) => {
      const me = await shopper(db, req);
      const order = await db.transaction(async (tx) => {
        const cart = await cartFor(tx, me.id);
        if (cart.items.length === 0) throw new HttpError(400, 'Your cart is empty');
        // Lock the inventory rows we are about to decrement, so two checkouts cannot oversell.
        const locked = await tx.query<{ product_id: number; quantity: number }>(
          `SELECT product_id, quantity FROM ${S}.inventory WHERE product_id = ANY($1::int[]) FOR UPDATE`,
          [cart.items.map((i) => i.product_id)]
        );
        const stock = new Map(locked.rows.map((r) => [r.product_id, r.quantity]));
        for (const item of cart.items) {
          if ((stock.get(item.product_id) ?? 0) < item.quantity) {
            throw new HttpError(
              409,
              `Not enough stock for ${item.name} (only ${stock.get(item.product_id) ?? 0} left)`
            );
          }
        }
        const created = await tx.query<{ id: number }>(
          `INSERT INTO ${S}.orders (customer_id, status, total) VALUES ($1, 'pending', $2) RETURNING id`,
          [me.id, cart.subtotal]
        );
        const orderId = created.rows[0].id;
        for (const item of cart.items) {
          await tx.query(
            `INSERT INTO ${S}.order_items (order_id, product_id, quantity, unit_price, line_total)
             VALUES ($1, $2, $3, $4, $5)`,
            [orderId, item.product_id, item.quantity, item.price, item.line_total]
          );
          const updated = await tx.query(
            `UPDATE ${S}.inventory SET quantity = quantity - $2, updated_at = NOW()
             WHERE product_id = $1 AND quantity >= $2`,
            [item.product_id, item.quantity]
          );
          if (updated.rowCount !== 1) throw new HttpError(409, `Not enough stock for ${item.name}`);
        }
        await tx.query(`DELETE FROM ${S}.cart_items WHERE customer_id = $1`, [me.id]);
        return { id: orderId, total: cart.subtotal, item_count: cart.item_count };
      });
      res.status(201).json(order);
    })
  );

  app.get(
    '/api/orders',
    wrap(async (req, res) => {
      const me = await shopper(db, req);
      const orders = await db.query<{
        id: number;
        status: string;
        total: number;
        currency: string;
        created_at: string;
      }>(
        `SELECT id, status, total::float8 AS total, currency, created_at FROM ${S}.orders
         WHERE customer_id = $1 ORDER BY created_at DESC, id DESC LIMIT 50`,
        [me.id]
      );
      const items = await db.query<{ order_id: number; name: string; quantity: number; line_total: number }>(
        `SELECT oi.order_id, p.name, oi.quantity, oi.line_total::float8 AS line_total
         FROM ${S}.order_items oi JOIN ${S}.products p ON p.id = oi.product_id
         WHERE oi.order_id = ANY($1::int[]) ORDER BY oi.id`,
        [orders.rows.map((o) => o.id)]
      );
      res.json({
        orders: orders.rows.map((o) => ({ ...o, items: items.rows.filter((i) => i.order_id === o.id) })),
      });
    })
  );

  // --- Reviews ---
  const ReviewBody = z.object({
    rating: z.number().int().min(1).max(5),
    title: z.string().trim().min(1).max(120),
    body: z.string().trim().min(1).max(2000),
  });

  app.post(
    '/api/products/:id/reviews',
    wrap(async (req, res) => {
      const id = Number(req.params.id);
      const body = ReviewBody.safeParse(req.body);
      if (!Number.isInteger(id) || !body.success)
        throw new HttpError(400, 'A review needs a rating, a title and some text');
      const me = await shopper(db, req);
      const created = await db.query<{ id: number }>(
        `INSERT INTO ${S}.reviews (product_id, customer_id, rating, title, body) VALUES ($1, $2, $3, $4, $5) RETURNING id`,
        [id, me.id, body.data.rating, body.data.title, body.data.body]
      );
      res.status(201).json({ id: created.rows[0].id });
    })
  );

  // --- Insights: read straight from the synced table, no aggregation in the app ---
  app.get(
    '/api/insights',
    wrap(async (_req, res) => {
      const name = qualified(INSIGHTS_TABLE);
      if (!name || !(await getFeatures(db)).insights) {
        res.json({ available: false, products: [] });
        return;
      }
      try {
        const { rows } = await db.query(
          `SELECT product_id::int AS product_id, name, category, price::float8 AS price,
                  units_sold::int AS units_sold, revenue::float8 AS revenue, order_count::int AS order_count,
                  units_sold_30d::int AS units_sold_30d, revenue_30d::float8 AS revenue_30d,
                  sales_rank::int AS sales_rank, stock_on_hand::int AS stock_on_hand,
                  reorder_level::int AS reorder_level, stock_status,
                  avg_rating::float8 AS avg_rating, review_count::int AS review_count, refreshed_at
           FROM ${name} ORDER BY sales_rank`
        );
        res.json({ available: true, products: rows });
      } catch {
        invalidateFeatures();
        res.json({ available: false, products: [] });
      }
    })
  );
}
