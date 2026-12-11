import { expect, test } from "@playwright/test";

test.describe("HICKS Amazon 360 Command Centre E2E", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/v1/**", async (route) => {
      const url = route.request().url();
      if (url.endsWith("/auth/login")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            access_token: "synthetic-e2e-jwt",
            token_type: "bearer",
            expires_in_minutes: 480,
            user: { email: "admin@hicksindia.local", role: "admin" },
          }),
        });
      }
      if (url.endsWith("/auth/me")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ email: "admin@hicksindia.local", role: "admin" }),
        });
      }
      if (url.includes("/analytics/alerts")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ count: 0, items: [] }),
        });
      }
      if (url.includes("/analytics/overview")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            window: {
              preset: "last_30_days",
              start_date: "2026-11-12",
              end_date: "2026-12-11",
              prev_start_date: "2026-10-13",
              prev_end_date: "2026-11-11",
            },
            kpis: {
              total_ordered_sales_inr: 125000,
              sales_growth_pct: 12.5,
              units_ordered: 410,
              units_growth_pct: 8.2,
              order_count: 350,
              aov_inr: 357.14,
              total_returns: 12,
              return_rate_pct: 2.93,
              net_settlement_inr: 98400,
              estimated_contribution_profit_inr: 31200,
              estimated_contribution_is_estimated: true,
              advertising_spend_inr: null,
              ads_connected: false,
            },
            trends: [
              { date_ist: "2026-12-10", ordered_sales_inr: 14000, units_ordered: 45, order_count: 38 },
              { date_ist: "2026-12-11", ordered_sales_inr: 16500, units_ordered: 52, order_count: 44 },
            ],
            best_performing_products: [],
            poor_performing_products: [],
            freshness: {
              last_successful_sync_utc: "2026-12-11T08:00:00Z",
              by_job: {},
              recent_failures_count: 0,
            },
          }),
        });
      }
      if (url.includes("/analytics/advertising")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            connected: false,
            status: { connected: false, reason: "Amazon Advertising API is not connected." },
            summary: null,
            campaigns: [],
          }),
        });
      }
      if (url.includes("/automation/status")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            generated_at_utc: "2026-12-11T08:00:00Z",
            ist_date: "2026-12-11",
            summary: {
              total_jobs: 8,
              fresh_jobs: 8,
              stale_or_unrun_jobs: 0,
              failed_runs_count: 0,
              pending_or_failed_reports: 0,
            },
            jobs: [],
            failed_jobs: [],
            recent_logs: [],
            report_jobs: [],
          }),
        });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], window: { start_date: "2026-11-12", end_date: "2026-12-11" } }),
      });
    });
  });

  test("login, overview KPIs, global date filter, and module navigation", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText("HICKS Amazon 360° Command Centre")).toBeVisible();

    await page.getByPlaceholder("admin@hicksindia.local").fill("admin@hicksindia.local");
    await page.locator('input[type="password"]').fill("AdminPass!123");
    await page.getByRole("button", { name: "Sign In" }).click();

    await expect(page.getByRole("heading", { name: "Executive Overview" })).toBeVisible();
    await expect(page.getByText("Total Ordered Sales")).toBeVisible();
    await expect(page.getByText("Not Connected")).toBeVisible();

    // Switch global date filter
    await page.getByLabel("Global Date Filter").selectOption("mtd");

    // Navigate to Advertising & verify disconnected message
    await page.getByRole("link", { name: "Advertising" }).click();
    await expect(page.getByText("Amazon Advertising API Not Connected")).toBeVisible();

    // Navigate to Automation Centre
    await page.getByRole("link", { name: "Automation Centre" }).click();
    await expect(page.getByRole("heading", { name: "Automation Centre" })).toBeVisible();
  });
});
