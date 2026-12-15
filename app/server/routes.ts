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
    // Server-Timing shows the app's own time in the browser's Network tab (Timing), apart from network time.
    const start = performance.now();
    const json = res.json.bind(res);
    res.json = (body) => {
      if (!res.headersSent) res.setHeader('Server-Timing', `app;dur=${(performance.now() - start).toFixed(1)}`);
      return json(body);
    };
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
    // Insert-or-find in one statement: `ins` returns the new id, or the SELECT finds the existing row.
    const { rows } = await db.query<{ id: number }>(
      `WITH ins AS (
         INSERT INTO ${S}.customers (name, email) VALUES ($1, $2) ON CONFLICT (email) DO NOTHING RETURNING id
       )
       SELECT id FROM ins UNION ALL SELECT id FROM ${S}.customers WHERE email = $2 LIMIT 1`,
      [displayName(email), email]
    );
    id = rows[0].id;
    customerIds.set(email, id);
  }
  return { id, email, name: displayName(email) };
}

// ---------------------------------------------------------------------------------------------------------------
// Optional reads from the synced tables. They are LEFT JOINed into the main query (no extra round trip), and any
// failure just means "not available (yet)": the query runs again without them.
// ---------------------------------------------------------------------------------------------------------------
interface Analytics {
  insights: string | null; // quoted table name, or null when the table is not readable
  sentiment: string | null;
}

const NO_ANALYTICS: Analytics = { insights: null, sentiment: null };

async function withAnalytics<T>(db: Db, run: (a: Analytics) => Promise<T>): Promise<T> {
  const f = await getFeatures(db);
  const a: Analytics = {
    insights: f.insights ? qualified(INSIGHTS_TABLE) : null,
    sentiment: f.sentiment ? qualified(SENTIMENT_TABLE) : null,
  };
  if (!a.insights && !a.sentiment) return run(NO_ANALYTICS);
  try {
    return await run(a);
  } catch (e) {
    if (e instanceof HttpError) throw e;
    invalidateFeatures(); // e.g. the sync replaced the table: re-check soon, serve the page without it now
    return run(NO_ANALYTICS);
  }
}

// ---------------------------------------------------------------------------------------------------------------
// SQL fragments
// ---------------------------------------------------------------------------------------------------------------
/** Products with stock, ratings and (once synced) the best-seller columns from product_insights. */
function productSelect(a: Analytics) {
  return `
  SELECT p.id, p.name, p.description, p.category, p.price::float8 AS price,
    COALESCE(i.quantity, 0)::int AS stock, COALESCE(i.reorder_level, 10)::int AS reorder_level,
    COALESCE(r.avg_rating, 0)::float8 AS avg_rating, COALESCE(r.review_count, 0)::int AS review_count,
    ${a.insights ? 'pi.sales_rank::int' : 'NULL::int'} AS sales_rank,
    ${a.insights ? 'pi.units_sold_30d::int' : 'NULL::int'} AS units_sold_30d
  FROM ${S}.products p
  LEFT JOIN ${S}.inventory i ON i.product_id = p.id
  LEFT JOIN (
    SELECT product_id, AVG(rating) AS avg_rating, COUNT(*) AS review_count
    FROM ${S}.reviews GROUP BY product_id
  ) r ON r.product_id = p.id
  ${a.insights ? `LEFT JOIN ${a.insights} pi ON pi.product_id = p.id` : ''}`;
}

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
  sales_rank: number | null;
  units_sold_30d: number | null;
};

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
      // Independent queries run in parallel on separate pooled connections: one round trip of waiting, not two.
      const [products, cats] = await withAnalytics(db, (a) =>
        Promise.all([
          db.query<ProductRow>(
            `${productSelect(a)} ${where.length ? 'WHERE ' + where.join(' AND ') : ''} ORDER BY p.id`,
            params
          ),
          db.query<{ category: string }>(`SELECT DISTINCT category FROM ${S}.products ORDER BY 1`),
        ])
      );
      res.json({ products: products.rows, categories: cats.rows.map((c) => c.category) });
    })
  );

  app.get(
    '/api/products/:id',
    wrap(async (req, res) => {
      const id = Number(req.params.id);
      if (!Number.isInteger(id)) throw new HttpError(400, 'Invalid product id');
      const [product, reviews] = await withAnalytics(db, (a) =>
        Promise.all([
          db.query<ProductRow>(`${productSelect(a)} WHERE p.id = $1`, [id]),
          db.query<{
            id: number;
            rating: number;
            title: string;
            body: string;
            created_at: string;
            reviewer: string;
            sentiment: string | null;
          }>(
            `SELECT r.id, r.rating::int AS rating, r.title, r.body, r.created_at, c.name AS reviewer,
                    ${a.sentiment ? 'rs.sentiment' : 'NULL::text'} AS sentiment
             FROM ${S}.reviews r JOIN ${S}.customers c ON c.id = r.customer_id
             ${a.sentiment ? `LEFT JOIN ${a.sentiment} rs ON rs.review_id = r.id` : ''}
             WHERE r.product_id = $1 ORDER BY r.created_at DESC, r.id DESC LIMIT 100`,
            [id]
          ),
        ])
      );
      if (!product.rows[0]) throw new HttpError(404, 'Product not found');
      res.json({ product: product.rows[0], reviews: reviews.rows });
    })
  );

  app.get(
    '/api/featured',
    wrap(async (_req, res) => {
      const [topRated, bestSellers, counts] = await withAnalytics(db, (a) =>
        Promise.all([
          db.query<ProductRow>(
            `${productSelect(a)} WHERE r.review_count >= 3 ORDER BY r.avg_rating DESC, r.review_count DESC LIMIT 4`
          ),
          db.query<ProductRow>(
            `${productSelect(a)}
             JOIN (SELECT product_id, SUM(quantity) AS units FROM ${S}.order_items GROUP BY product_id) s
               ON s.product_id = p.id
             ORDER BY s.units DESC LIMIT 4`
          ),
          db.query<{ products: number; categories: number }>(
            `SELECT count(*)::int AS products, count(DISTINCT category)::int AS categories FROM ${S}.products`
          ),
        ])
      );
      res.json({ top_rated: topRated.rows, best_sellers: bestSellers.rows, ...counts.rows[0] });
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
      // Check the stock and add to the cart in one statement: the INSERT only runs when the product is in stock.
      const stock = await db.query<{ stock: number }>(
        `WITH s AS (
           SELECT p.id, COALESCE(i.quantity, 0)::int AS stock FROM ${S}.products p
           LEFT JOIN ${S}.inventory i ON i.product_id = p.id WHERE p.id = $2
         ), ins AS (
           INSERT INTO ${S}.cart_items (customer_id, product_id, quantity)
           SELECT $1, id, $3 FROM s WHERE stock > 0
           ON CONFLICT (customer_id, product_id) DO UPDATE
             SET quantity = LEAST(${S}.cart_items.quantity + EXCLUDED.quantity, 99)
         )
         SELECT stock FROM s`,
        [me.id, product_id, Math.max(quantity, 1)]
      );
      if (!stock.rows[0]) throw new HttpError(404, 'Product not found');
      if (stock.rows[0].stock < 1) throw new HttpError(409, 'This product is sold out');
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
        // Each step handles every cart line at once (unnest turns the arrays into rows), so a checkout costs the
        // same number of round trips whether the cart holds one item or twenty.
        const ids = cart.items.map((i) => i.product_id);
        const qtys = cart.items.map((i) => i.quantity);
        const created = await tx.query<{ id: number }>(
          `WITH o AS (
             INSERT INTO ${S}.orders (customer_id, status, total) VALUES ($1, 'pending', $2) RETURNING id
           ), lines AS (
             INSERT INTO ${S}.order_items (order_id, product_id, quantity, unit_price, line_total)
             SELECT o.id, l.product_id, l.quantity, l.unit_price, l.line_total
             FROM o, unnest($3::int[], $4::int[], $5::numeric[], $6::numeric[])
               AS l(product_id, quantity, unit_price, line_total)
           )
           SELECT id FROM o`,
          [me.id, cart.subtotal, ids, qtys, cart.items.map((i) => i.price), cart.items.map((i) => i.line_total)]
        );
        const orderId = created.rows[0].id;
        const updated = await tx.query(
          `UPDATE ${S}.inventory inv SET quantity = inv.quantity - l.quantity, updated_at = NOW()
           FROM unnest($1::int[], $2::int[]) AS l(product_id, quantity)
           WHERE inv.product_id = l.product_id AND inv.quantity >= l.quantity`,
          [ids, qtys]
        );
        if (updated.rowCount !== cart.items.length) throw new HttpError(409, 'Not enough stock for your cart');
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
      // Orders and their line items in one query: Postgres nests the items as a JSON array per order.
      const orders = await db.query(
        `SELECT o.id, o.status, o.total::float8 AS total, o.currency, o.created_at,
                COALESCE((
                  SELECT json_agg(json_build_object('order_id', oi.order_id, 'name', p.name,
                           'quantity', oi.quantity, 'line_total', oi.line_total::float8) ORDER BY oi.id)
                  FROM ${S}.order_items oi JOIN ${S}.products p ON p.id = oi.product_id
                  WHERE oi.order_id = o.id
                ), '[]'::json) AS items
         FROM ${S}.orders o
         WHERE o.customer_id = $1 ORDER BY o.created_at DESC, o.id DESC LIMIT 50`,
        [me.id]
      );
      res.json({ orders: orders.rows });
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
