import type {
  AdvertisingResponse,
  AiBiResponse,
  AlertItem,
  AuthUser,
  AutomationStatusResponse,
  DailyBriefingResponse,
  DateFilterState,
  InventoryResponse,
  LoginResponse,
  OverviewResponse,
  ProductsResponse,
  ProfitabilityResponse,
  ReturnsResponse,
  SalesIntelligenceResponse,
  SettlementsResponse,
  SkuMasterItem,
} from "@/types/api";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(
  /\/$/,
  ""
);

const TOKEN_STORAGE_KEY = "hicks_cc_auth_token";

export function getStoredToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage restriction
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  onUnauthorized?: () => void
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401) {
    onUnauthorized?.();
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // ignore non-json error
    }
    throw new ApiError(res.status, detail);
  }

  return (await res.json()) as T;
}

function buildDateParams(filter: DateFilterState): string {
  const params = new URLSearchParams({ preset: filter.preset });
  if (filter.preset === "custom" && filter.startDate && filter.endDate) {
    params.set("start_date", filter.startDate);
    params.set("end_date", filter.endDate);
  }
  return params.toString();
}

export const apiClient = {
  login: (email: string, password: string) =>
    requestJson<LoginResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  me: () => requestJson<AuthUser>("/api/v1/auth/me"),

  getOverview: (filter: DateFilterState) =>
    requestJson<OverviewResponse>(`/api/v1/analytics/overview?${buildDateParams(filter)}`),

  getSales: (filter: DateFilterState, granularity: string) =>
    requestJson<SalesIntelligenceResponse>(
      `/api/v1/analytics/sales?${buildDateParams(filter)}&granularity=${encodeURIComponent(
        granularity
      )}`
    ),

  getProducts: (filter: DateFilterState) =>
    requestJson<ProductsResponse>(`/api/v1/analytics/products?${buildDateParams(filter)}`),

  getProfitability: (filter: DateFilterState) =>
    requestJson<ProfitabilityResponse>(
      `/api/v1/analytics/profitability?${buildDateParams(filter)}`
    ),

  getInventory: () => requestJson<InventoryResponse>("/api/v1/analytics/inventory"),

  getReturns: (filter: DateFilterState) =>
    requestJson<ReturnsResponse>(`/api/v1/analytics/returns?${buildDateParams(filter)}`),

  getSettlements: (filter: DateFilterState, settlementId?: string) => {
    const q = buildDateParams(filter);
    const sid = settlementId ? `&settlement_id=${encodeURIComponent(settlementId)}` : "";
    return requestJson<SettlementsResponse>(`/api/v1/analytics/settlements?${q}${sid}`);
  },

  getAdvertising: (filter: DateFilterState) =>
    requestJson<AdvertisingResponse>(
      `/api/v1/analytics/advertising?${buildDateParams(filter)}`
    ),

  getAlerts: (statusFilter?: string) =>
    requestJson<{ count: number; items: AlertItem[] }>(
      `/api/v1/analytics/alerts${
        statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : ""
      }`
    ),

  updateAlertStatus: (alertId: string, status: AlertItem["status"]) =>
    requestJson<AlertItem>(`/api/v1/analytics/alerts/${encodeURIComponent(alertId)}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),

  getSkuMaster: (mappingStatus?: string) =>
    requestJson<{ count: number; unmapped_count: number; items: SkuMasterItem[] }>(
      `/api/v1/admin/sku-master${
        mappingStatus ? `?mapping_status=${encodeURIComponent(mappingStatus)}` : ""
      }`
    ),

  updateSkuMaster: (
    masterRecordId: string,
    payload: {
      internal_hicks_sku?: string;
      landed_cost_inr?: number;
      packaging_cost_inr?: number;
      other_unit_cost_inr?: number;
      category?: string;
      product_status?: "ACTIVE" | "INACTIVE" | "DISCONTINUED";
      channel_mappings?: Record<string, unknown>;
    }
  ) =>
    requestJson<SkuMasterItem>(
      `/api/v1/admin/sku-master/${encodeURIComponent(masterRecordId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),

  getAutomationStatus: () =>
    requestJson<AutomationStatusResponse>("/api/v1/automation/status"),

  runAutomationJob: (jobName: string) =>
    requestJson<{ job_name: string; status: string; details: unknown }>(
      `/api/v1/automation/jobs/${encodeURIComponent(jobName)}/run`,
      { method: "POST" }
    ),

  retryReportJob: (reportJobUid: string) =>
    requestJson<{ report_job_uid: string; status: string; rows_parsed: number }>(
      `/api/v1/automation/reports/${encodeURIComponent(reportJobUid)}/retry`,
      { method: "POST" }
    ),

  askAiBi: (question: string, filter: DateFilterState) =>
    requestJson<AiBiResponse>("/api/v1/intelligence/ask", {
      method: "POST",
      body: JSON.stringify({
        question,
        preset: filter.preset,
        start_date: filter.startDate,
        end_date: filter.endDate,
      }),
    }),

  getDailyBriefing: () =>
    requestJson<DailyBriefingResponse>("/api/v1/intelligence/briefing"),

  downloadBriefingExport: async (format: "pdf" | "xlsx"): Promise<void> => {
    const token = getStoredToken();
    const res = await fetch(
      `${API_BASE_URL}/api/v1/intelligence/briefing/export?format=${format}`,
      {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      }
    );
    if (!res.ok) {
      throw new ApiError(res.status, `Export failed with HTTP ${res.status}`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `hicks-daily-briefing.${format}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },
};
