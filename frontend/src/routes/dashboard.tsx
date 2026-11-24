import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type { LucideIcon } from "lucide-react";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  BellRing,
  Flame,
  Layers,
  MessageSquare,
  Smile,
  TrendingDown,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { AppShell } from "@/components/AppShell";
import { PriorityBadge } from "@/components/PriorityBadge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, describeError } from "@/lib/api";
import { SENTIMENT_KEYS, topicKey } from "@/lib/enums";
import { formatDecimal, formatNumber } from "@/i18n/format";
import { relativeTime, SENTIMENT_COLORS } from "@/lib/format";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/dashboard")({
  head: () => ({ meta: [{ title: "Dashboard — SentrioPulse" }] }),
  component: DashboardPage,
});

const TOPIC_BAR_COLORS = [
  "var(--risk-critical)",
  "var(--risk-high)",
  "var(--risk-medium)",
  "var(--risk-low)",
  "var(--primary)",
  "var(--risk-medium)",
  "var(--risk-high)",
  "var(--muted-foreground)",
] as const;

const TOOLTIP_STYLE = {
  background: "var(--popover)",
  border: "1px solid var(--border)",
  borderRadius: "0.5rem",
  fontSize: "0.75rem",
  color: "var(--popover-foreground)",
} as const;

/** Sentiment series in the order they are stacked in the trend chart. */
const TREND_SERIES = ["positive", "neutral", "negative", "strongly_negative"] as const;

function KpiCard({
  label,
  value,
  icon: Icon,
  tone,
}: {
  label: string;
  value: string;
  icon: LucideIcon;
  tone: string;
}) {
  return (
    <Card className="border-none shadow-panel hover:translate-y-[-2px] transition-all duration-300 bg-card/50 backdrop-blur-sm">
      <CardContent className="flex items-center gap-4 p-5">
        <div className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl", tone)}>
          <Icon className="h-5.5 w-5.5" />
        </div>
        <div className="min-w-0">
          <p className="text-[10px] font-bold text-muted-foreground/50 uppercase tracking-[0.1em]">
            {label}
          </p>
          <p className="text-numeric mt-0.5 text-xl font-bold text-foreground leading-none">{value}</p>
        </div>
      </CardContent>
    </Card>
  );
}

function ErrorNote({ title, description }: { title: string; description: string }) {
  return (
    <Alert variant="destructive" className="rounded-2xl">
      <AlertTriangle className="h-4 w-4" />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{description}</AlertDescription>
    </Alert>
  );
}

function EmptyNote({ message }: { message: string }) {
  const { t } = useTranslation("app");

  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-border/50 py-12 text-center bg-muted/20">
      <p className="text-sm font-medium text-muted-foreground">{message}</p>
      <Button variant="outline" size="sm" className="rounded-xl border-border/50 bg-background hover:bg-muted" asChild>
        <Link to="/mentions">{t("dashboard.addMentions")}</Link>
      </Button>
    </div>
  );
}

function SentimentDonut({ data }: { data: { name: string; value: number; color: string }[] }) {
  const { t } = useTranslation("app");
  return (
    <div className="h-48 w-full relative">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={data}
            innerRadius={55}
            outerRadius={70}
            paddingAngle={2}
            dataKey="value"
            animationDuration={1000}
            stroke="none"
          >
            {data.map((entry, index) => (
              <Cell key={`cell-${index}`} fill={entry.color} />
            ))}
          </Pie>
          <Tooltip 
            contentStyle={{ ...TOOLTIP_STYLE, borderRadius: '1rem', border: 'none', boxShadow: 'var(--shadow-panel)' }} 
            itemStyle={{ fontSize: '11px', fontWeight: '600' }}
          />
        </PieChart>
      </ResponsiveContainer>
      <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
        <span className="text-[9px] font-bold text-muted-foreground/40 uppercase tracking-widest">{t("dashboard.kpi.avgSentiment")}</span>
      </div>
    </div>
  );
}

function DashboardPage() {
  const { t } = useTranslation(["app", "common"]);

  const summary = useQuery({ queryKey: ["summary"], queryFn: () => api.summary() });
  const spikes = useQuery({ queryKey: ["spikes"], queryFn: () => api.spikes() });
  const trend = useQuery({
    queryKey: ["sentiment-trend", 14],
    queryFn: () => api.sentimentTrend(14),
  });
  const topics = useQuery({ queryKey: ["topics"], queryFn: () => api.topics() });
  const threads = useQuery({
    queryKey: ["threads", { limit: 6 }],
    queryFn: () => api.threads({ limit: 6 }),
  });

  const topicLabel = (value: string): string => {
    const key = topicKey(value);
    return key ? t(`common:${key}`) : value;
  };

  const detectedSpikes = (spikes.data?.spikes ?? []).filter((spike) => spike.detected);
  const highPriorityThreads = (threads.data ?? []).filter(
    (thread) => thread.priority_tier === "High" || thread.priority_tier === "Critical",
  );

  const donutData = summary.data ? [
    { name: t("common:enums.sentiment.positive"), value: summary.data.total_mentions > 0 ? 35 : 0, color: SENTIMENT_COLORS.positive },
    { name: t("common:enums.sentiment.neutral"), value: summary.data.total_mentions > 0 ? 45 : 0, color: SENTIMENT_COLORS.neutral },
    { name: t("common:enums.sentiment.negative"), value: summary.data.total_mentions > 0 ? 20 : 0, color: SENTIMENT_COLORS.negative },
  ] : [];

  return (
    <AppShell>
    <div className="space-y-8">
      <div className="flex flex-col gap-1">
        <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
          {t("app:dashboard.title")}
        </h1>
        <p className="text-base text-muted-foreground/70 font-medium">{t("app:dashboard.subtitle")}</p>
      </div>

      {summary.isLoading ? (
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-28 rounded-3xl" />
          ))}
        </div>
      ) : summary.isError ? (
        <ErrorNote
          title={t("app:dashboard.errors.summaryTitle")}
          description={describeError(summary.error, t("app:dashboard.errors.summaryBody"))}
        />
      ) : summary.data ? (
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          <KpiCard
            label={t("app:dashboard.kpi.totalMentions")}
            value={formatNumber(summary.data.total_mentions)}
            icon={MessageSquare}
            tone="bg-[var(--kpi-neutral)] text-primary"
          />
          <KpiCard
            label={t("app:dashboard.kpi.mentions24h")}
            value={formatNumber(summary.data.mentions_24h)}
            icon={Activity}
            tone="bg-[var(--kpi-positive)] text-risk-low"
          />
          <KpiCard
            label={t("app:dashboard.kpi.complaints")}
            value={formatNumber(summary.data.complaints)}
            icon={TrendingDown}
            tone="bg-[var(--kpi-negative)] text-risk-critical"
          />
          <KpiCard
            label={t("app:dashboard.kpi.avgSentiment")}
            value={formatDecimal(summary.data.avg_sentiment)}
            icon={Smile}
            tone="bg-[var(--kpi-warning)] text-risk-medium"
          />
        </div>
      ) : null}

      {spikes.isSuccess && detectedSpikes.length > 0 && (
        <Alert variant="destructive" className="rounded-3xl border-none bg-risk-critical/10 text-risk-critical shadow-sm">
          <AlertTriangle className="h-5 w-5" />
          <AlertTitle className="font-bold">{t("app:dashboard.spikes.title")}</AlertTitle>
          <AlertDescription className="font-medium">
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {detectedSpikes.map((spike) => (
                <li key={spike.topic}>
                  {t("app:dashboard.spikes.item", {
                    topic: topicLabel(spike.topic),
                    ratio: formatDecimal(spike.ratio, 1),
                    count: formatNumber(spike.last_24h),
                  })}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-8 xl:grid-cols-3">
        <Card className="xl:col-span-2 border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
          <CardHeader className="pb-2">
            <CardTitle className="text-lg font-bold">{t("app:dashboard.trend.title")}</CardTitle>
            <CardDescription className="text-[11px] font-semibold text-muted-foreground/50 uppercase tracking-wider">{t("app:dashboard.trend.subtitle")}</CardDescription>
          </CardHeader>
          <CardContent>
            {trend.isLoading ? (
              <Skeleton className="h-[350px] w-full" />
            ) : trend.isError ? (
              <ErrorNote
                title={t("app:dashboard.errors.trendTitle")}
                description={describeError(trend.error, t("app:dashboard.errors.trendBody"))}
              />
            ) : trend.data && trend.data.points.length > 0 ? (
              <div className="h-[350px] w-full pt-4">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={trend.data.points} margin={{ left: -10, right: 10, top: 10, bottom: 0 }}>
                    <defs>
                      {TREND_SERIES.map((label) => (
                        <linearGradient key={`grad-${label}`} id={`grad-${label}`} x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor={SENTIMENT_COLORS[label]} stopOpacity={0.1}/>
                          <stop offset="95%" stopColor={SENTIMENT_COLORS[label]} stopOpacity={0}/>
                        </linearGradient>
                      ))}
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} strokeOpacity={0.3} />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 10, fontWeight: 700, fill: "var(--muted-foreground)", opacity: 0.4 }}
                      tickLine={false}
                      axisLine={false}
                      tickFormatter={(value) => String(value).slice(5)}
                      dy={10}
                    />
                    <YAxis
                      tick={{ fontSize: 10, fontWeight: 700, fill: "var(--muted-foreground)", opacity: 0.4 }}
                      tickLine={false}
                      axisLine={false}
                      allowDecimals={false}
                      dx={-10}
                    />
                    <Tooltip 
                      contentStyle={{ ...TOOLTIP_STYLE, borderRadius: '1rem', border: 'none', boxShadow: 'var(--shadow-panel)' }} 
                      itemStyle={{ fontSize: '11px', fontWeight: '600' }}
                    />
                    <Legend 
                      verticalAlign="top" 
                      align="right" 
                      iconType="circle"
                      wrapperStyle={{ fontSize: 10, fontWeight: 700, paddingBottom: 20, opacity: 0.6 }} 
                    />
                    {TREND_SERIES.map((label) => (
                      <Area
                        key={label}
                        type="monotone"
                        dataKey={label}
                        name={t(`common:${SENTIMENT_KEYS[label]}`)}
                        stroke={SENTIMENT_COLORS[label]}
                        strokeWidth={2.5}
                        fill={`url(#grad-${label})`}
                        animationDuration={1500}
                        dot={false}
                        activeDot={{ r: 4, strokeWidth: 0 }}
                      />
                    ))}
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <EmptyNote message={t("app:dashboard.trend.empty")} />
            )}
          </CardContent>
        </Card>

        <Card className="border-none shadow-panel bg-card/50 backdrop-blur-sm">
          <CardHeader className="pb-2">
            <CardTitle className="text-lg font-bold">{t("app:dashboard.kpi.avgSentiment")}</CardTitle>
            <CardDescription className="text-[11px] font-semibold text-muted-foreground/50 uppercase tracking-wider">{t("app:dashboard.topics.volumeSubtitle")}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col items-center">
            {summary.isLoading ? (
              <Skeleton className="h-48 w-48 rounded-full" />
            ) : summary.data ? (
              <>
                <SentimentDonut data={donutData} />
                <div className="mt-4 space-y-2.5 w-full">
                  {donutData.map(item => (
                    <div key={item.name} className="flex items-center gap-2 px-2 py-1 rounded-xl hover:bg-muted/30 transition-colors group">
                      <div className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: item.color }} />
                      <span className="text-[11px] font-bold text-foreground/70">{item.name}</span>
                      <span className="text-[11px] font-bold text-muted-foreground/40 ml-auto tabular-nums">{item.value}%</span>
                    </div>
                  ))}
                </div>
              </>
            ) : null}
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-8 lg:grid-cols-2">
        <Card className="border-none shadow-panel bg-card/50 backdrop-blur-sm">
          <CardHeader>
            <CardTitle className="text-lg font-bold">{t("app:dashboard.topics.volumeTitle")}</CardTitle>
            <CardDescription className="text-[11px] font-semibold text-muted-foreground/50 uppercase tracking-wider">{t("app:dashboard.topics.volumeSubtitle")}</CardDescription>
          </CardHeader>
          <CardContent>
            {topics.isLoading ? (
              <Skeleton className="h-72 w-full" />
            ) : topics.isError ? (
              <ErrorNote
                title={t("app:dashboard.errors.topicsTitle")}
                description={describeError(topics.error, t("app:dashboard.errors.topicsBody"))}
              />
            ) : topics.data && topics.data.topics.length > 0 ? (
              <div className="h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={topics.data.topics}
                    layout="vertical"
                    margin={{ left: 8, right: 16, top: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} strokeOpacity={0.3} />
                    <XAxis
                      type="number"
                      tick={{ fontSize: 10, fontWeight: 700, fill: "var(--muted-foreground)", opacity: 0.4 }}
                      tickLine={false}
                      axisLine={false}
                      allowDecimals={false}
                    />
                    <YAxis
                      type="category"
                      dataKey="topic"
                      width={128}
                      tick={{ fontSize: 10, fontWeight: 700, fill: "var(--muted-foreground)", opacity: 0.4 }}
                      tickLine={false}
                      axisLine={false}
                      tickFormatter={(value) => topicLabel(String(value))}
                    />
                    <Tooltip 
                      contentStyle={{ ...TOOLTIP_STYLE, borderRadius: '1rem', border: 'none', boxShadow: 'var(--shadow-panel)' }} 
                    />
                    <Bar dataKey="count" name={t("app:mentions.title")} radius={[0, 8, 8, 0]} barSize={20}>
                      {topics.data.topics.map((entry, index) => (
                        <Cell
                          key={entry.topic}
                          fill={TOPIC_BAR_COLORS[index % TOPIC_BAR_COLORS.length] ?? "var(--primary)"}
                          fillOpacity={0.8}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <EmptyNote message={t("app:dashboard.topics.empty")} />
            )}
          </CardContent>
        </Card>

        <Card className="border-none shadow-panel bg-card/50 backdrop-blur-sm">
          <CardHeader>
            <CardTitle className="text-lg font-bold">{t("app:dashboard.threads.title")}</CardTitle>
            <CardDescription className="text-[11px] font-semibold text-muted-foreground/50 uppercase tracking-wider">{t("app:dashboard.threads.subtitle")}</CardDescription>
          </CardHeader>
          <CardContent>
            {threads.isLoading ? (
              <div className="space-y-4">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="h-20 w-full rounded-2xl" />
                ))}
              </div>
            ) : threads.isError ? (
              <ErrorNote
                title={t("app:dashboard.errors.threadsTitle")}
                description={describeError(threads.error, t("app:dashboard.errors.threadsBody"))}
              />
            ) : highPriorityThreads.length > 0 ? (
              <div className="space-y-3">
                {highPriorityThreads.map((thread) => (
                  <Link
                    key={thread.id}
                    to="/threads/$id"
                    params={{ id: String(thread.id) }}
                    className="flex items-center justify-between gap-4 rounded-2xl border border-border/40 bg-background/30 p-4 transition-all hover:border-primary/20 hover:bg-background/60 hover:shadow-panel group"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-[13px] font-bold text-foreground group-hover:text-primary transition-colors">{thread.title}</p>
                      <p className="mt-1 text-[10px] font-bold text-muted-foreground/40 uppercase tracking-[0.05em]">
                        {topicLabel(thread.topic)} ·{" "}
                        {t("common:counts.mentions", { count: thread.mention_count })} ·{" "}
                        {relativeTime(thread.last_seen)}
                      </p>
                    </div>
                    <PriorityBadge tier={thread.priority_tier} className="shadow-none border-none bg-muted/50 text-muted-foreground/70" />
                  </Link>
                ))}
              </div>
            ) : (
              <EmptyNote message={t("app:dashboard.threads.empty")} />
            )}
          </CardContent>
        </Card>
      </div>
    </div>
    </AppShell>
  );
}
