import { Button, Skeleton } from '@databricks/appkit-ui/react';
import { Link } from 'react-router';
import { ProductGrid } from '@/components/product';
import type { Product } from '@/lib/api';
import { useFetch } from '@/lib/useFetch';

interface Featured {
  top_rated: Product[];
  best_sellers: Product[];
  products: number;
  categories: number;
}

export function HomePage() {
  const { data, error } = useFetch<Featured>('/api/featured');
  return (
    <div className="space-y-10">
      <section className="rounded-2xl bg-gradient-to-br from-teal-600 via-teal-700 to-teal-900 px-8 py-12 text-white">
        <h2 className="text-3xl md:text-4xl font-bold">Everything you need, delivered.</h2>
        <p className="mt-2 text-teal-50/90 text-lg">
          {data ? `Browse ${data.products} products across ${data.categories} categories.` : 'Loading the catalogue…'}
        </p>
        <Button asChild size="lg" variant="secondary" className="mt-6">
          <Link to="/shop">Shop now</Link>
        </Button>
      </section>
      {error && <p className="text-destructive">Could not load the storefront: {error}</p>}
      <Section title="Best sellers" products={data?.best_sellers} />
      <Section title="Top rated" products={data?.top_rated} />
    </div>
  );
}

function Section({ title, products }: { title: string; products?: Product[] }) {
  return (
    <section className="space-y-4">
      <h3 className="text-xl font-semibold">{title}</h3>
      {products ? (
        <ProductGrid products={products} />
      ) : (
        <div className="grid gap-4 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-72" />
          ))}
        </div>
      )}
    </section>
  );
}
