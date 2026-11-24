import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, Inbox, Search } from "lucide-react";
import { Trans, useTranslation } from "react-i18next";
import { toast } from "sonner";

import { AppShell } from "@/components/AppShell";
import { PriorityBadge } from "@/components/PriorityBadge";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api, describeError, type CsvUploadResult, type SentimentLabel } from "@/lib/api";
import {
  MENTION_LANGUAGE_KEYS,
  PRIORITY_KEYS,
  SENTIMENT_KEYS,
  SOURCE_KEYS,
  topicKey,
} from "@/lib/enums";
import { SENTIMENT_COLORS, relativeTime } from "@/lib/format";
import { formatNumber } from "@/i18n/format";

export const Route = createFileRoute("/mentions")({
  head: () => ({ meta: [{ title: "Mentions — SentrioPulse" }] }),
  component: MentionsPage,
});

/** Backend topic values offered in the filter. Sent to the API unchanged. */
const TOPICS = [
  "Billing/Payment",
  "Product Quality",
  "Customer Service",
  "Delivery/Shipping",
  "Website/App Bug",
  "Price",
  "Staff Behavior",
  "Other",
] as const;

/** Filter order for sentiment and priority. */
const SENTIMENT_FILTERS = ["positive", "neutral", "negative", "strongly_negative"] as const;
const PRIORITY_FILTERS = ["Low", "Medium", "High", "Critical"] as const;

function parseFollowers(raw: string): number {
  const parsed = Number.parseInt(raw, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

function SentimentChip({ label }: { label: SentimentLabel | null }) {
  const { t } = useTranslation("common");
  const color = label ? SENTIMENT_COLORS[label] : "var(--muted-foreground)";
  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap text-xs font-medium"
      style={{ color }}
    >
      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
      {label ? t(SENTIMENT_KEYS[label]) : t("labels.unscored")}
    </span>
  );
}

function ErrorNote({ title, description }: { title: string; description: string }) {
  return (
    <Alert variant="destructive" className="rounded-2xl border-none shadow-sm">
      <AlertTriangle className="h-4 w-4" />
      <AlertTitle className="font-bold">{title}</AlertTitle>
      <AlertDescription className="font-medium">{description}</AlertDescription>
    </Alert>
  );
}

function EmptyNote({ onReset }: { onReset: () => void }) {
  const { t } = useTranslation(["app", "common"]);

  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-border/50 py-16 text-center bg-muted/20">
      <Inbox className="h-8 w-8 text-muted-foreground/40" />
      <p className="text-sm font-medium text-muted-foreground">{t("app:mentions.empty")}</p>
      <Button variant="outline" size="sm" className="rounded-xl border-border/50 bg-background hover:bg-muted" onClick={onReset}>
        {t("common:actions.clearFilters")}
      </Button>
    </div>
  );
}

function MentionsPage() {
  const { t } = useTranslation(["app", "common"]);
  const queryClient = useQueryClient();

  const [sentiment, setSentiment] = useState("all");
  const [topic, setTopic] = useState("all");
  const [tier, setTier] = useState("all");
  const [complaintOnly, setComplaintOnly] = useState(false);
  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");

  const [text, setText] = useState("");
  const [author, setAuthor] = useState("");
  const [followers, setFollowers] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploadResult, setUploadResult] = useState<CsvUploadResult | null>(null);

  /** API values are shown through their translated labels. */
  const topicLabel = (value: string): string => {
    const key = topicKey(value);
    return key ? t(`common:${key}`) : value;
  };

  const sourceLabel = (value: string): string => {
    const key = SOURCE_KEYS[value as keyof typeof SOURCE_KEYS];
    return key ? t(`common:${key}`) : value;
  };

  const languageLabel = (value: string): string => {
    const key = MENTION_LANGUAGE_KEYS[value as keyof typeof MENTION_LANGUAGE_KEYS];
    return key ? t(`common:${key}`) : value;
  };

  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedQ(q.trim()), 300);
    return () => window.clearTimeout(id);
  }, [q]);

  const filters = useMemo(() => {
    const next: {
      sentiment?: string;
      topic?: string;
      tier?: string;
      complaint_only?: boolean;
      q?: string;
      limit?: number;
    } = { limit: 100 };
    if (sentiment !== "all") next.sentiment = sentiment;
    if (topic !== "all") next.topic = topic;
    if (tier !== "all") next.tier = tier;
    if (complaintOnly) next.complaint_only = true;
    if (debouncedQ) next.q = debouncedQ;
    return next;
  }, [sentiment, topic, tier, complaintOnly, debouncedQ]);

  const mentions = useQuery({
    queryKey: ["mentions", filters],
    queryFn: () => api.mentions(filters),
  });

  function invalidateData() {
    void queryClient.invalidateQueries({ queryKey: ["mentions"] });
    void queryClient.invalidateQueries({ queryKey: ["summary"] });
  }

  const addMention = useMutation({
    mutationFn: () =>
      api.addMention({
        text: text.trim(),
        author: author.trim() ? author.trim() : null,
        author_followers: parseFollowers(followers),
      }),
    onSuccess: () => {
      toast.success(t("app:mentions.toasts.added"), {
        description: t("app:mentions.toasts.addedBody"),
      });
      setText("");
      setAuthor("");
      setFollowers("");
      invalidateData();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        toast.error(t("app:mentions.toasts.duplicate"), {
          description: t("app:mentions.toasts.duplicateBody"),
        });
      } else {
        toast.error(t("app:mentions.toasts.addFailed"), {
          description: error instanceof Error ? error.message : t("app:mentions.toasts.addFailedBody"),
        });
      }
    },
  });

  const upload = useMutation({
    mutationFn: (csv: File) => api.uploadCsv(csv),
    onSuccess: (result) => {
      setUploadResult(result);
      setFile(null);
      toast.success(t("app:mentions.toasts.csvImported"), {
        description: t("app:mentions.toasts.csvImportedBody", {
          imported: formatNumber(result.imported),
          skipped: formatNumber(result.skipped),
        }),
      });
      invalidateData();
    },
    onError: (error) => {
      toast.error(t("app:mentions.toasts.csvFailed"), {
        description: error instanceof Error ? error.message : t("app:mentions.toasts.csvFailedBody"),
      });
    },
  });

  function clearFilters() {
    setSentiment("all");
    setTopic("all");
    setTier("all");
    setComplaintOnly(false);
    setQ("");
    setDebouncedQ("");
  }

  return (
    <AppShell>
    <div className="space-y-8">
      <div className="flex flex-col gap-1">
        <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
          {t("app:mentions.title")}
        </h1>
        <p className="text-base text-muted-foreground/70 font-medium">{t("app:mentions.subtitle")}</p>
      </div>

      <Card className="border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
        <CardHeader>
          <CardTitle className="text-xl font-bold">{t("app:mentions.add.title")}</CardTitle>
          <CardDescription className="text-xs font-semibold text-muted-foreground/50 uppercase tracking-wider">{t("app:mentions.add.subtitle")}</CardDescription>
        </CardHeader>
        <CardContent>
          <Tabs defaultValue="paste">
            <TabsList className="bg-muted/40 p-1 rounded-2xl h-11">
              <TabsTrigger value="paste" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.add.tabs.paste")}</TabsTrigger>
              <TabsTrigger value="csv" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.add.tabs.csv")}</TabsTrigger>
            </TabsList>

            <TabsContent value="paste" className="space-y-5 pt-6">
              <div className="space-y-2">
                <Label htmlFor="mention-text" className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.add.textLabel")}</Label>
                <Textarea
                  id="mention-text"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={t("app:mentions.add.textPlaceholder")}
                  rows={4}
                  className="rounded-2xl border-border/50 focus:ring-primary/20"
                />
              </div>
              <div className="grid gap-5 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="mention-author" className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.add.authorLabel")}</Label>
                  <Input
                    id="mention-author"
                    value={author}
                    onChange={(e) => setAuthor(e.target.value)}
                    placeholder={t("app:mentions.add.authorPlaceholder")}
                    className="rounded-xl h-11 border-border/50"
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="mention-followers" className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.add.followersLabel")}</Label>
                  <Input
                    id="mention-followers"
                    type="number"
                    min={0}
                    value={followers}
                    onChange={(e) => setFollowers(e.target.value)}
                    placeholder="0"
                    className="rounded-xl h-11 border-border/50"
                  />
                </div>
              </div>
              <Button
                onClick={() => addMention.mutate()}
                disabled={addMention.isPending || text.trim().length === 0}
                className="rounded-xl px-8 font-bold shadow-lg shadow-primary/20"
              >
                {addMention.isPending
                  ? t("app:mentions.add.submitting")
                  : t("app:mentions.add.submit")}
              </Button>
            </TabsContent>

            <TabsContent value="csv" className="space-y-5 pt-6">
              <div className="space-y-2">
                <Label htmlFor="csv-file" className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.add.csvLabel")}</Label>
                <Input
                  id="csv-file"
                  type="file"
                  accept=".csv"
                  onChange={(e) => setFile(e.currentTarget.files?.[0] ?? null)}
                  className="rounded-xl h-11 border-border/50 file:mr-4 file:py-0 file:px-4 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-primary/10 file:text-primary hover:file:bg-primary/20"
                />
                <p className="text-xs font-medium text-muted-foreground/60">
                  <Trans
                    ns="app"
                    i18nKey="mentions.add.csvHint"
                    components={{ code: <code className="font-mono bg-muted px-1 py-0.5 rounded" /> }}
                  />
                </p>
              </div>
              <Button
                onClick={() => {
                  if (file) upload.mutate(file);
                }}
                disabled={!file || upload.isPending}
                className="rounded-xl px-8 font-bold shadow-lg shadow-primary/20"
              >
                {upload.isPending
                  ? t("app:mentions.add.uploading")
                  : t("app:mentions.add.upload")}
              </Button>
              {uploadResult && (
                <div className="rounded-xl border border-border/50 bg-muted/20 px-4 py-3 text-xs font-bold text-muted-foreground/60">
                  {t("app:mentions.add.importResult", {
                    imported: formatNumber(uploadResult.imported),
                    skipped: formatNumber(uploadResult.skipped),
                  })}
                </div>
              )}
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>

      <Card className="border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
        <CardContent className="grid gap-6 p-6 sm:grid-cols-2 lg:grid-cols-5 items-end">
          <div className="space-y-2">
            <Label className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.filters.sentiment")}</Label>
            <Select value={sentiment} onValueChange={setSentiment}>
              <SelectTrigger className="rounded-xl h-11 border-border/50">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="rounded-xl">
                <SelectItem value="all">{t("app:mentions.filters.allSentiments")}</SelectItem>
                {SENTIMENT_FILTERS.map((value) => (
                  <SelectItem key={value} value={value}>
                    {t(`common:${SENTIMENT_KEYS[value]}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.filters.topic")}</Label>
            <Select value={topic} onValueChange={setTopic}>
              <SelectTrigger className="rounded-xl h-11 border-border/50">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="rounded-xl">
                <SelectItem value="all">{t("app:mentions.filters.allTopics")}</SelectItem>
                {TOPICS.map((item) => (
                  <SelectItem key={item} value={item}>
                    {topicLabel(item)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.filters.priority")}</Label>
            <Select value={tier} onValueChange={setTier}>
              <SelectTrigger className="rounded-xl h-11 border-border/50">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="rounded-xl">
                <SelectItem value="all">{t("app:mentions.filters.allPriorities")}</SelectItem>
                {PRIORITY_FILTERS.map((value) => (
                  <SelectItem key={value} value={value}>
                    {t(`common:${PRIORITY_KEYS[value]}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-3">
            <Label className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.filters.complaintsOnly")}</Label>
            <div className="flex h-11 items-center">
              <Switch checked={complaintOnly} onCheckedChange={setComplaintOnly} />
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor="mention-search" className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.filters.search")}</Label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground/40" />
              <Input
                id="mention-search"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder={t("app:mentions.filters.searchPlaceholder")}
                className="pl-10 rounded-xl h-11 border-border/50"
              />
            </div>
          </div>
        </CardContent>
      </Card>

      <Card className="border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
        <CardHeader>
          <CardTitle className="text-xl font-bold">{t("app:mentions.feed.title")}</CardTitle>
          <CardDescription className="text-xs font-semibold text-muted-foreground/50 uppercase tracking-wider">
            {mentions.data
              ? t("app:mentions.feed.shown", { count: mentions.data.length })
              : t("app:mentions.feed.subtitle")}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {mentions.isLoading ? (
            <div className="space-y-4">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full rounded-2xl" />
              ))}
            </div>
          ) : mentions.isError ? (
            <ErrorNote
              title={t("app:mentions.errors.loadTitle")}
              description={describeError(mentions.error, t("app:mentions.errors.loadBody"))}
            />
          ) : mentions.data && mentions.data.length > 0 ? (
            <div className="overflow-x-auto -mx-6 px-6">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent border-border/50">
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.mention")}</TableHead>
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.author")}</TableHead>
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.source")}</TableHead>
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.when")}</TableHead>
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.sentiment")}</TableHead>
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.flags")}</TableHead>
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.table.priority")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {mentions.data.map((mention) => (
                    <TableRow key={mention.id} className="border-border/50 hover:bg-muted/20">
                      <TableCell className="max-w-[360px] align-top py-4">
                        <p className="line-clamp-2 text-sm font-medium text-foreground">{mention.text}</p>
                        {mention.url ? (
                          <a
                            href={mention.url}
                            target="_blank"
                            rel="noreferrer"
                            className="mt-2 inline-flex items-center gap-1.5 text-xs font-bold text-primary hover:underline"
                          >
                            <ExternalLink className="h-3 w-3" /> {t("app:mentions.table.openSource")}
                          </a>
                        ) : null}
                      </TableCell>
                      <TableCell className="whitespace-nowrap align-top text-xs font-bold text-muted-foreground/70 py-4">
                        {mention.author ?? "—"}
                      </TableCell>
                      <TableCell className="whitespace-nowrap align-top text-xs font-bold text-muted-foreground/70 py-4">
                        <span className="uppercase tracking-wider">{sourceLabel(mention.source)}</span>
                        <span className="ml-1 opacity-60">· {languageLabel(mention.language)}</span>
                      </TableCell>
                      <TableCell className="whitespace-nowrap align-top text-xs font-bold text-muted-foreground/70 py-4">
                        {relativeTime(mention.created_at)}
                      </TableCell>
                      <TableCell className="align-top py-4">
                        <SentimentChip label={mention.sentiment_label} />
                      </TableCell>
                      <TableCell className="align-top py-4">
                        <div className="flex flex-wrap items-center gap-2">
                          {mention.is_complaint ? (
                            <Badge variant="destructive" className="rounded-lg shadow-sm">{t("app:mentions.complaintBadge")}</Badge>
                          ) : null}
                          {mention.topic ? (
                            <Badge variant="outline" className="rounded-lg border-border/50 bg-background font-bold text-[10px] uppercase tracking-wider">{topicLabel(mention.topic)}</Badge>
                          ) : null}
                        </div>
                      </TableCell>
                      <TableCell className="whitespace-nowrap align-top py-4">
                        {mention.priority_tier ? (
                          <PriorityBadge tier={mention.priority_tier} className="shadow-sm" />
                        ) : (
                          <span className="text-xs font-bold text-muted-foreground/40">—</span>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : (
            <EmptyNote onReset={clearFilters} />
          )}
        </CardContent>
      </Card>
    </div>
    </AppShell>
  );
}
