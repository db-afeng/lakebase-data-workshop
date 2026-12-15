import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
  Textarea,
  ToggleGroup,
  ToggleGroupItem,
} from '@databricks/appkit-ui/react';
import { ArrowLeft, ShoppingCart, Sparkles, Star } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { toast } from 'sonner';
import { BestSellerBadge, ProductArt, SentimentBadge, Stars, StockBadge } from '@/components/product';
import { api, money, type Product, type Review, type Sentiment } from '@/lib/api';
import { useApp } from '@/lib/store';
import { invalidateFetchCache, useFetch } from '@/lib/useFetch';

const SENTIMENTS: Sentiment[] = ['positive', 'negative', 'mixed', 'neutral'];

export function ProductPage() {
  const { id } = useParams();
  const { addToCart, features } = useApp();
  const { data, error, reload } = useFetch<{ product: Product; reviews: Review[] }>(`/api/products/${id}`);

  if (error) return <p className="text-destructive">{error}</p>;
  if (!data) return <Skeleton className="h-96" />;
  const { product, reviews } = data;

  return (
    <div className="space-y-8">
      <Link to="/shop" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> Back to shop
      </Link>
      <div className="grid gap-8 md:grid-cols-2">
        <ProductArt category={product.category} className="aspect-square w-full rounded-2xl" />
        <div className="space-y-4">
          <div className="text-sm uppercase tracking-wide text-muted-foreground">{product.category}</div>
          <h2 className="text-3xl font-bold">{product.name}</h2>
          <div className="flex flex-wrap items-center gap-2">
            {product.review_count > 0 && (
              <span className="flex items-center gap-1 text-sm text-muted-foreground">
                <Stars rating={product.avg_rating} /> {product.avg_rating.toFixed(1)} ({product.review_count} reviews)
              </span>
            )}
            <BestSellerBadge rank={product.sales_rank} />
          </div>
          <p className="text-muted-foreground">{product.description}</p>
          <div className="text-3xl font-bold">{money(product.price)}</div>
          <div>
            <StockBadge stock={product.stock} reorderLevel={product.reorder_level} />
          </div>
          {product.units_sold_30d !== null && (
            <p className="text-sm text-muted-foreground">{product.units_sold_30d} sold in the last 30 days</p>
          )}
          <Button size="lg" disabled={product.stock <= 0} onClick={() => void addToCart(product.id, product.name)}>
            <ShoppingCart className="h-4 w-4" /> Add to cart
          </Button>
        </div>
      </div>
      <div className="grid gap-8 lg:grid-cols-[2fr_1fr]">
        <ReviewList reviews={reviews} sentimentAvailable={features.sentiment} />
        <ReviewForm productId={product.id} onPosted={reload} />
      </div>
    </div>
  );
}

function ReviewList({ reviews, sentimentAvailable }: { reviews: Review[]; sentimentAvailable: boolean }) {
  const [filter, setFilter] = useState<string>('');
  const shown = sentimentAvailable && filter ? reviews.filter((r) => r.sentiment === filter) : reviews;
  const count = (s: Sentiment) => reviews.filter((r) => r.sentiment === s).length;

  return (
    <section className="space-y-4">
      <h3 className="text-xl font-semibold">Customer reviews ({reviews.length})</h3>
      {sentimentAvailable && (
        <div className="space-y-2">
          <p className="flex items-center gap-1 text-sm text-muted-foreground">
            <Sparkles className="h-4 w-4 text-primary" /> Sentiment by <code>ai_analyze_sentiment</code>, synced from
            the lakehouse
          </p>
          <ToggleGroup
            type="single"
            variant="outline"
            value={filter}
            onValueChange={setFilter}
            aria-label="Filter by sentiment"
          >
            <ToggleGroupItem value="" className="px-3">
              All
            </ToggleGroupItem>
            {SENTIMENTS.map((s) => (
              <ToggleGroupItem key={s} value={s} className="px-3 capitalize">
                {s} ({count(s)})
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
      )}
      {shown.length === 0 && <p className="text-muted-foreground">No reviews here yet.</p>}
      <div className="space-y-3">
        {shown.map((r) => (
          <Card key={r.id} className="py-4 gap-2">
            <CardContent className="space-y-1 px-4">
              <div className="flex flex-wrap items-center gap-2">
                <Stars rating={r.rating} size="h-3.5 w-3.5" />
                <span className="font-semibold">{r.title}</span>
                {sentimentAvailable && <SentimentBadge sentiment={r.sentiment} />}
              </div>
              <p className="text-sm">{r.body}</p>
              <p className="text-xs text-muted-foreground">
                {r.reviewer} · {new Date(r.created_at).toLocaleDateString()}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>
    </section>
  );
}

function ReviewForm({ productId, onPosted }: { productId: number; onPosted: () => void }) {
  const [rating, setRating] = useState(5);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    setSaving(true);
    try {
      await api(`/api/products/${productId}/reviews`, { method: 'POST', body: { rating, title, body } });
      toast.success('Thanks for your review!');
      invalidateFetchCache('/api/products', '/api/featured'); // ratings changed on every product list
      setTitle('');
      setBody('');
      onPosted();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="h-fit">
      <CardHeader>
        <CardTitle>Write a review</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1">
          <Label>Rating</Label>
          <div className="flex gap-1">
            {[1, 2, 3, 4, 5].map((i) => (
              <button key={i} type="button" onClick={() => setRating(i)} aria-label={`${i} stars`}>
                <Star
                  className={`h-6 w-6 ${i <= rating ? 'fill-amber-400 text-amber-400' : 'text-muted-foreground/40'}`}
                />
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-1">
          <Label htmlFor="review-title">Title</Label>
          <Input id="review-title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="review-body">Review</Label>
          <Textarea id="review-body" rows={4} value={body} onChange={(e) => setBody(e.target.value)} />
        </div>
        <Button className="w-full" disabled={saving || !title.trim() || !body.trim()} onClick={() => void submit()}>
          {saving ? 'Posting…' : 'Post review'}
        </Button>
      </CardContent>
    </Card>
  );
}
