import { Badge, Button, Card, CardContent } from '@databricks/appkit-ui/react';
import {
  Dumbbell,
  Home as HomeIcon,
  Laptop,
  Mountain,
  PenLine,
  Shirt,
  ShoppingCart,
  Star,
  Tag,
  TrendingUp,
} from 'lucide-react';
import { useEffect, useRef } from 'react';
import { Link } from 'react-router';
import { money, type Product, type Sentiment } from '@/lib/api';
import { useApp } from '@/lib/store';
import { TONE } from '@/lib/tones';
import { prefetch } from '@/lib/useFetch';

const CATEGORY_STYLE: Record<string, { icon: typeof Tag; gradient: string }> = {
  Electronics: { icon: Laptop, gradient: 'from-sky-500 to-blue-700' },
  Clothing: { icon: Shirt, gradient: 'from-violet-500 to-purple-700' },
  Home: { icon: HomeIcon, gradient: 'from-emerald-500 to-green-700' },
  Sports: { icon: Dumbbell, gradient: 'from-rose-500 to-red-700' },
  Outdoors: { icon: Mountain, gradient: 'from-amber-500 to-orange-700' },
  Stationery: { icon: PenLine, gradient: 'from-teal-500 to-cyan-700' },
};

export function ProductArt({ category, className = '' }: { category: string; className?: string }) {
  const style = CATEGORY_STYLE[category] ?? { icon: Tag, gradient: 'from-slate-500 to-slate-700' };
  const Icon = style.icon;
  return (
    <div className={`bg-gradient-to-br ${style.gradient} flex items-center justify-center text-white/90 ${className}`}>
      <Icon className="h-1/3 w-1/3" strokeWidth={1.5} />
    </div>
  );
}

export function Stars({ rating, size = 'h-4 w-4' }: { rating: number; size?: string }) {
  return (
    <span className="inline-flex" aria-label={`${rating.toFixed(1)} out of 5 stars`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <Star
          key={i}
          className={`${size} ${i <= Math.round(rating) ? 'fill-amber-400 text-amber-400' : 'text-muted-foreground/40'}`}
        />
      ))}
    </span>
  );
}

export function StockBadge({ stock, reorderLevel }: { stock: number; reorderLevel: number }) {
  if (stock <= 0) return <Badge variant="destructive">Sold out</Badge>;
  if (stock <= reorderLevel) return <Badge className={TONE.warning}>Only {stock} left</Badge>;
  return <Badge className={TONE.success}>In stock</Badge>;
}

/** Only rendered when the synced product_insights table is available. */
export function BestSellerBadge({ rank }: { rank: number | null }) {
  if (!rank || rank > 5) return null;
  return (
    <Badge className="bg-primary text-primary-foreground gap-1">
      <TrendingUp className="h-3 w-3" /> #{rank} best seller
    </Badge>
  );
}

const SENTIMENT_STYLE: Record<Sentiment, string> = {
  positive: TONE.success,
  negative: TONE.danger,
  mixed: TONE.warning,
  neutral: TONE.neutral,
};

export function SentimentBadge({ sentiment }: { sentiment: Sentiment | null }) {
  if (!sentiment) return <Badge variant="outline">Not analyzed yet</Badge>;
  return <Badge className={`${SENTIMENT_STYLE[sentiment]} capitalize hover:opacity-90`}>{sentiment}</Badge>;
}

/**
 * Link handlers that load a product's details before the click. Hover waits 120 ms, so sweeping the pointer across
 * the grid does not fire a request for every card it passes; keyboard focus prefetches at once.
 */
function usePrefetchProduct(id: number) {
  const timer = useRef<number | null>(null);
  const path = `/api/products/${id}`;
  const cancel = () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => cancel, []);
  return {
    onMouseEnter: () => {
      cancel();
      timer.current = window.setTimeout(() => prefetch(path), 120);
    },
    onMouseLeave: cancel,
    onFocus: () => prefetch(path),
  };
}

export function ProductCard({ product }: { product: Product }) {
  const { addToCart } = useApp();
  const warm = usePrefetchProduct(product.id);
  return (
    <Card className="overflow-hidden flex flex-col py-0 gap-0">
      <Link to={`/product/${product.id}`} className="relative block" {...warm}>
        <ProductArt category={product.category} className="h-36 w-full" />
        <div className="absolute top-2 left-2">
          <BestSellerBadge rank={product.sales_rank} />
        </div>
      </Link>
      <CardContent className="flex flex-col gap-2 p-4 flex-1">
        <div className="text-xs uppercase tracking-wide text-muted-foreground">{product.category}</div>
        <Link to={`/product/${product.id}`} className="font-semibold leading-tight hover:text-primary" {...warm}>
          {product.name}
        </Link>
        {product.review_count > 0 ? (
          <div className="flex items-center gap-1 text-xs text-muted-foreground">
            <Stars rating={product.avg_rating} size="h-3.5 w-3.5" /> ({product.review_count})
          </div>
        ) : (
          <div className="text-xs text-muted-foreground">No reviews yet</div>
        )}
        <div className="mt-auto flex items-center justify-between pt-2">
          <span className="text-lg font-bold">{money(product.price)}</span>
          <StockBadge stock={product.stock} reorderLevel={product.reorder_level} />
        </div>
        <Button size="sm" disabled={product.stock <= 0} onClick={() => void addToCart(product.id, product.name)}>
          <ShoppingCart className="h-4 w-4" /> Add to cart
        </Button>
      </CardContent>
    </Card>
  );
}

export function ProductGrid({ products }: { products: Product[] }) {
  return (
    <div className="grid gap-4 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
      {products.map((p) => (
        <ProductCard key={p.id} product={p} />
      ))}
    </div>
  );
}
