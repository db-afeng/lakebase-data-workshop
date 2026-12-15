import { Button, Card, CardContent, CardHeader, CardTitle } from '@databricks/appkit-ui/react';
import { Minus, Plus, ShoppingBag, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { toast } from 'sonner';
import { ProductArt } from '@/components/product';
import { api, money, type Cart } from '@/lib/api';
import { useApp } from '@/lib/store';
import { invalidateFetchCache } from '@/lib/useFetch';

export function CartPage() {
  const { cart, setCart } = useApp();
  const [placing, setPlacing] = useState(false);
  const navigate = useNavigate();

  const update = async (productId: number, quantity: number) => {
    try {
      setCart(await api<Cart>('/api/cart/items', { method: 'PUT', body: { product_id: productId, quantity } }));
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const checkout = async () => {
    setPlacing(true);
    try {
      const order = await api<{ id: number; total: number }>('/api/checkout', { method: 'POST' });
      setCart({ items: [], subtotal: 0, item_count: 0 });
      invalidateFetchCache(); // stock, best sellers and orders all changed
      toast.success(`Order #${order.id} placed: ${money(order.total)}`);
      void navigate('/orders');
    } catch (e) {
      toast.error((e as Error).message);
      api<Cart>('/api/cart').then(setCart, () => undefined);
    } finally {
      setPlacing(false);
    }
  };

  if (cart.items.length === 0) {
    return (
      <div className="flex flex-col items-center gap-4 py-20 text-center">
        <ShoppingBag className="h-12 w-12 text-muted-foreground" />
        <h2 className="text-2xl font-bold">Your cart is empty</h2>
        <Button asChild>
          <Link to="/shop">Continue shopping</Link>
        </Button>
      </div>
    );
  }

  const blocked = cart.items.some((i) => !i.in_stock);
  return (
    <div className="grid gap-8 lg:grid-cols-[2fr_1fr]">
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-2xl font-bold">Your cart</h2>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void api<Cart>('/api/cart', { method: 'DELETE' }).then(setCart)}
          >
            Clear cart
          </Button>
        </div>
        {cart.items.map((item) => (
          <Card key={item.product_id} className="py-3">
            <CardContent className="flex items-center gap-4 px-4">
              <ProductArt category={item.category} className="h-16 w-16 rounded-lg shrink-0" />
              <div className="flex-1 min-w-0">
                <Link to={`/product/${item.product_id}`} className="font-semibold hover:text-primary">
                  {item.name}
                </Link>
                <div className="text-sm text-muted-foreground">{money(item.price)} each</div>
                {!item.in_stock && <div className="text-sm text-destructive">Only {item.stock} in stock</div>}
              </div>
              <div className="flex items-center gap-1">
                <Button variant="outline" size="icon" onClick={() => void update(item.product_id, item.quantity - 1)}>
                  <Minus className="h-4 w-4" />
                </Button>
                <span className="w-8 text-center">{item.quantity}</span>
                <Button variant="outline" size="icon" onClick={() => void update(item.product_id, item.quantity + 1)}>
                  <Plus className="h-4 w-4" />
                </Button>
              </div>
              <div className="w-24 text-right font-semibold">{money(item.line_total)}</div>
              <Button variant="ghost" size="icon" aria-label="Remove" onClick={() => void update(item.product_id, 0)}>
                <Trash2 className="h-4 w-4" />
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
      <Card className="h-fit">
        <CardHeader>
          <CardTitle>Order summary</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex justify-between">
            <span>Items</span>
            <span>{cart.item_count}</span>
          </div>
          <div className="flex justify-between text-lg font-bold">
            <span>Total</span>
            <span>{money(cart.subtotal)}</span>
          </div>
          <Button className="w-full" size="lg" disabled={placing || blocked} onClick={() => void checkout()}>
            {placing ? 'Placing order…' : 'Place order'}
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
