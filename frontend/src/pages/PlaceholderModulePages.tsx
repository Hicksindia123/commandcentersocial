import { Activity, Bot } from "lucide-react";
import { EmptyState } from "@/components/ui/KpiCard";

export function AutomationCentrePlaceholder() {
  return (
    <EmptyState
      title="Automation Centre — Scheduled for Phase 8"
      description="Backend scheduled sync runners, Render Cron triggers, retry controls, and job history will be wired here in Phase 8."
      icon={<Activity className="h-6 w-6" />}
    />
  );
}

export function IntelligencePlaceholder() {
  return (
    <EmptyState
      title="AI Business Intelligence & Daily Briefing — Scheduled for Phase 9"
      description="Read-only backend-grounded AI assistant and Daily Management Briefing PDF/Excel exports will be wired here in Phase 9."
      icon={<Bot className="h-6 w-6" />}
    />
  );
}
