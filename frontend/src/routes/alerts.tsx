import { createFileRoute, Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { BellRing, Check, ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";

import { AppShell } from "@/components/AppShell";
import { PriorityBadge } from "@/components/PriorityBadge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, ApiError, type AlertItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/alerts")({
  head: () => ({ meta: [{ title: "Alerts — SentrioPulse" }] }),
  component: AlertsPage,
});

type Filter = "unread" | "all";

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function AlertsPage() {
  const { t } = useTranslation("app");
  const { session } = useAuth();
  const [filter, setFilter] = useState<Filter>("unread");
  const queryClient = useQueryClient();

  const alerts = useQuery({
    queryKey: ["alerts", filter],
    queryFn: () => (filter === "unread" ? api.alerts({ acknowledged: false }) : api.alerts()),
    enabled: Boolean(session),
  });
  const items = alerts.data ?? [];

  const acknowledge = useMutation({
    mutationFn: (id: number) => api.acknowledgeAlert(id),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["alerts"] }),
        queryClient.invalidateQueries({ queryKey: ["summary"] }),
      ]);
      toast.success(t("alerts.toasts.acknowledged"));
    },
    onError: (error) => {
      toast.error(errorMessage(error, t("alerts.errors.ackFailed")));
    },
  });

  return (
    <AppShell>
      <div className="mx-auto w-full max-w-5xl space-y-8 pb-10">
        <header className="flex flex-col gap-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
              {t("alerts.title")}
            </h1>
            <p className="mt-2 text-base text-muted-foreground">{t("alerts.subtitle")}</p>
          </div>
          <Tabs
            value={filter}
            onValueChange={(value) => setFilter(value as Filter)}
            className="w-full sm:w-auto"
          >
            <TabsList className="h-11 rounded-2xl bg-muted/30 p-1 ring-1 ring-black/5">
              <TabsTrigger
                value="unread"
                className="rounded-xl px-6 text-sm font-bold data-[state=active]:bg-white data-[state=active]:shadow-sm dark:data-[state=active]:bg-zinc-800"
              >
                {t("alerts.unread")}
              </TabsTrigger>
              <TabsTrigger
                value="all"
                className="rounded-xl px-6 text-sm font-bold data-[state=active]:bg-white data-[state=active]:shadow-sm dark:data-[state=active]:bg-zinc-800"
              >
                {t("alerts.all")}
              </TabsTrigger>
            </TabsList>
          </Tabs>
        </header>

        {alerts.isPending ? (
          <div className="space-y-4">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-32 w-full rounded-[2rem]" />
            ))}
          </div>
        ) : alerts.isError ? (
          <Alert variant="destructive" className="rounded-[2rem] border-none shadow-panel">
            <AlertTitle>{t("alerts.errors.loadTitle")}</AlertTitle>
            <AlertDescription>{errorMessage(alerts.error, t("alerts.errors.loadBody"))}</AlertDescription>
          </Alert>
        ) : items.length === 0 ? (
          <Card className="rounded-[2rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
            <CardContent className="flex flex-col items-center gap-4 py-20 text-center">
              <div className="flex h-16 w-16 items-center justify-center rounded-[1.5rem] bg-muted/50 text-muted-foreground/40">
                <BellRing className="h-8 w-8" />
              </div>
              <p className="max-w-[200px] text-sm font-bold text-muted-foreground/40 uppercase tracking-wider">
                {t("alerts.empty")}
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-4">
            {items.map((alert) => (
              <AlertCard
                key={alert.id}
                alert={alert}
                acknowledging={acknowledge.isPending && acknowledge.variables === alert.id}
                onAcknowledge={() => acknowledge.mutate(alert.id)}
              />
            ))}
          </div>
        )}
      </div>
    </AppShell>
  );
}

function AlertCard({
  alert,
  acknowledging,
  onAcknowledge,
}: {
  alert: AlertItem;
  acknowledging: boolean;
  onAcknowledge: () => void;
}) {
  const { t } = useTranslation("app");

  return (
    <Card
      className={cn(
        "transition-all duration-300 rounded-[2rem] border-none shadow-panel bg-card/50 backdrop-blur-sm",
        alert.acknowledged ? "opacity-70 grayscale-[0.5]" : "hover:shadow-xl hover:-translate-y-1 hover:bg-card",
      )}
    >
      <CardContent className="flex flex-col gap-4 p-6">
        <div className="flex flex-wrap items-center gap-3">
          <PriorityBadge tier={alert.tier} className="shadow-none border-none bg-muted/50 text-muted-foreground/70" />
          {alert.acknowledged ? (
            <Badge
              variant="secondary"
              className="gap-1 rounded-lg border-none bg-emerald-500/10 text-[10px] font-bold uppercase tracking-wider text-emerald-600"
            >
              <Check className="h-3 w-3" /> {t("alerts.acknowledged")}
            </Badge>
          ) : (
            <div className="h-2 w-2 animate-pulse rounded-full bg-primary" />
          )}
          <span className="rounded-lg bg-muted/30 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-muted-foreground/50">
            {alert.channel}
          </span>
          <span className="text-numeric text-[10px] font-bold uppercase tracking-wider text-muted-foreground/40">
            {relativeTime(alert.sent_at)}
          </span>
        </div>

        <p className="text-sm font-bold leading-relaxed text-foreground/80">{alert.summary}</p>

        <div className="flex flex-wrap items-center justify-between gap-4 pt-2">
          <Link
            to="/threads/$id"
            params={{ id: String(alert.thread_id) }}
            className="group inline-flex items-center gap-2 text-sm font-bold text-primary transition-colors hover:text-primary/80"
          >
            <span className="truncate max-w-[300px]">{alert.thread_title ?? t("alerts.untitledThread")}</span>
            <div className="flex h-7 w-7 items-center justify-center rounded-xl bg-primary/10 transition-colors group-hover:bg-primary/20">
              <ExternalLink className="h-3.5 w-3.5" />
            </div>
          </Link>
          {alert.acknowledged ? null : (
            <Button
              size="sm"
              variant="outline"
              onClick={onAcknowledge}
              disabled={acknowledging}
              className="h-9 gap-2 rounded-xl border-none bg-white font-bold shadow-panel ring-1 ring-black/5 transition-all hover:bg-muted dark:bg-zinc-900"
            >
              <Check className="h-4 w-4 text-emerald-500" /> {t("alerts.acknowledge")}
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

