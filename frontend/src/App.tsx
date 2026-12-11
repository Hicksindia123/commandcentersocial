import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AdvertisingPage } from "@/features/advertising/AdvertisingPage";
import { AutomationCentrePage } from "@/features/automation/AutomationCentrePage";
import { ExecutiveOverviewPage } from "@/features/dashboard/ExecutiveOverviewPage";
import { IntelligenceBriefingPage } from "@/features/intelligence/IntelligenceBriefingPage";
import { InventoryIntelligencePage } from "@/features/inventory/InventoryIntelligencePage";
import { ProductsIntelligencePage } from "@/features/products/ProductsIntelligencePage";
import { SkuMasterPage } from "@/features/products/SkuMasterPage";
import { ProfitabilityPage } from "@/features/profitability/ProfitabilityPage";
import { ReturnsIntelligencePage } from "@/features/returns/ReturnsIntelligencePage";
import { SalesIntelligencePage } from "@/features/sales/SalesIntelligencePage";
import { SettlementsPage } from "@/features/settlements/SettlementsPage";
import { AuthProvider, useAuth } from "@/hooks/useAuth";
import { DateFilterProvider } from "@/hooks/useDateFilter";
import { AppShell } from "@/layouts/AppShell";
import { LoginPage } from "@/pages/LoginPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function ProtectedRoutes() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        Verifying session...
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  return (
    <DateFilterProvider>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<ExecutiveOverviewPage />} />
          <Route path="/sales" element={<SalesIntelligencePage />} />
          <Route path="/products" element={<ProductsIntelligencePage />} />
          <Route path="/profitability" element={<ProfitabilityPage />} />
          <Route path="/inventory" element={<InventoryIntelligencePage />} />
          <Route path="/returns" element={<ReturnsIntelligencePage />} />
          <Route path="/settlements" element={<SettlementsPage />} />
          <Route path="/advertising" element={<AdvertisingPage />} />
          <Route
            path="/sku-master"
            element={user.role === "admin" ? <SkuMasterPage /> : <Navigate to="/" replace />}
          />
          <Route path="/automation" element={<AutomationCentrePage />} />
          <Route path="/intelligence" element={<IntelligenceBriefingPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </DateFilterProvider>
  );
}

export function App() {
  const basename = import.meta.env.BASE_URL || "/";
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter basename={basename}>
          <ProtectedRoutes />
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}

export default App;
