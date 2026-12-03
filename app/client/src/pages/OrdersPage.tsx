import { Badge, Button, Card, CardContent, Skeleton } from '@databricks/appkit-ui/react';
import { Package } from 'lucide-react';
import { Link } from 'react-router';
import { money, type Order } from '@/lib/api';
import { TONE } from '@/lib/tones';
import { useFetch } from '@/lib/useFetch';

const STATUS_STYLE: Record<string, string> = {
  pending: TONE.warning,
  confirmed: TONE.info,
  shipped: TONE.accent,
  delivered: TONE.success,
  cancelled: TONE.danger,
};

export function OrdersPage() {
  const { data, error } = useFetch<{ orders: Order[] }>('/api/orders');
  if (error) return <p className="text-destructive">Could not load your orders: {error}</p>;
  if (!data) return <Skeleton className="h-64" />;

  if (data.orders.length === 0) {
    return (
      <div className="flex flex-col items-center gap-4 py-20 text-center">
        <Package className="h-12 w-12 text-muted-foreground" />
        <h2 className="text-2xl font-bold">No orders yet</h2>
        <Button asChild>
          <Link to="/shop">Start shopping</Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <h2 className="text-2xl font-bold">Your orders</h2>
      {data.orders.map((o) => (
        <Card key={o.id} className="py-4">
          <CardContent className="space-y-2 px-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-semibold">Order #{o.id}</div>
              <Badge className={`${STATUS_STYLE[o.status] ?? ''} capitalize`}>{o.status}</Badge>
            </div>
            <ul className="text-sm text-muted-foreground">
              {o.items.map((i) => (
                <li key={i.name}>
                  {i.quantity} × {i.name} — {money(i.line_total)}
                </li>
              ))}
            </ul>
            <div className="flex justify-between text-sm">
              <span className="text-muted-foreground">{new Date(o.created_at).toLocaleString()}</span>
              <span className="font-semibold">{money(o.total)}</span>
            </div>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
