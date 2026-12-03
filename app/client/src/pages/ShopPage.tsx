import { Button, Input, Skeleton } from '@databricks/appkit-ui/react';
import { Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ProductGrid } from '@/components/product';
import type { Product } from '@/lib/api';
import { useFetch } from '@/lib/useFetch';

export function ShopPage() {
  const [category, setCategory] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');

  useEffect(() => {
    const t = setTimeout(() => setSearch(searchInput), 250);
    return () => clearTimeout(t);
  }, [searchInput]);

  const qs = new URLSearchParams({ category, search }).toString();
  const { data, error, loading } = useFetch<{ products: Product[]; categories: string[] }>(`/api/products?${qs}`);

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row gap-4 md:items-center md:justify-between">
        <h2 className="text-2xl font-bold">Shop</h2>
        <div className="relative md:w-80">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            className="pl-9"
            placeholder="Search products"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        {['', ...(data?.categories ?? [])].map((c) => (
          <Button
            key={c || 'all'}
            size="sm"
            variant={category === c ? 'default' : 'outline'}
            onClick={() => setCategory(c)}
          >
            {c || 'All'}
          </Button>
        ))}
      </div>
      {error && <p className="text-destructive">Could not load products: {error}</p>}
      {loading && !data ? (
        <div className="grid gap-4 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
            <Skeleton key={i} className="h-72" />
          ))}
        </div>
      ) : data && data.products.length === 0 ? (
        <p className="text-muted-foreground">No products match your search.</p>
      ) : (
        data && <ProductGrid products={data.products} />
      )}
    </div>
  );
}
