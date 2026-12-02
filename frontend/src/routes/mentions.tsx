import { createFileRoute } from "@tanstack/react-router";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Copy,
  ExternalLink,
  HeartHandshake,
  ImagePlus,
  Inbox,
  RefreshCw,
  Search,
  Send,
  Sparkles,
} from "lucide-react";
import { useTranslation } from "react-i18next";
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
import {
  ApiError,
  api,
  describeError,
  type Mention,
  type ScreenshotUploadResult,
  type SentimentLabel,
} from "@/lib/api";
import {
  MENTION_LANGUAGE_KEYS,
  PRIORITY_KEYS,
  SENTIMENT_KEYS,
  SOURCE_KEYS,
  topicKey,
} from "@/lib/enums";
import { SENTIMENT_COLORS, relativeTime } from "@/lib/format";
import { formatNumber } from "@/i18n/format";
import { cn } from "@/lib/utils";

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

/** Quick review views shown as tabs above the filters. */
type ReviewView = "all" | "negative" | "unreplied" | "spam";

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

/** Editable AI reply box for a single mention — draft, regenerate, copy and send. */
function ReplyPanel({ mention, autoWinback }: { mention: Mention; autoWinback: boolean }) {
  const { t } = useTranslation(["app", "common"]);
  const queryClient = useQueryClient();
  const [text, setText] = useState(mention.reply_text ?? "");
  const [engine, setEngine] = useState<string | null>(null);
  const autoRan = useRef(false);

  const draft = useMutation({
    mutationFn: (winback: boolean) => api.draftReply({ mention_id: mention.id, winback }),
    onSuccess: (result) => {
      setText(result.text);
      setEngine(result.generated_by);
    },
    onError: (error) => toast.error(t("app:mentions.toasts.draftFailed"), { description: describeError(error) }),
  });

  const send = useMutation({
    mutationFn: () => api.sendReply({ mention_id: mention.id, text: text.trim() }),
    onSuccess: () => {
      toast.success(t("app:mentions.toasts.replySent"), {
        description: t("app:mentions.toasts.replySentBody"),
      });
      void queryClient.invalidateQueries({ queryKey: ["mentions"] });
      void queryClient.invalidateQueries({ queryKey: ["weekly-summary"] });
    },
    onError: (error) => toast.error(t("app:mentions.toasts.replyFailed"), { description: describeError(error) }),
  });

  useEffect(() => {
    if (autoRan.current) return;
    autoRan.current = true;
    if (autoWinback && !mention.reply_text) draft.mutate(true);
  }, [autoWinback, mention.reply_text, draft]);

  async function copyReply() {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(t("app:mentions.toasts.copied"));
    } catch {
      toast.error(t("app:mentions.toasts.copyFailed"));
    }
  }

  return (
    <div className="space-y-3 rounded-2xl border border-border/50 bg-background p-4">
      <Textarea
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder={t("app:mentions.reply.placeholder")}
        rows={3}
        className="rounded-2xl border-border/50 focus:ring-primary/20"
      />
      {engine ? (
        <p className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground/40">
          {t("app:mentions.reply.engine", { engine })}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          onClick={() => send.mutate()}
          disabled={send.isPending || text.trim().length === 0}
          className="h-9 gap-1.5 rounded-xl px-4 font-bold shadow-md shadow-primary/20"
        >
          <Send className="h-3.5 w-3.5" /> {t("common:actions.send")}
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={copyReply}
          disabled={text.trim().length === 0}
          className="h-9 gap-1.5 rounded-xl border-border/50 bg-background px-4 font-bold"
        >
          <Copy className="h-3.5 w-3.5" /> {t("common:actions.copy")}
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() => draft.mutate(false)}
          disabled={draft.isPending}
          className="h-9 gap-1.5 rounded-xl border-border/50 bg-background px-4 font-bold"
        >
          <RefreshCw className={cn("h-3.5 w-3.5", draft.isPending && "animate-spin")} />
          {t("common:actions.regenerate")}
        </Button>
      </div>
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
  const [negative, setNegative] = useState(false);
  const [unreplied, setUnreplied] = useState(false);
  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");

  const [text, setText] = useState("");
  const [author, setAuthor] = useState("");
  const [followers, setFollowers] = useState("");

  const [files, setFiles] = useState<File[]>([]);
  const [dragActive, setDragActive] = useState(false);
  const [uploadResult, setUploadResult] = useState<ScreenshotUploadResult | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [openReply, setOpenReply] = useState<{ id: number; winback: boolean } | null>(null);

  /** The active quick-filter tab is derived from the current filters. */
  const activeView: ReviewView = unreplied
    ? "unreplied"
    : negative
      ? "negative"
      : sentiment === "spam"
        ? "spam"
        : "all";

  function changeView(view: ReviewView) {
    setNegative(view === "negative");
    setUnreplied(view === "unreplied");
    setSentiment(view === "spam" ? "spam" : "all");
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    const images = Array.from(list).filter((item) => item.type.startsWith("image/"));
    if (images.length > 0) setFiles((prev) => [...prev, ...images]);
  }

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
      negative?: boolean;
      unreplied?: boolean;
      q?: string;
      limit?: number;
    } = { limit: 100 };
    if (sentiment !== "all") next.sentiment = sentiment;
    if (topic !== "all") next.topic = topic;
    if (tier !== "all") next.tier = tier;
    if (complaintOnly) next.complaint_only = true;
    if (negative) next.negative = true;
    if (unreplied) next.unreplied = true;
    if (debouncedQ) next.q = debouncedQ;
    return next;
  }, [sentiment, topic, tier, complaintOnly, negative, unreplied, debouncedQ]);

  const mentions = useQuery({
    queryKey: ["mentions", filters],
    queryFn: () => api.mentions(filters),
  });

  function invalidateData() {
    void queryClient.invalidateQueries({ queryKey: ["mentions"] });
    void queryClient.invalidateQueries({ queryKey: ["summary"] });
    void queryClient.invalidateQueries({ queryKey: ["weekly-summary"] });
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
    mutationFn: (images: File[]) => api.uploadScreenshot(images),
    onSuccess: (result) => {
      setUploadResult(result);
      setFiles([]);
      toast.success(t("app:mentions.toasts.screenshotImported"), {
        description: t("app:mentions.toasts.screenshotImportedBody", {
          extracted: formatNumber(result.extracted),
          imported: formatNumber(result.imported),
        }),
      });
      invalidateData();
    },
    onError: (error) => {
      toast.error(t("app:mentions.toasts.screenshotFailed"), {
        description: describeError(error, t("app:mentions.toasts.screenshotFailedBody")),
      });
    },
  });

  function clearFilters() {
    setSentiment("all");
    setTopic("all");
    setTier("all");
    setComplaintOnly(false);
    setNegative(false);
    setUnreplied(false);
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
              <TabsTrigger value="screenshot" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.add.tabs.screenshot")}</TabsTrigger>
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

            <TabsContent value="screenshot" className="space-y-5 pt-6">
              <div className="space-y-2">
                <Label className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.add.screenshotLabel")}</Label>
                <div
                  onDragOver={(event) => {
                    event.preventDefault();
                    setDragActive(true);
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={(event) => {
                    event.preventDefault();
                    setDragActive(false);
                    addFiles(event.dataTransfer.files);
                  }}
                  className={cn(
                    "flex flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed p-8 text-center transition-colors",
                    dragActive ? "border-primary/50 bg-primary/5" : "border-border/50 bg-muted/10",
                  )}
                >
                  <ImagePlus className="h-7 w-7 text-muted-foreground/40" />
                  <p className="text-sm font-medium text-muted-foreground/70">{t("app:mentions.add.screenshotDrop")}</p>
                  <Button
                    type="button"
                    variant="outline"
                    className="rounded-xl border-border/50 bg-background font-bold hover:bg-muted"
                    onClick={() => fileInputRef.current?.click()}
                  >
                    {t("app:mentions.add.screenshotChoose")}
                  </Button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="image/*"
                    multiple
                    className="hidden"
                    onChange={(event) => addFiles(event.currentTarget.files)}
                  />
                </div>
                <p className="text-xs font-medium text-muted-foreground/60">{t("app:mentions.add.screenshotHint")}</p>
                {files.length > 0 ? (
                  <p className="text-xs font-bold text-muted-foreground/70">
                    {t("app:mentions.add.screenshotCount", { count: formatNumber(files.length) })}
                  </p>
                ) : null}
              </div>
              <Button
                onClick={() => upload.mutate(files)}
                disabled={files.length === 0 || upload.isPending}
                className="rounded-xl px-8 font-bold shadow-lg shadow-primary/20"
              >
                {upload.isPending
                  ? t("app:mentions.add.screenshotUploading")
                  : t("app:mentions.add.screenshotUpload")}
              </Button>
              {uploadResult && (
                <div className="rounded-xl border border-border/50 bg-muted/20 px-4 py-3 text-xs font-bold text-muted-foreground/60">
                  {t("app:mentions.add.screenshotResult", {
                    extracted: formatNumber(uploadResult.extracted),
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
        <CardContent className="space-y-6 p-6">
          <Tabs value={activeView} onValueChange={(value) => changeView(value as ReviewView)}>
            <TabsList className="bg-muted/40 p-1 rounded-2xl h-11">
              <TabsTrigger value="all" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.filters.tabs.all")}</TabsTrigger>
              <TabsTrigger value="negative" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.filters.tabs.negative")}</TabsTrigger>
              <TabsTrigger value="unreplied" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.filters.tabs.unreplied")}</TabsTrigger>
              <TabsTrigger value="spam" className="rounded-xl px-6 data-[state=active]:shadow-sm">{t("app:mentions.filters.tabs.spam")}</TabsTrigger>
            </TabsList>
          </Tabs>

          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-5 items-end">
            <div className="space-y-2">
              <Label className="font-bold text-xs uppercase tracking-wider text-muted-foreground/60">{t("app:mentions.filters.sentiment")}</Label>
              <Select
                value={sentiment}
                onValueChange={(value) => {
                  setSentiment(value);
                  setNegative(false);
                  setUnreplied(false);
                }}
              >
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
                    <TableHead className="font-bold text-xs uppercase tracking-wider">{t("app:mentions.reply.title")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {mentions.data.map((mention) => {
                    const isNegative =
                      mention.sentiment_label === "negative" ||
                      mention.sentiment_label === "strongly_negative";
                    const isOpen = openReply?.id === mention.id;
                    return (
                      <Fragment key={mention.id}>
                        <TableRow className="border-border/50 hover:bg-muted/20">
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
                                <button
                                  type="button"
                                  onClick={() => setTopic(mention.topic!)}
                                  className="transition-transform hover:scale-105"
                                >
                                  <Badge variant="outline" className="rounded-lg border-border/50 bg-background font-bold text-[10px] uppercase tracking-wider hover:border-primary/40 hover:text-primary">
                                    {topicLabel(mention.topic)}
                                  </Badge>
                                </button>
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
                          <TableCell className="align-top py-4">
                            <div className="flex flex-col items-start gap-2">
                              {mention.reply_text ? (
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <Badge variant="secondary" className="rounded-lg font-bold">{t("app:mentions.reply.replied")}</Badge>
                                  {mention.reply_auto ? (
                                    <Badge
                                      variant="outline"
                                      className="gap-1 rounded-lg border-none bg-primary/10 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-primary shadow-none"
                                    >
                                      <Sparkles className="h-3 w-3" />
                                      {t("app:mentions.reply.autoReplied")}
                                    </Badge>
                                  ) : null}
                                </div>
                              ) : (
                                <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground/40">{t("app:mentions.reply.unreplied")}</span>
                              )}
                              <div className="flex flex-wrap items-center gap-2">
                                <Button
                                  variant="outline"
                                  size="sm"
                                  className="h-8 gap-1.5 rounded-xl border-border/50 bg-background px-3 text-xs font-bold hover:bg-muted"
                                  aria-expanded={isOpen}
                                  onClick={() => setOpenReply(isOpen ? null : { id: mention.id, winback: false })}
                                >
                                  <Sparkles className="h-3.5 w-3.5 text-primary" /> {t("app:mentions.reply.title")}
                                </Button>
                                {isNegative ? (
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    className="h-8 gap-1.5 rounded-xl px-3 text-xs font-bold text-primary hover:bg-primary/10"
                                    onClick={() => setOpenReply({ id: mention.id, winback: true })}
                                  >
                                    <HeartHandshake className="h-3.5 w-3.5" /> {t("app:mentions.reply.winback")}
                                  </Button>
                                ) : null}
                              </div>
                            </div>
                          </TableCell>
                        </TableRow>
                        {isOpen ? (
                          <TableRow className="border-border/50 hover:bg-transparent">
                            <TableCell colSpan={8} className="bg-muted/10 p-4">
                              <ReplyPanel
                                key={`${mention.id}-${openReply?.winback ? "winback" : "draft"}`}
                                mention={mention}
                                autoWinback={openReply?.winback ?? false}
                              />
                            </TableCell>
                          </TableRow>
                        ) : null}
                      </Fragment>
                    );
                  })}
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
