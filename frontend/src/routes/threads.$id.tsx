import { useEffect, useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Copy, ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";

import {
  api,
  type Mention,
  type SentimentLabel,
  type ThreadDetail,
  type ThreadStatus,
} from "@/lib/api";
import {
  MENTION_LANGUAGE_KEYS,
  PRIORITY_KEYS,
  SENTIMENT_KEYS,
  SOURCE_KEYS,
  THREAD_STATUS_KEYS,
  topicKey,
} from "@/lib/enums";
import { formatDecimal, formatNumber } from "@/i18n/format";
import { relativeTime, SENTIMENT_COLORS } from "@/lib/format";
import { cn } from "@/lib/utils";
import { AppShell } from "@/components/AppShell";
import { PriorityBadge } from "@/components/PriorityBadge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";

export const Route = createFileRoute("/threads/$id")({
  head: () => ({ meta: [{ title: "Incident Thread — SentrioPulse" }] }),
  component: ThreadDetailPage,
});

const STATUS_CLASSES: Record<ThreadStatus, string> = {
  open: "border-red-100 bg-red-50 text-red-600 dark:border-red-900/30 dark:bg-red-900/20 dark:text-red-400",
  investigating:
    "border-blue-100 bg-blue-50 text-blue-600 dark:border-blue-900/30 dark:bg-blue-900/20 dark:text-blue-400",
  resolved:
    "border-emerald-100 bg-emerald-50 text-emerald-600 dark:border-emerald-900/30 dark:bg-emerald-900/20 dark:text-emerald-400",
};

const FACTOR_ROWS = [
  { key: "severity", labelKey: "app:thread.breakdown.factors.severity", weight: 0.5 },
  { key: "reach", labelKey: "app:thread.breakdown.factors.reach", weight: 0.3 },
  { key: "velocity", labelKey: "app:thread.breakdown.factors.velocity", weight: 0.2 },
] as const;

const INPUT_ROWS = [
  { key: "mention_count", labelKey: "app:thread.breakdown.inputs.mentions" },
  { key: "raw_reach", labelKey: "app:thread.breakdown.inputs.rawReach" },
  { key: "recent_mentions_60m", labelKey: "app:thread.breakdown.inputs.mentions60m" },
  { key: "worst_negativity", labelKey: "app:thread.breakdown.inputs.worstNegativity" },
  { key: "topic_weight", labelKey: "app:thread.breakdown.inputs.topicWeight" },
] as const;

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

function SentimentChip({ label }: { label: SentimentLabel | null }) {
  const { t } = useTranslation("common");

  if (!label) {
    return (
      <span className="rounded-lg bg-muted px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-muted-foreground/50">
        {t("labels.unscored")}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-black/5 bg-white px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-foreground shadow-sm dark:bg-zinc-800">
      <span
        className="h-1.5 w-1.5 rounded-full"
        style={{ backgroundColor: SENTIMENT_COLORS[label] }}
      />
      {t(SENTIMENT_KEYS[label])}
    </span>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl bg-muted/20 p-4 border border-border/20">
      <p className="text-[9px] font-bold uppercase tracking-[0.1em] text-muted-foreground/40">
        {label}
      </p>
      <p className="text-numeric mt-1.5 text-base font-bold text-foreground leading-none">{value}</p>
    </div>
  );
}

function formatInput(value: number | undefined): string {
  if (value === undefined) return "—";
  return Number.isInteger(value) ? formatNumber(value) : formatDecimal(value);
}

function DetailSkeleton() {
  return (
    <div className="space-y-6">
      <Card className="rounded-3xl border-none shadow-panel">
        <CardHeader className="gap-3 p-6">
          <Skeleton className="h-5 w-24 rounded-full" />
          <Skeleton className="h-8 w-2/3 rounded-lg" />
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-4 p-6 sm:grid-cols-4">
          {[0, 1, 2, 3].map((index) => (
            <Skeleton key={index} className="h-20 w-full rounded-2xl" />
          ))}
        </CardContent>
      </Card>
      <Skeleton className="h-60 w-full rounded-3xl" />
      <Skeleton className="h-80 w-full rounded-3xl" />
    </div>
  );
}

function MentionRow({ mention }: { mention: Mention }) {
  const { t } = useTranslation(["app", "common"]);

  /** Analyser/API values are rendered through their translated labels. */
  const sourceLabel = (value: string): string => {
    const key = SOURCE_KEYS[value as keyof typeof SOURCE_KEYS];
    return key ? t(`common:${key}`) : value;
  };
  const languageLabel = (value: string): string => {
    const key = MENTION_LANGUAGE_KEYS[value as keyof typeof MENTION_LANGUAGE_KEYS];
    return key ? t(`common:${key}`) : value;
  };

  return (
    <div className="rounded-[1.5rem] border border-border/40 bg-background/40 p-5 transition-all hover:bg-background/60 hover:shadow-panel group">
      <div className="flex flex-wrap items-center gap-3 text-[10px] font-bold text-muted-foreground/40 uppercase tracking-wider">
        <span className="text-foreground/70">
          {mention.author ?? t("common:labels.unknownAuthor")}
        </span>
        <span className="h-1 w-1 rounded-full bg-primary/20" />
        <span>{sourceLabel(mention.source)}</span>
        <span className="h-1 w-1 rounded-full bg-primary/20" />
        <span>{relativeTime(mention.created_at)}</span>
        <SentimentChip label={mention.sentiment_label} />
        <span className="rounded-lg bg-muted/50 px-2 py-0.5">
          {languageLabel(mention.language)}
        </span>
      </div>
      <p className="mt-3 whitespace-pre-wrap text-[13px] font-medium leading-relaxed text-foreground/80">
        {mention.text}
      </p>
      {mention.url ? (
        <a
          href={mention.url}
          target="_blank"
          rel="noreferrer"
          className="mt-3 inline-flex items-center gap-1.5 text-[11px] font-bold text-primary transition-all hover:translate-x-0.5"
        >
          <ExternalLink className="h-3 w-3" /> {t("app:thread.viewSource")}
        </a>
      ) : null}
    </div>
  );
}

function ThreadDetailPage() {
  const { id } = Route.useParams();
  const threadId = Number(id);
  const validId = Number.isFinite(threadId);
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState("");
  const { t } = useTranslation(["app", "common"]);

  /** Analyser topics come back as API values; the UI shows the translated label. */
  const topicLabel = (value: string | null | undefined): string => {
    const key = topicKey(value);
    return key ? t(`common:${key}`) : (value ?? "");
  };

  /** Priority tiers are API values too — the breakdown reports one as a raw string. */
  const priorityLabel = (value: string): string => {
    const key = PRIORITY_KEYS[value as keyof typeof PRIORITY_KEYS];
    return key ? t(`common:${key}`) : value;
  };

  const query = useQuery({
    queryKey: ["thread", threadId],
    queryFn: () => api.thread(threadId),
    enabled: validId,
  });

  const statusMutation = useMutation({
    mutationFn: (status: ThreadStatus) => api.updateThreadStatus(threadId, status),
    onSuccess: () => {
      toast.success(t("app:thread.toasts.statusUpdated"));
      void queryClient.invalidateQueries({ queryKey: ["thread", threadId] });
      void queryClient.invalidateQueries({ queryKey: ["threads"] });
      void queryClient.invalidateQueries({ queryKey: ["summary"] });
      void queryClient.invalidateQueries({ queryKey: ["alerts"] });
    },
    onError: (error: unknown) => {
      toast.error(error instanceof Error ? error.message : t("app:thread.toasts.statusFailed"));
    },
  });

  /** Local template, rebuilt in the active language. */
  const buildResponseDraft = (thread: ThreadDetail): string =>
    [
      t("app:thread.draft.paragraph1", {
        count: thread.mention_count,
        topic: topicLabel(thread.topic),
      }),
      "",
      t("app:thread.draft.paragraph2"),
      "",
      t("app:thread.draft.paragraph3"),
    ].join("\n");

  const detail = query.data;
  const defaultDraft = detail ? buildResponseDraft(detail) : "";

  useEffect(() => {
    if (defaultDraft) setDraft(defaultDraft);
  }, [defaultDraft]);

  function handleCopy() {
    if (!navigator.clipboard) {
      toast.error(t("app:thread.toasts.clipboardUnavailable"));
      return;
    }
    void navigator.clipboard
      .writeText(draft)
      .then(() => toast.success(t("app:thread.toasts.copied")))
      .catch(() => toast.error(t("app:thread.toasts.copyFailed")));
  }

  const breakdown = detail?.score_breakdown ?? null;

  return (
    <AppShell>
      <div className="mx-auto max-w-5xl space-y-8 pb-10">
        <Link
          to="/threads"
          className="group inline-flex items-center gap-2 text-sm font-semibold text-muted-foreground transition-colors hover:text-foreground"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-muted/50 group-hover:bg-muted">
            <ArrowLeft className="h-4 w-4" />
          </div>
          {t("app:thread.backToAll")}
        </Link>

        {!validId ? (
          <Alert variant="destructive" className="rounded-3xl border-none shadow-panel">
            <AlertTitle>{t("app:thread.invalidTitle")}</AlertTitle>
            <AlertDescription>{t("app:thread.invalidBody")}</AlertDescription>
          </Alert>
        ) : query.isLoading ? (
          <DetailSkeleton />
        ) : query.isError ? (
          <Alert variant="destructive" className="rounded-3xl border-none shadow-panel">
            <AlertTitle>{t("app:thread.loadErrorTitle")}</AlertTitle>
            <AlertDescription>
              {query.error instanceof Error ? query.error.message : t("app:thread.fallback")}
            </AlertDescription>
          </Alert>
        ) : !detail ? (
          <Alert className="rounded-3xl border-none shadow-panel">
            <AlertTitle>{t("app:thread.notFoundTitle")}</AlertTitle>
            <AlertDescription>{t("app:thread.notFoundBody")}</AlertDescription>
          </Alert>
        ) : (
          <>
            <Card className="rounded-[2.5rem] border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
              <CardHeader className="gap-4 p-8">
                <div className="flex flex-wrap items-center gap-3">
                  <PriorityBadge tier={detail.priority_tier} className="shadow-none border-none bg-muted/50 text-muted-foreground/70" />
                  <StatusBadge status={detail.status} />
                  <span className="rounded-lg bg-muted/30 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-muted-foreground/40">
                    {topicLabel(detail.topic)}
                  </span>
                </div>
                <CardTitle className="text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
                  {detail.title}
                </CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-2 gap-4 p-8 pt-0 sm:grid-cols-4">
                <Stat
                  label={t("app:thread.stats.mentions")}
                  value={formatNumber(detail.mention_count)}
                />
                <Stat
                  label={t("app:thread.stats.priorityScore")}
                  value={detail.priority_score != null ? formatDecimal(detail.priority_score, 3) : "—"}
                />
                <Stat
                  label={t("app:thread.stats.firstSeen")}
                  value={relativeTime(detail.first_seen)}
                />
                <Stat
                  label={t("app:thread.stats.lastSeen")}
                  value={relativeTime(detail.last_seen)}
                />
              </CardContent>
            </Card>

            <div className="grid gap-8 lg:grid-cols-2">
              <Card className="rounded-[2.5rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
                <CardHeader className="p-8 pb-4">
                  <CardTitle className="text-lg font-bold">{t("app:thread.breakdown.title")}</CardTitle>
                  <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                    {breakdown
                      ? t("app:thread.breakdown.formula", {
                          score: formatDecimal(breakdown.score, 3),
                          tier: priorityLabel(breakdown.tier),
                        })
                      : t("app:thread.breakdown.unavailable")}
                  </CardDescription>
                </CardHeader>
                {breakdown ? (
                  <CardContent className="space-y-6 p-8 pt-4">
                    <div className="space-y-5">
                      {FACTOR_ROWS.map((row) => {
                        const factor = breakdown.factors[row.key];
                        const weight = breakdown.weights[row.key] ?? row.weight;
                        return (
                          <div key={row.key} className="space-y-2">
                            <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider">
                              <span className="text-muted-foreground/50">
                                {t(row.labelKey)}{" "}
                                <span className="opacity-60">
                                  ({t("app:thread.breakdown.weight", {
                                    weight: formatDecimal(weight, 1),
                                  })})
                                </span>
                              </span>
                              <span className="text-numeric text-primary/70">
                                {formatNumber(Math.round(factor * 100))}%
                              </span>
                            </div>
                            <Progress
                              value={Math.round(factor * 100)}
                              className="h-1.5 rounded-full bg-muted/50"
                            />
                          </div>
                        );
                      })}
                    </div>
                    <Separator className="bg-border/20" />
                    <div className="grid grid-cols-2 gap-4">
                      {INPUT_ROWS.map((row) => (
                        <div key={row.key} className="rounded-2xl bg-muted/10 p-3 border border-border/10">
                          <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
                            {t(row.labelKey)}
                          </p>
                          <p className="text-numeric mt-1 text-[13px] font-bold text-foreground/70 leading-none">
                            {formatInput(breakdown.inputs[row.key])}
                          </p>
                        </div>
                      ))}
                    </div>
                  </CardContent>
                ) : null}
              </Card>

              <div className="space-y-8">
                <Card className="rounded-[2.5rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
                  <CardHeader className="p-8 pb-4">
                    <CardTitle className="text-lg font-bold">{t("app:thread.status.title")}</CardTitle>
                    <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                      {t("app:thread.status.subtitle")}
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="flex flex-wrap items-center gap-4 p-8 pt-4">
                    <Select
                      value={detail.status}
                      onValueChange={(value) => statusMutation.mutate(value as ThreadStatus)}
                      disabled={statusMutation.isPending}
                    >
                      <SelectTrigger className="h-11 w-[200px] rounded-2xl border-none bg-muted/30 shadow-sm ring-1 ring-black/5">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                        <SelectItem value="open" className="rounded-xl">
                          {t(`common:${THREAD_STATUS_KEYS.open}`)}
                        </SelectItem>
                        <SelectItem value="investigating" className="rounded-xl">
                          {t(`common:${THREAD_STATUS_KEYS.investigating}`)}
                        </SelectItem>
                        <SelectItem value="resolved" className="rounded-xl">
                          {t(`common:${THREAD_STATUS_KEYS.resolved}`)}
                        </SelectItem>
                      </SelectContent>
                    </Select>
                    <span className="text-[10px] font-bold text-muted-foreground/30 uppercase tracking-wider">
                      {statusMutation.isPending
                        ? t("app:thread.status.updating")
                        : t("app:thread.status.applied")}
                    </span>
                  </CardContent>
                </Card>

                <Card className="rounded-[2.5rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
                  <CardHeader className="p-8 pb-4">
                    <CardTitle className="text-lg font-bold">{t("app:thread.draft.title")}</CardTitle>
                    <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                      {t("app:thread.draft.subtitle")}
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4 p-8 pt-4">
                    <Textarea
                      value={draft}
                      onChange={(event) => setDraft(event.target.value)}
                      className="min-h-[160px] resize-none rounded-2xl border-none bg-muted/20 p-5 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary/30"
                    />
                    <div className="flex justify-end">
                      <Button
                        variant="outline"
                        className="h-11 gap-2 rounded-2xl border-none bg-white font-bold shadow-panel ring-1 ring-black/5 transition-all hover:bg-muted dark:bg-zinc-900"
                        onClick={handleCopy}
                      >
                        <Copy className="h-4 w-4 text-primary/70" /> {t("common:actions.copy")}
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              </div>
            </div>

            <Card className="rounded-[2.5rem] border-none shadow-panel bg-card/50 backdrop-blur-sm">
              <CardHeader className="p-8 pb-4">
                <CardTitle className="text-lg font-bold">
                  {t("app:thread.grouped.title", { count: detail.mentions.length })}
                </CardTitle>
                <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                  {t("app:thread.grouped.subtitle")}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4 p-8 pt-4">
                {detail.mentions.length === 0 ? (
                  <div className="flex flex-col items-center gap-3 py-10 text-center">
                    <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-muted/50">
                      <ExternalLink className="h-6 w-6 text-muted-foreground/40" />
                    </div>
                    <p className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
                      {t("app:thread.grouped.empty")}
                    </p>
                  </div>
                ) : (
                  detail.mentions.map((mention) => <MentionRow key={mention.id} mention={mention} />)
                )}
              </CardContent>
            </Card>
          </>
        )}
      </div>
    </AppShell>
  );
}

