"""Phase 7 Frontend security hygiene & structural verification tests."""

from pathlib import Path
import json


FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"

FORBIDDEN_FRONTEND_PATTERNS = (
    "AMAZON_LWA_CLIENT_ID",
    "AMAZON_LWA_CLIENT_SECRET",
    "AMAZON_LWA_REFRESH_TOKEN",
    "GOOGLE_SERVICE_ACCOUNT_JSON",
    "APP_SECRET_KEY",
    "VITE_AMAZON_",
    "VITE_GOOGLE_SERVICE_ACCOUNT",
    "VITE_APP_SECRET",
    "Atzr|",
    "BEGIN PRIVATE KEY",
)


def test_frontend_contains_zero_secrets_or_forbidden_vite_vars():
    assert FRONTEND_DIR.exists()
    files = [
        p
        for p in FRONTEND_DIR.rglob("*")
        if p.is_file() and "node_modules" not in p.parts and "dist" not in p.parts
    ]
    assert len(files) >= 15

    for file_path in files:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        for forbidden in FORBIDDEN_FRONTEND_PATTERNS:
            assert forbidden not in content, f"Forbidden secret pattern '{forbidden}' found in {file_path}"


def test_frontend_package_json_and_required_modules_present():
    pkg = json.loads((FRONTEND_DIR / "package.json").read_text(encoding="utf-8"))
    deps = set(pkg.get("dependencies", {}).keys()) | set(pkg.get("devDependencies", {}).keys())
    for required in (
        "react",
        "typescript",
        "vite",
        "tailwindcss",
        "echarts",
        "recharts",
        "@tanstack/react-table",
        "@tanstack/react-query",
        "react-router-dom",
        "react-hook-form",
        "zod",
        "idb",
        "date-fns",
        "lucide-react",
    ):
        assert required in deps

    required_pages = [
        "src/services/indexedDbCache.ts",
        "src/services/apiClient.ts",
        "src/layouts/AppShell.tsx",
        "src/features/dashboard/ExecutiveOverviewPage.tsx",
        "src/features/sales/SalesIntelligencePage.tsx",
        "src/features/products/ProductsIntelligencePage.tsx",
        "src/features/profitability/ProfitabilityPage.tsx",
        "src/features/inventory/InventoryIntelligencePage.tsx",
        "src/features/returns/ReturnsIntelligencePage.tsx",
        "src/features/settlements/SettlementsPage.tsx",
        "src/features/advertising/AdvertisingPage.tsx",
        "src/features/products/SkuMasterPage.tsx",
    ]
    for rel in required_pages:
        assert (FRONTEND_DIR / rel).exists(), f"Missing frontend module: {rel}"
