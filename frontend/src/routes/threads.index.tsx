import { useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Layers, MessagesSquare, Tag } from "lucide-react";
import { useTranslation } from "react-i18next";

import { api, type PriorityTier, type ThreadStatus } from "@/lib/api";
import { PRIORITY_KEYS, THREAD_STATUS_KEYS, topicKey } from "@/lib/enums";
import { formatNumber, relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { AppShell } from "@/components/AppShell";
import { PriorityBadge } from "@/components/PriorityBadge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";

export const Route = createFileRoute("/threads/")({
  head: () => ({ meta: [{ title: "Incident Threads — SentrioPulse" }] }),
  component: ThreadsPage,
});

type StatusFilter = "all" | ThreadStatus;
type TierFilter = "all" | PriorityTier;

const STATUS_OPTIONS = [
  { value: "all", labelKey: "app:threads.allStatuses" },
  { value: "open", labelKey: `common:${THREAD_STATUS_KEYS.open}` },
  { value: "investigating", labelKey: `common:${THREAD_STATUS_KEYS.investigating}` },
  { value: "resolved", labelKey: `common:${THREAD_STATUS_KEYS.resolved}` },
] as const satisfies ReadonlyArray<{ value: StatusFilter; labelKey: string }>;

const TIER_OPTIONS = [
  { value: "all", labelKey: "app:threads.allTiers" },
  { value: "Low", labelKey: `common:${PRIORITY_KEYS.Low}` },
  { value: "Medium", labelKey: `common:${PRIORITY_KEYS.Medium}` },
  { value: "High", labelKey: `common:${PRIORITY_KEYS.High}` },
  { value: "Critical", labelKey: `common:${PRIORITY_KEYS.Critical}` },
] as const satisfies ReadonlyArray<{ value: TierFilter; labelKey: string }>;

const STATUS_CLASSES: Record<ThreadStatus, string> = {
  open: "border-red-100 bg-red-50 text-red-600 dark:border-red-900/30 dark:bg-red-900/20 dark:text-red-400",
  investigating:
    "border-blue-100 bg-blue-50 text-blue-600 dark:border-blue-900/30 dark:bg-blue-900/20 dark:text-blue-400",
  resolved:
    "border-emerald-100 bg-emerald-50 text-emerald-600 dark:border-emerald-900/30 dark:bg-emerald-900/20 dark:text-emerald-400",
};

function StatusBadge({ status }: { status: ThreadStatus }) {
  const { t } = useTranslation("common");

  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider",
        STATUS_CLASSES[status],
      )}
    >
      {t(THREAD_STATUS_KEYS[status])}
    </span>
  );
}

function ThreadRowSkeleton() {
  return (
    <Card className="rounded-[2rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
      <CardContent className="flex items-center justify-between gap-4 p-5">
        <div className="w-full space-y-3">
          <Skeleton className="h-5 w-1/3 rounded-lg" />
          <Skeleton className="h-4 w-1/2 rounded-lg" />
        </div>
        <Skeleton className="h-7 w-24 rounded-full" />
      </CardContent>
    </Card>
  );
}

function ThreadsPage() {
  const { t } = useTranslation(["app", "common"]);
  const [status, setStatus] = useState<StatusFilter>("all");
  const [tier, setTier] = useState<TierFilter>("all");

  /** Analyser topics come back as API values; the UI shows the translated label. */
  const topicLabel = (value: string): string => {
    const key = topicKey(value);
    return key ? t(`common:${key}`) : value;
  };

  const filters: { status?: string; tier?: string } = {};
  if (status !== "all") filters.status = status;
  if (tier !== "all") filters.tier = tier;

  const query = useQuery({
    queryKey: ["threads", status, tier],
    queryFn: () => api.threads(filters),
  });

  const threads = query.data ?? [];

  return (
    <AppShell>
      <div className="mx-auto max-w-5xl space-y-8 pb-10">
        <div className="flex flex-col gap-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
              {t("app:threads.title")}
            </h1>
            <p className="mt-2 text-base text-muted-foreground">{t("app:threads.subtitle")}</p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Select value={status} onValueChange={(value) => setStatus(value as StatusFilter)}>
              <SelectTrigger className="h-11 w-[180px] rounded-2xl border-none bg-white shadow-panel ring-1 ring-black/5 dark:bg-zinc-900">
                <SelectValue placeholder={t("app:threads.statusPlaceholder")} />
              </SelectTrigger>
              <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                {STATUS_OPTIONS.map((option) => (
                  <SelectItem key={option.value} value={option.value} className="rounded-xl">
                    {t(option.labelKey)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={tier} onValueChange={(value) => setTier(value as TierFilter)}>
              <SelectTrigger className="h-11 w-[160px] rounded-2xl border-none bg-white shadow-panel ring-1 ring-black/5 dark:bg-zinc-900">
                <SelectValue placeholder={t("app:threads.priorityPlaceholder")} />
              </SelectTrigger>
              <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                {TIER_OPTIONS.map((option) => (
                  <SelectItem key={option.value} value={option.value} className="rounded-xl">
                    {t(option.labelKey)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        {query.isLoading ? (
          <div className="space-y-4">
            {[0, 1, 2, 3, 4].map((index) => (
              <ThreadRowSkeleton key={index} />
            ))}
          </div>
        ) : query.isError ? (
          <Alert variant="destructive" className="rounded-3xl border-none shadow-panel">
            <AlertTitle>{t("app:threads.errors.loadTitle")}</AlertTitle>
            <AlertDescription>
              {query.error instanceof Error ? query.error.message : t("app:threads.errors.fallback")}
            </AlertDescription>
          </Alert>
        ) : threads.length === 0 ? (
          <Card className="rounded-[2rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
            <CardContent className="flex flex-col items-center gap-4 py-20 text-center">
              <div className="flex h-16 w-16 items-center justify-center rounded-[1.5rem] bg-muted/50">
                <Layers className="h-8 w-8 text-muted-foreground/40" />
              </div>
              <p className="max-w-[200px] text-sm font-bold text-muted-foreground/40 uppercase tracking-wider">
                {t("app:threads.empty")}
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-4">
            <div className="flex items-center justify-between px-2">
              <p className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                {t("app:threads.count", { count: threads.length })}
              </p>
            </div>
            <div className="grid gap-4">
              {threads.map((thread) => (
                <Link
                  key={thread.id}
                  to="/threads/$id"
                  params={{ id: String(thread.id) }}
                  className="group block focus-visible:outline-none"
                  aria-label={thread.title}
                >
                  <Card className="transition-all duration-300 group-hover:-translate-y-1 group-hover:shadow-xl group-focus-visible:ring-2 group-focus-visible:ring-primary group-focus-visible:ring-offset-2 rounded-[2rem] border-none shadow-panel bg-card/50 backdrop-blur-sm group-hover:bg-card">
                    <CardContent className="flex flex-col gap-5 p-6 sm:flex-row sm:items-center sm:justify-between">
                      <div className="min-w-0 flex-1 space-y-3">
                        <div className="flex flex-wrap items-center gap-3">
                          <PriorityBadge tier={thread.priority_tier} className="shadow-none border-none bg-muted/50 text-muted-foreground/70" />
                          <span className="truncate text-[17px] font-bold text-foreground group-hover:text-primary transition-colors">
                            {thread.title}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                          <span className="inline-flex items-center gap-2">
                            <Tag className="h-3.5 w-3.5 text-primary/40" />
                            {topicLabel(thread.topic)}
                          </span>
                          <span className="inline-flex items-center gap-2">
                            <MessagesSquare className="h-3.5 w-3.5 text-primary/40" />
                            {t("common:counts.mentions", { count: thread.mention_count })}
                          </span>
                          <span className="hidden sm:inline">
                            {t("app:threads.firstSeen", { time: relativeTime(thread.first_seen) })}
                          </span>
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center justify-between gap-4 sm:justify-end">
                        <StatusBadge status={thread.status} />
                        <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-muted/30 text-muted-foreground transition-colors group-hover:bg-primary/10 group-hover:text-primary">
                          <ChevronRight className="h-5 w-5" />
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                </Link>
              ))}
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}

