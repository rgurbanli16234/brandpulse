import { createFileRoute } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Building2, Gauge, Hash, KeyRound, Plus, Radar, RefreshCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Trans, useTranslation } from "react-i18next";

import { AppShell } from "@/components/AppShell";
import { LanguageOptions } from "@/components/LanguageSwitcher";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import {
  api,
  ApiError,
  type Business,
  type KeywordType,
  type Source,
  type SourceType,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { KEYWORD_TYPE_KEYS, SOURCE_KEYS } from "@/lib/enums";
import { isPlanId } from "@/lib/plans";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/settings")({
  head: () => ({ meta: [{ title: "Settings — SentrioPulse" }] }),
  component: SettingsPage,
});

const KEYWORD_TYPES = [
  { value: "brand", labelKey: `common:${KEYWORD_TYPE_KEYS.brand}` },
  { value: "product", labelKey: `common:${KEYWORD_TYPE_KEYS.product}` },
  { value: "executive", labelKey: `common:${KEYWORD_TYPE_KEYS.executive}` },
  { value: "typo", labelKey: `common:${KEYWORD_TYPE_KEYS.typo}` },
  { value: "competitor", labelKey: `common:${KEYWORD_TYPE_KEYS.competitor}` },
] as const satisfies ReadonlyArray<{ value: KeywordType; labelKey: string }>;

const SOURCE_TYPES = [
  { value: "csv", labelKey: `common:${SOURCE_KEYS.csv}` },
  { value: "manual", labelKey: `common:${SOURCE_KEYS.manual}` },
  { value: "reddit", labelKey: `common:${SOURCE_KEYS.reddit}` },
  { value: "rss", labelKey: `common:${SOURCE_KEYS.rss}` },
  { value: "demo", labelKey: `common:${SOURCE_KEYS.demo}` },
] as const satisfies ReadonlyArray<{ value: SourceType; labelKey: string }>;

/** Source types the backend pulls on a schedule (and that can be synced on demand). */
const PULL_SOURCE_TYPES: SourceType[] = ["rss"];

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function SettingsPage() {
  const { t } = useTranslation(["app", "common"]);
  const { session } = useAuth();

  return (
    <AppShell>
      {session ? (
        <div className="mx-auto w-full max-w-5xl space-y-8 pb-10">
          <header>
            <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
              {t("app:settings.title")}
            </h1>
            <p className="mt-2 text-base text-muted-foreground">{t("app:settings.subtitle")}</p>
          </header>

          <div className="grid gap-8 lg:grid-cols-2">
            <div className="space-y-8">
              <BusinessSection business={session.business} />
              <LanguageSection />
              <AnalyzerSection />
              <ThresholdsSection />
              <AccountSection />
            </div>
            <div className="space-y-8">
              <KeywordsSection />
              <SourcesSection />
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}

/* ---------- Business ---------- */

function BusinessSection({ business }: { business: Business }) {
  const { t } = useTranslation(["app", "pricing"]);

  /** Plan values are ids from the API; the UI shows the translated plan name. */
  const planLabel = isPlanId(business.plan)
    ? t(`pricing:plans.items.${business.plan}.name`)
    : business.plan;

  return (
    <Card className="rounded-[2.5rem] border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Building2 className="h-5 w-5" />
          </div>
          {t("app:settings.business.title")}
        </CardTitle>
        <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
          {t("app:settings.business.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 p-8 pt-4 sm:grid-cols-2">
        <Field label={t("app:settings.business.name")} value={business.name} />
        <Field label={t("app:settings.business.plan")} value={planLabel} />
        <Field label={t("app:settings.business.alertEmail")} value={business.alert_email} />
        <Field label={t("app:settings.business.webhook")} value={business.webhook_url} />
      </CardContent>
    </Card>
  );
}

function Field({ label, value }: { label: string; value: string | null }) {
  const { t } = useTranslation("app");
  const notSet = t("settings.business.notSet");

  return (
    <div className="rounded-2xl bg-muted/10 p-4 border border-border/10 transition-all hover:bg-muted/20">
      <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
        {label}
      </p>
      <p
        className="mt-1.5 truncate text-[13px] font-bold text-foreground/70"
        title={value ?? notSet}
      >
        {value && value.length > 0 ? value : notSet}
      </p>
    </div>
  );
}

/* ---------- Keywords ---------- */

function KeywordsSection() {
  const { t } = useTranslation(["app", "common"]);
  const queryClient = useQueryClient();
  const [term, setTerm] = useState("");
  const [type, setType] = useState<KeywordType>("brand");

  const keywords = useQuery({ queryKey: ["keywords"], queryFn: () => api.keywords() });
  const keywordItems = keywords.data ?? [];

  const createKeyword = useMutation({
    mutationFn: (input: { term: string; type: KeywordType }) => api.createKeyword(input),
    onSuccess: async () => {
      setTerm("");
      await queryClient.invalidateQueries({ queryKey: ["keywords"] });
      toast.success(t("app:settings.keywords.added"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.keywords.addFailed"))),
  });

  const deleteKeyword = useMutation({
    mutationFn: (id: number) => api.deleteKeyword(id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["keywords"] });
      toast.success(t("app:settings.keywords.removed"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.keywords.removeFailed"))),
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = term.trim();
    if (trimmed.length === 0) {
      toast.error(t("app:settings.keywords.enterTerm"));
      return;
    }
    createKeyword.mutate({ term: trimmed, type });
  }

  return (
    <Card className="rounded-[2.5rem] border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Hash className="h-5 w-5" />
          </div>
          {t("app:settings.keywords.title")}
        </CardTitle>
        <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
          {t("app:settings.keywords.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6 p-8 pt-4">
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-[1fr,160px]">
            <div className="space-y-2">
              <Label htmlFor="keyword-term" className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30">
                {t("app:settings.keywords.term")}
              </Label>
              <Input
                id="keyword-term"
                value={term}
                onChange={(event) => setTerm(event.target.value)}
                placeholder={t("app:settings.keywords.placeholder")}
                className="h-11 rounded-2xl border-none bg-muted/20 p-4 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary/30"
              />
            </div>
            <div className="space-y-2">
              <Label className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30">
                {t("app:settings.keywords.type")}
              </Label>
              <Select value={type} onValueChange={(value) => setType(value as KeywordType)}>
                <SelectTrigger className="h-11 rounded-2xl border-none bg-muted/20 shadow-sm ring-1 ring-black/5">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                  {KEYWORD_TYPES.map((option) => (
                    <SelectItem key={option.value} value={option.value} className="rounded-xl">
                      {t(option.labelKey)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <Button
            type="submit"
            disabled={createKeyword.isPending}
            className="h-11 gap-2 rounded-2xl font-bold shadow-md shadow-primary/20 transition-all hover:scale-[1.02]"
          >
            <Plus className="h-4 w-4" /> {t("app:settings.keywords.add")}
          </Button>
        </form>

        <Separator className="bg-border/20" />

        {keywords.isPending ? (
          <div className="space-y-3">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-12 w-full rounded-2xl" />
            ))}
          </div>
        ) : keywords.isError ? (
          <Alert variant="destructive" className="rounded-2xl border-none shadow-sm">
            <AlertTitle>{t("app:settings.keywords.loadError")}</AlertTitle>
            <AlertDescription>
              {errorMessage(keywords.error, t("app:settings.keywords.loadErrorBody"))}
            </AlertDescription>
          </Alert>
        ) : keywordItems.length === 0 ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-[1.5rem] bg-muted/50 text-muted-foreground/20">
              <Hash className="h-6 w-6" />
            </div>
            <p className="text-[11px] font-bold text-muted-foreground/30 uppercase tracking-wider">
              {t("app:settings.keywords.empty")}
            </p>
          </div>
        ) : (
          <ul className="space-y-2">
            {keywordItems.map((keyword) => (
              <li
                key={keyword.id}
                className="group flex items-center justify-between gap-3 rounded-2xl bg-muted/10 p-3 border border-border/10 transition-all hover:bg-muted/20"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="truncate text-[13px] font-bold text-foreground/70">
                    {keyword.term}
                  </span>
                  <Badge
                    variant="outline"
                    className="rounded-lg border-none bg-background px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider shadow-none text-muted-foreground/50"
                  >
                    {t(`common:${KEYWORD_TYPE_KEYS[keyword.type]}`)}
                  </Badge>
                </div>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 rounded-xl transition-all hover:bg-red-500/10 hover:text-red-600"
                  aria-label={t("app:settings.keywords.deleteAria", { term: keyword.term })}
                  disabled={deleteKeyword.isPending && deleteKeyword.variables === keyword.id}
                  onClick={() => deleteKeyword.mutate(keyword.id)}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ---------- Sources ---------- */

function SourcesSection() {
  const { t } = useTranslation(["app", "common"]);
  const queryClient = useQueryClient();
  const [type, setType] = useState<SourceType>("csv");
  const [feedUrls, setFeedUrls] = useState("");

  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.sources() });
  const sourceItems = sources.data ?? [];

  /** Source types come back as API values; the UI shows the translated label. */
  const sourceTypeLabel = (value: string): string => {
    const key = SOURCE_KEYS[value as keyof typeof SOURCE_KEYS];
    return key ? t(`common:${key}`) : value;
  };

  const describeSource = (source: Source): string => {
    const state = source.enabled ? t("common:labels.enabled") : t("common:labels.disabled");
    if (source.type === "rss") {
      const feeds = source.config_json?.["feeds"];
      const count = Array.isArray(feeds) ? feeds.length : 0;
      return count > 0
        ? t("app:settings.sources.feedSummary", { count, state })
        : t("app:settings.sources.noFeeds");
    }
    return state;
  };

  const createSource = useMutation({
    mutationFn: (input: { type: SourceType; config_json?: Record<string, unknown> }) =>
      api.createSource(input),
    onSuccess: async () => {
      setFeedUrls("");
      await queryClient.invalidateQueries({ queryKey: ["sources"] });
      toast.success(t("app:settings.sources.added"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.sources.addFailed"))),
  });

  const syncSource = useMutation({
    mutationFn: (id: number) => api.syncSource(id),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: ["sources"] });
      await queryClient.invalidateQueries({ queryKey: ["mentions"] });
      toast.success(
        result.mentions_created > 0
          ? t("app:settings.sources.pulled", { count: result.mentions_created })
          : t("app:settings.sources.noNew"),
      );
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.sources.syncFailed"))),
  });

  const updateSource = useMutation({
    mutationFn: (input: { id: number; enabled: boolean }) =>
      api.updateSource(input.id, { enabled: input.enabled }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["sources"] });
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.sources.updateFailed"))),
  });

  const deleteSource = useMutation({
    mutationFn: (id: number) => api.deleteSource(id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["sources"] });
      toast.success(t("app:settings.sources.removed"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.sources.removeFailed"))),
  });

  function addSource() {
    if (type !== "rss") {
      createSource.mutate({ type });
      return;
    }
    const feeds = feedUrls
      .split(/[\s,]+/)
      .map((url) => url.trim())
      .filter((url) => url.length > 0);
    if (feeds.length === 0) {
      toast.error(t("app:settings.sources.addFeed"));
      return;
    }
    createSource.mutate({ type, config_json: { feeds } });
  }

  return (
    <Card className="rounded-3xl border-none shadow-panel overflow-hidden">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Radar className="h-5 w-5" />
          </div>
          {t("app:settings.sources.title")}
        </CardTitle>
        <CardDescription className="text-sm font-medium">
          {t("app:settings.sources.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6 p-8 pt-4">
        <div className="flex flex-col gap-4">
          <div className="space-y-2">
            <Label className="text-xs font-bold uppercase tracking-wider text-muted-foreground/80">
              {t("app:settings.sources.type")}
            </Label>
            <Select value={type} onValueChange={(value) => setType(value as SourceType)}>
              <SelectTrigger className="h-11 rounded-2xl border-none bg-muted/30 shadow-sm ring-1 ring-black/5">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                {SOURCE_TYPES.map((option) => (
                  <SelectItem key={option.value} value={option.value} className="rounded-xl">
                    {t(option.labelKey)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {type === "rss" ? (
            <div className="space-y-2">
              <Label htmlFor="feed-urls" className="text-xs font-bold uppercase tracking-wider text-muted-foreground/80">
                {t("app:settings.sources.feedUrls")}
              </Label>
              <Input
                id="feed-urls"
                value={feedUrls}
                onChange={(event) => setFeedUrls(event.target.value)}
                placeholder="https://example.com/rss, https://news.example.com/feed"
                className="h-11 rounded-2xl border-none bg-muted/30 p-4 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary"
              />
            </div>
          ) : null}
          <Button
            type="button"
            disabled={createSource.isPending}
            onClick={addSource}
            className="h-11 gap-2 rounded-2xl font-bold shadow-md transition-all hover:scale-[1.02]"
          >
            <Plus className="h-4 w-4" /> {t("app:settings.sources.addSource")}
          </Button>
        </div>

        <Separator className="bg-black/5" />

        {sources.isPending ? (
          <div className="space-y-3">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-16 w-full rounded-2xl" />
            ))}
          </div>
        ) : sources.isError ? (
          <Alert variant="destructive" className="rounded-2xl border-none shadow-sm">
            <AlertTitle>{t("app:settings.sources.loadError")}</AlertTitle>
            <AlertDescription>
              {errorMessage(sources.error, t("app:settings.sources.loadErrorBody"))}
            </AlertDescription>
          </Alert>
        ) : sourceItems.length === 0 ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-muted/50 text-muted-foreground/40">
              <Radar className="h-6 w-6" />
            </div>
            <p className="text-sm font-medium text-muted-foreground">
              {t("app:settings.sources.empty")}
            </p>
          </div>
        ) : (
          <ul className="space-y-3">
            {sourceItems.map((source) => (
              <li
                key={source.id}
                className="group flex flex-col gap-4 rounded-2xl bg-muted/20 p-4 transition-colors hover:bg-muted/30 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="flex min-w-0 items-center gap-4">
                  <Switch
                    checked={source.enabled}
                    className="data-[state=checked]:bg-primary"
                    aria-label={t("app:settings.sources.toggleAria", {
                      type: sourceTypeLabel(source.type),
                    })}
                    onCheckedChange={(checked) =>
                      updateSource.mutate({ id: source.id, enabled: checked })
                    }
                  />
                  <div className="min-w-0">
                    <p className="truncate text-sm font-bold text-foreground">
                      {sourceTypeLabel(source.type)}
                    </p>
                    <p className="truncate text-[11px] font-medium text-muted-foreground/70">
                      {describeSource(source)}
                    </p>
                  </div>
                </div>
                <div className="flex shrink-0 items-center justify-end gap-2">
                  {PULL_SOURCE_TYPES.includes(source.type) ? (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-9 gap-2 rounded-xl border-none bg-white px-4 font-bold shadow-sm ring-1 ring-black/5 transition-all hover:bg-muted dark:bg-zinc-800"
                      disabled={syncSource.isPending && syncSource.variables === source.id}
                      onClick={() => syncSource.mutate(source.id)}
                    >
                      <RefreshCw className={cn("h-3.5 w-3.5 text-primary", syncSource.isPending && "animate-spin")} />
                      {t("common:actions.syncNow")}
                    </Button>
                  ) : null}
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-9 w-9 rounded-xl transition-all hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-900/20"
                    aria-label={t("app:settings.sources.deleteAria", {
                      type: sourceTypeLabel(source.type),
                    })}
                    disabled={deleteSource.isPending && deleteSource.variables === source.id}
                    onClick={() => deleteSource.mutate(source.id)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ---------- Language ---------- */

function LanguageSection() {
  const { t } = useTranslation("app");

  return (
    <Card className="rounded-3xl border-none shadow-panel overflow-hidden">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="text-lg font-bold">{t("settings.language.title")}</CardTitle>
        <CardDescription className="text-sm font-medium">
          {t("settings.language.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="p-8 pt-4">
        <LanguageOptions />
      </CardContent>
    </Card>
  );
}

/* ---------- Analyzer ---------- */

function AnalyzerSection() {
  const { t } = useTranslation("app");

  return (
    <Card className="rounded-3xl border-none shadow-panel overflow-hidden">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Radar className="h-5 w-5" />
          </div>
          {t("settings.analyzer.title")}
          <Badge className="ml-2 rounded-lg bg-primary/10 px-2 py-0.5 font-mono text-[9px] font-bold text-primary">
            {t("settings.analyzer.tag")}
          </Badge>
        </CardTitle>
        <CardDescription className="text-sm font-medium">
          {t("settings.analyzer.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 p-8 pt-4 text-sm font-medium leading-relaxed text-muted-foreground/80">
        <Trans
          ns="app"
          i18nKey="settings.analyzer.body1"
          components={{ bold: <span className="font-bold text-foreground" /> }}
        />
        <Trans
          ns="app"
          i18nKey="settings.analyzer.body2"
          components={{
            code: (
              <code className="rounded-lg bg-muted px-1.5 py-0.5 font-mono text-[11px] font-bold text-foreground" />
            ),
          }}
        />
      </CardContent>
    </Card>
  );
}

/* ---------- Alert thresholds ---------- */

function ThresholdsSection() {
  const { t } = useTranslation("app");

  const rows = [
    { labelKey: "settings.thresholds.spikeMultiplier", valueKey: "settings.thresholds.spikeValue" },
    { labelKey: "settings.thresholds.alertCooldown", valueKey: "settings.thresholds.cooldownValue" },
    {
      labelKey: "settings.thresholds.priorityWeights",
      valueKey: "settings.thresholds.weightsValue",
    },
  ] as const;

  return (
    <Card className="rounded-3xl border-none shadow-panel overflow-hidden">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Gauge className="h-5 w-5" />
          </div>
          {t("settings.thresholds.title")}
        </CardTitle>
        <CardDescription className="text-sm font-medium">
          {t("settings.thresholds.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2 p-8 pt-4">
        {rows.map((row) => (
          <div
            key={row.labelKey}
            className="flex items-center justify-between gap-4 rounded-2xl bg-muted/20 px-5 py-3 transition-colors hover:bg-muted/30"
          >
            <span className="text-sm font-bold text-muted-foreground/70">{t(row.labelKey)}</span>
            <span className="text-numeric text-sm font-black text-foreground">
              {t(row.valueKey)}
            </span>
          </div>
        ))}
        <p className="px-2 pt-3 text-[11px] font-bold uppercase tracking-wider text-muted-foreground/50">
          {t("settings.thresholds.readOnly")}
        </p>
      </CardContent>
    </Card>
  );
}

/* ---------- Account ---------- */

function AccountSection() {
  const { t } = useTranslation(["app", "common"]);
  const { signOut } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const changePassword = useMutation({
    mutationFn: () => api.changePassword({ current_password: current, new_password: next }),
    onSuccess: () => {
      setCurrent("");
      setNext("");
      setConfirm("");
      toast.success(t("app:settings.account.password.success"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.account.password.failed"))),
  });

  const deleteAccount = useMutation({
    mutationFn: () => api.deleteAccount(),
    onSuccess: () => {
      toast.success(t("app:settings.account.delete.success"));
      signOut();
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.account.delete.failed"))),
  });

  function onPasswordSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (next !== confirm) {
      toast.error(t("app:settings.account.password.mismatch"));
      return;
    }
    changePassword.mutate();
  }

  const inputClass =
    "h-11 rounded-2xl border-none bg-muted/20 p-4 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary/30";

  return (
    <Card className="rounded-3xl border-none shadow-panel overflow-hidden">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <KeyRound className="h-5 w-5" />
          </div>
          {t("app:settings.account.title")}
        </CardTitle>
        <CardDescription className="text-sm font-medium">
          {t("app:settings.account.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-8 p-8 pt-4">
        <form onSubmit={onPasswordSubmit} className="space-y-4">
          <div>
            <p className="text-sm font-bold text-foreground">
              {t("app:settings.account.password.title")}
            </p>
            <p className="text-xs font-medium text-muted-foreground">
              {t("app:settings.account.password.subtitle")}
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="account-current" className="text-xs font-bold uppercase tracking-wider text-muted-foreground/80">
              {t("app:settings.account.password.current")}
            </Label>
            <Input
              id="account-current"
              type="password"
              required
              autoComplete="current-password"
              className={inputClass}
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="account-new" className="text-xs font-bold uppercase tracking-wider text-muted-foreground/80">
              {t("app:settings.account.password.new")}
            </Label>
            <Input
              id="account-new"
              type="password"
              required
              autoComplete="new-password"
              className={inputClass}
              value={next}
              onChange={(event) => setNext(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="account-confirm" className="text-xs font-bold uppercase tracking-wider text-muted-foreground/80">
              {t("app:settings.account.password.confirm")}
            </Label>
            <Input
              id="account-confirm"
              type="password"
              required
              autoComplete="new-password"
              className={inputClass}
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
            />
          </div>
          <Button
            type="submit"
            disabled={changePassword.isPending}
            className="h-11 gap-2 rounded-2xl font-bold shadow-md transition-all hover:scale-[1.02]"
          >
            {t("app:settings.account.password.submit")}
          </Button>
        </form>

        <Separator className="bg-black/5" />

        <div className="space-y-4">
          <div>
            <p className="text-sm font-bold text-foreground">
              {t("app:settings.account.delete.title")}
            </p>
            <p className="text-xs font-medium text-muted-foreground">
              {t("app:settings.account.delete.subtitle")}
            </p>
          </div>
          {confirmingDelete ? (
            <div className="space-y-3 rounded-2xl border border-red-200 bg-red-50 p-4 dark:border-red-900/40 dark:bg-red-900/10">
              <p className="text-sm font-bold text-red-700 dark:text-red-400">
                {t("app:settings.account.delete.confirmTitle")}
              </p>
              <p className="text-xs font-medium text-red-600/80 dark:text-red-400/70">
                {t("app:settings.account.delete.confirmBody")}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="destructive"
                  className="h-10 rounded-2xl font-bold"
                  disabled={deleteAccount.isPending}
                  onClick={() => deleteAccount.mutate()}
                >
                  {t("app:settings.account.delete.confirm")}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="h-10 rounded-2xl font-bold"
                  onClick={() => setConfirmingDelete(false)}
                >
                  {t("common:actions.cancel")}
                </Button>
              </div>
            </div>
          ) : (
            <Button
              type="button"
              variant="outline"
              className="h-11 gap-2 rounded-2xl border-red-200 font-bold text-red-600 transition-all hover:bg-red-50 dark:border-red-900/40 dark:hover:bg-red-900/20"
              onClick={() => setConfirmingDelete(true)}
            >
              <Trash2 className="h-4 w-4" /> {t("app:settings.account.delete.button")}
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

