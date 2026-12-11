import React, { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  Boxes,
  ChevronLeft,
  ChevronRight,
  Coins,
  Database,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Moon,
  Package,
  RefreshCw,
  RotateCcw,
  Scale,
  Search,
  Sun,
} from "lucide-react";
import { Badge, Button } from "@/components/ui/primitives";
import { useAuth } from "@/hooks/useAuth";
import { useDateFilter } from "@/hooks/useDateFilter";
import { apiClient } from "@/services/apiClient";
import { invalidateCachePrefix } from "@/services/indexedDbCache";
import type { AlertItem, DatePreset } from "@/types/api";
import { cn } from "@/utils/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  adminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Executive Overview", icon: LayoutDashboard },
  { to: "/sales", label: "Sales Intelligence", icon: BarChart3 },
  { to: "/products", label: "Product / SKU", icon: Package },
  { to: "/profitability", label: "Profitability", icon: Coins },
  { to: "/inventory", label: "Inventory", icon: Boxes },
  { to: "/returns", label: "Returns", icon: RotateCcw },
  { to: "/settlements", label: "Settlements", icon: Scale },
  { to: "/advertising", label: "Advertising", icon: Megaphone },
  { to: "/sku-master", label: "SKU Master", icon: Database, adminOnly: true },
  { to: "/automation", label: "Automation Centre", icon: Activity },
  { to: "/intelligence", label: "AI BI & Briefing", icon: Bot },
];

const DATE_PRESETS: Array<{ value: DatePreset; label: string }> = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "last_7_days", label: "Last 7 Days" },
  { value: "last_30_days", label: "Last 30 Days" },
  { value: "mtd", label: "Month to Date" },
  { value: "previous_month", label: "Previous Month" },
  { value: "qtd", label: "Quarter to Date" },
  { value: "ytd", label: "Year to Date" },
  { value: "custom", label: "Custom Range" },
];

export function AppShell() {
  const { user, logout } = useAuth();
  const { filter, setFilter, globalSearch, setGlobalSearch } = useDateFilter();
  const location = useLocation();
  const queryClient = useQueryClient();

  const [collapsed, setCollapsed] = useState(false);
  const [dark, setDark] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);

  const alertsQuery = useQuery({
    queryKey: ["alerts_open"],
    queryFn: () => apiClient.getAlerts("OPEN"),
    refetchInterval: 60_000,
  });

  const currentNav = NAV_ITEMS.find((n) => n.to === location.pathname);

  const handleManualRefresh = async () => {
    await invalidateCachePrefix("");
    await queryClient.invalidateQueries();
  };

  const handleAckAlert = async (alert: AlertItem) => {
    await apiClient.updateAlertStatus(alert.alert_id, "ACKNOWLEDGED");
    await queryClient.invalidateQueries({ queryKey: ["alerts_open"] });
  };

  const visibleNav = NAV_ITEMS.filter(
    (item) => !item.adminOnly || user?.role === "admin"
  );

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      {/* Collapsible Sidebar */}
      <aside
        className={cn(
          "sticky top-0 flex h-screen flex-col border-r border-border bg-card transition-all duration-200",
          collapsed ? "w-16" : "w-64"
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-border px-3">
          {!collapsed && (
            <div className="flex flex-col">
              <span className="text-xs font-bold tracking-wider text-primary">HICKS INDIA</span>
              <span className="text-[11px] text-muted-foreground">Amazon 360° Command</span>
            </div>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setCollapsed((c) => !c)}
            aria-label="Toggle sidebar"
            className="px-2"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </Button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-2">
          {visibleNav.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-md px-3 py-2 text-xs font-medium transition-colors",
                    isActive
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground hover:bg-accent hover:text-foreground"
                  )
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-border p-3 text-[11px] text-muted-foreground">
          {!collapsed && (
            <div className="flex items-center justify-between">
              <span>Store: Google Sheets</span>
              <Badge variant="outline">IN</Badge>
            </div>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-border bg-card/95 px-5 py-2.5 backdrop-blur">
          <div className="flex items-center gap-2 text-xs">
            <span className="text-muted-foreground">HICKS Portal</span>
            <span className="text-muted-foreground">/</span>
            <span className="font-semibold">{currentNav?.label ?? "Dashboard"}</span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Global Search */}
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
              <input
                type="text"
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="Search SKU, ASIN, ID..."
                className="h-8 w-44 rounded-md border border-input bg-background pl-8 pr-2 text-xs focus:outline-none focus:ring-1 focus:ring-ring"
              />
            </div>

            {/* Global Date Filter */}
            <select
              aria-label="Global Date Filter"
              value={filter.preset}
              onChange={(e) =>
                setFilter((prev) => ({ ...prev, preset: e.target.value as DatePreset }))
              }
              className="h-8 rounded-md border border-input bg-background px-2 text-xs focus:outline-none focus:ring-1 focus:ring-ring"
            >
              {DATE_PRESETS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>

            {filter.preset === "custom" && (
              <div className="flex items-center gap-1">
                <input
                  type="date"
                  value={filter.startDate ?? ""}
                  onChange={(e) => setFilter((p) => ({ ...p, startDate: e.target.value }))}
                  className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                />
                <input
                  type="date"
                  value={filter.endDate ?? ""}
                  onChange={(e) => setFilter((p) => ({ ...p, endDate: e.target.value }))}
                  className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
            )}

            <Button variant="outline" size="sm" onClick={handleManualRefresh} title="Refresh cache">
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>

            {/* Notification Centre */}
            <div className="relative">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setAlertsOpen((o) => !o)}
                aria-label="Notifications"
              >
                <Bell className="h-3.5 w-3.5" />
                {(alertsQuery.data?.count ?? 0) > 0 && (
                  <Badge variant="danger" className="px-1.5 py-0 text-[10px]">
                    {alertsQuery.data?.count}
                  </Badge>
                )}
              </Button>
              {alertsOpen && (
                <div className="absolute right-0 mt-2 w-80 rounded-lg border border-border bg-card p-3 shadow-lg">
                  <div className="mb-2 flex items-center justify-between text-xs font-semibold">
                    <span>Active Management Alerts</span>
                    <span className="text-muted-foreground">{alertsQuery.data?.count ?? 0} open</span>
                  </div>
                  <div className="max-h-64 space-y-2 overflow-y-auto">
                    {(alertsQuery.data?.items ?? []).length === 0 ? (
                      <p className="py-4 text-center text-xs text-muted-foreground">
                        No open alerts.
                      </p>
                    ) : (
                      alertsQuery.data?.items.map((al) => (
                        <div key={al.alert_id} className="rounded-md border border-border p-2 text-xs">
                          <div className="flex items-center justify-between gap-1">
                            <span className="font-medium">{al.title}</span>
                            <Badge variant={al.severity === "CRITICAL" ? "danger" : "warning"}>
                              {al.severity}
                            </Badge>
                          </div>
                          <p className="mt-1 text-[11px] text-muted-foreground">{al.description}</p>
                          <button
                            type="button"
                            onClick={() => handleAckAlert(al)}
                            className="mt-1.5 text-[11px] font-medium text-primary hover:underline"
                          >
                            Acknowledge
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            <Button
              variant="outline"
              size="sm"
              onClick={() => setDark((d) => !d)}
              aria-label="Toggle theme"
            >
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </Button>

            {/* Profile & Role */}
            <div className="flex items-center gap-2 border-l border-border pl-2 text-xs">
              <span className="hidden font-medium sm:inline">{user?.email}</span>
              <Badge variant={user?.role === "admin" ? "success" : "outline"}>
                {user?.role}
              </Badge>
              <Button variant="ghost" size="sm" onClick={() => void logout()} title="Sign out">
                <LogOut className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </header>

        <main className="flex-1 p-5">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
