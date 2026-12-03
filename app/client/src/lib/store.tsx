import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { toast } from 'sonner';
import { api, type Cart, type Features, type Runtime } from './api';

interface AppState {
  runtime: Runtime | null;
  features: Features;
  cart: Cart;
  setCart: (cart: Cart) => void;
  addToCart: (productId: number, name: string) => Promise<void>;
}

const EMPTY_CART: Cart = { items: [], subtotal: 0, item_count: 0 };
const AppContext = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [runtime, setRuntime] = useState<Runtime | null>(null);
  const [features, setFeatures] = useState<Features>({ insights: false, sentiment: false });
  const [cart, setCart] = useState<Cart>(EMPTY_CART);

  useEffect(() => {
    api<Runtime>('/api/runtime').then(setRuntime, () => undefined);
    api<Cart>('/api/cart').then(setCart, () => undefined);
    // The synced tables can appear while the app is open (notebook 04), so keep checking.
    const load = () => api<Features>('/api/features').then(setFeatures, () => undefined);
    void load();
    const t = setInterval(() => void load(), 30_000);
    return () => clearInterval(t);
  }, []);

  const addToCart = useCallback(async (productId: number, name: string) => {
    try {
      setCart(await api<Cart>('/api/cart/items', { method: 'POST', body: { product_id: productId, quantity: 1 } }));
      toast.success(`Added ${name} to your cart`);
    } catch (e) {
      toast.error((e as Error).message);
    }
  }, []);

  return <AppContext.Provider value={{ runtime, features, cart, setCart, addToCart }}>{children}</AppContext.Provider>;
}

export function useApp(): AppState {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside <AppProvider>');
  return ctx;
}
