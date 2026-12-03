import { Badge, Button, Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@databricks/appkit-ui/react';
import { Database, ShoppingCart, Store } from 'lucide-react';
import { Link, NavLink, Outlet, RouterProvider, createBrowserRouter } from 'react-router';
import { useTheme } from 'next-themes';
import { Toaster } from 'sonner';
import { ThemeProvider, ThemeToggle } from '@/components/theme';
import { AppProvider, useApp } from '@/lib/store';
import { CartPage } from '@/pages/CartPage';
import { HomePage } from '@/pages/HomePage';
import { InsightsPage } from '@/pages/InsightsPage';
import { OrdersPage } from '@/pages/OrdersPage';
import { ProductPage } from '@/pages/ProductPage';
import { ShopPage } from '@/pages/ShopPage';

const navClass = ({ isActive }: { isActive: boolean }) =>
  `px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
    isActive ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground'
  }`;

function StorageIndicator() {
  const { runtime } = useApp();
  if (!runtime) return null;
  const lakebase = runtime.storage === 'lakebase';
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge
            variant="outline"
            className={`gap-1 ${lakebase ? 'border-primary text-primary' : 'border-amber-500 text-amber-700 dark:text-amber-300'}`}
          >
            <Database className="h-3 w-3" />
            {lakebase ? `Lakebase · ${runtime.project}/${runtime.branch}` : 'PGlite · in memory'}
          </Badge>
        </TooltipTrigger>
        <TooltipContent>
          {lakebase
            ? 'Data is stored in your Lakebase project and survives restarts.'
            : 'Data lives in the app process and is lost when the app restarts.'}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

function Layout() {
  const { cart, features, runtime } = useApp();
  const { resolvedTheme } = useTheme();
  return (
    <div className="min-h-screen bg-background flex flex-col">
      <header className="sticky top-0 z-10 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto max-w-6xl px-4 py-3 flex flex-wrap items-center gap-4">
          <Link to="/" className="flex items-center gap-2 text-lg font-bold text-primary">
            <Store className="h-5 w-5" /> DataCart
          </Link>
          <nav className="flex gap-1">
            <NavLink to="/" end className={navClass}>
              Home
            </NavLink>
            <NavLink to="/shop" className={navClass}>
              Shop
            </NavLink>
            <NavLink to="/orders" className={navClass}>
              Orders
            </NavLink>
            {features.insights && (
              <NavLink to="/insights" className={navClass}>
                Insights
              </NavLink>
            )}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            <StorageIndicator />
            <ThemeToggle />
            {runtime && <span className="hidden md:inline text-sm text-muted-foreground">{runtime.shopper.name}</span>}
            <Button asChild variant="outline" size="sm" className="relative">
              <Link to="/cart" aria-label="Cart">
                <ShoppingCart className="h-4 w-4" />
                Cart
                {cart.item_count > 0 && (
                  <span className="ml-1 rounded-full bg-primary px-1.5 text-xs text-primary-foreground">
                    {cart.item_count}
                  </span>
                )}
              </Link>
            </Button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">
        <Outlet />
      </main>
      <footer className="border-t py-4 text-center text-xs text-muted-foreground">
        DataCart · built with Databricks AppKit and Lakebase
      </footer>
      <Toaster position="bottom-right" richColors theme={resolvedTheme === 'dark' ? 'dark' : 'light'} />
    </div>
  );
}

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <HomePage /> },
      { path: '/shop', element: <ShopPage /> },
      { path: '/product/:id', element: <ProductPage /> },
      { path: '/cart', element: <CartPage /> },
      { path: '/orders', element: <OrdersPage /> },
      { path: '/insights', element: <InsightsPage /> },
    ],
  },
]);

export default function App() {
  return (
    <ThemeProvider>
      <AppProvider>
        <RouterProvider router={router} />
      </AppProvider>
    </ThemeProvider>
  );
}
