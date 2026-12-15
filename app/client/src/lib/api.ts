export interface Product {
  id: number;
  name: string;
  description: string;
  category: string;
  price: number;
  stock: number;
  reorder_level: number;
  avg_rating: number;
  review_count: number;
  /** From the synced product_insights table; null until notebook 04 syncs it. */
  sales_rank: number | null;
  units_sold_30d: number | null;
}

export type Sentiment = 'positive' | 'negative' | 'neutral' | 'mixed';

export interface Review {
  id: number;
  rating: number;
  title: string;
  body: string;
  created_at: string;
  reviewer: string;
  /** From the synced review_sentiment table (ai_analyze_sentiment); null until analyzed. */
  sentiment: Sentiment | null;
}

export interface CartItem {
  product_id: number;
  name: string;
  category: string;
  price: number;
  quantity: number;
  stock: number;
  line_total: number;
  in_stock: boolean;
}

export interface Cart {
  items: CartItem[];
  subtotal: number;
  item_count: number;
}

export interface Order {
  id: number;
  status: string;
  total: number;
  currency: string;
  created_at: string;
  items: { order_id: number; name: string; quantity: number; line_total: number }[];
}

export interface Runtime {
  storage: 'pglite' | 'lakebase';
  project: string | null;
  branch: string | null;
  analytics_schema: string | null;
  shopper: { id: number; email: string; name: string };
}

export interface Features {
  insights: boolean;
  sentiment: boolean;
}

export interface ProductInsight {
  product_id: number;
  name: string;
  category: string;
  price: number;
  units_sold: number;
  revenue: number;
  order_count: number;
  units_sold_30d: number;
  revenue_30d: number;
  sales_rank: number;
  stock_on_hand: number;
  reorder_level: number;
  stock_status: 'in_stock' | 'low_stock' | 'out_of_stock';
  avg_rating: number;
  review_count: number;
  refreshed_at: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const res = await fetch(path, {
    method: init?.method ?? 'GET',
    headers: init?.body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  const text = await res.text();
  const data: unknown = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const message =
      data && typeof data === 'object' && 'error' in data && typeof data.error === 'string'
        ? data.error
        : `Request failed (${res.status})`;
    throw new ApiError(res.status, message);
  }
  return data as T;
}

/** The Shop page's request. One function, so the nav link prefetches exactly the URL the page asks for. */
export const productsPath = (category = '', search = '') =>
  `/api/products?${new URLSearchParams({ category, search }).toString()}`;

export const money = (n: number) =>
  n.toLocaleString('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2 });
