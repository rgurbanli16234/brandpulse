import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Loader2, Sparkles } from "lucide-react";
import { useTranslation } from "react-i18next";

import { ApiError, api, type AnalyzeResult, type SentimentLabel } from "@/lib/api";
import { MENTION_LANGUAGE_KEYS, SENTIMENT_KEYS, topicKey } from "@/lib/enums";
import { formatDecimal } from "@/i18n/format";
import { AppShell } from "@/components/AppShell";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Separator } from "@/components/ui/separator";

export const Route = createFileRoute("/playground")({
  head: () => ({ meta: [{ title: "Analyze Playground — SentrioPulse" }] }),
  component: PlaygroundPage,
});

/** Sample texts stay in the language they were written in. */
const EXAMPLES = [
  "They double charged my card and support refuses to refund my money. Terrible service!",
  "The store was busy today but the staff was friendly.",
  "Tətbiq yenə işləmir, sifariş səhifəsi açılmır.",
  "Ужасно! Заказ не пришёл, деньги не вернули.",
];

const SENTIMENT_TONE: Record<SentimentLabel, string> = {
  positive: "text-risk-low",
  neutral: "text-muted-foreground",
  negative: "text-risk-high",
  strongly_negative: "text-risk-critical",
  spam: "text-muted-foreground",
};

function PlaygroundPage() {
  const { t } = useTranslation(["app", "common"]);
  const [text, setText] = useState("");
  const [result, setResult] = useState<AnalyzeResult | null>(null);

  const analyze = useMutation({
    mutationFn: () => api.analyze(text.trim()),
    onSuccess: (data) => setResult(data),
  });

  /** Analyser output is an API value; the UI shows the translated label. */
  const topicLabel = (value: string | null): string => {
    const key = topicKey(value);
    return key ? t(`common:${key}`) : (value ?? "");
  };

  const languageLabel = (value: string): string => {
    const key = MENTION_LANGUAGE_KEYS[value as keyof typeof MENTION_LANGUAGE_KEYS];
    return key ? t(`common:${key}`) : value;
  };

  return (
    <AppShell>
      <div className="mx-auto max-w-5xl space-y-8 pb-10">
        <header>
          <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
            {t("app:playground.title")}
          </h1>
          <p className="mt-2 text-base text-muted-foreground">{t("app:playground.subtitle")}</p>
        </header>

        <Card className="rounded-[2.5rem] border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
          <CardHeader className="p-8 pb-4">
            <CardTitle className="text-lg font-bold">{t("app:playground.card.title")}</CardTitle>
            <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
              {t("app:playground.card.subtitle")}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-6 p-8 pt-4">
            <Textarea
              value={text}
              onChange={(event) => setText(event.target.value)}
              rows={5}
              maxLength={5000}
              placeholder={t("app:playground.card.placeholder")}
              className="min-h-[160px] resize-none rounded-2xl border-none bg-muted/20 p-5 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary/30"
            />
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => setText(example)}
                  className="rounded-xl border-none bg-muted/30 px-4 py-2 text-[10px] font-bold text-muted-foreground/50 transition-all hover:bg-muted hover:text-foreground"
                >
                  {example.length > 42 ? `${example.slice(0, 42)}…` : example}
                </button>
              ))}
            </div>
            <div className="flex justify-end">
              <Button
                size="lg"
                onClick={() => analyze.mutate()}
                disabled={!text.trim() || analyze.isPending}
                className="h-12 gap-2 rounded-2xl px-8 font-bold shadow-lg shadow-primary/20 transition-all hover:scale-[1.02] active:scale-[0.98]"
              >
                {analyze.isPending ? (
                  <Loader2 className="h-5 w-5 animate-spin" />
                ) : (
                  <>
                    <Sparkles className="h-5 w-5" /> {t("app:playground.card.analyze")}
                  </>
                )}
              </Button>
            </div>
          </CardContent>
        </Card>

        {analyze.isError ? (
          <Alert variant="destructive" className="rounded-[2.5rem] border-none shadow-panel">
            <AlertDescription className="font-bold text-xs uppercase tracking-wider">
              {analyze.error instanceof ApiError ? analyze.error.message : t("app:playground.error")}
            </AlertDescription>
          </Alert>
        ) : null}

        {result ? (
          <Card className="rounded-[2.5rem] border-none shadow-panel animate-in fade-in slide-in-from-bottom-4 duration-500 bg-card/50 backdrop-blur-sm">
            <CardHeader className="p-8 pb-4">
              <CardTitle className="text-lg font-bold">{t("app:playground.result.title")}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-8 p-8 pt-4">
              <div className="grid gap-6 sm:grid-cols-2">
                <div className="rounded-2xl bg-muted/10 p-5 border border-border/10">
                  <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
                    {t("app:playground.result.sentiment")}
                  </p>
                  <div className="mt-2 flex items-baseline gap-3">
                    <p
                      className={`text-2xl font-black tracking-tight ${SENTIMENT_TONE[result.sentiment_label]}`}
                    >
                      {t(`common:${SENTIMENT_KEYS[result.sentiment_label]}`)}
                    </p>
                    <p className="text-numeric text-[10px] font-bold text-muted-foreground/30 uppercase">
                      {t("app:playground.result.score", {
                        score: formatDecimal(result.sentiment_score),
                      })}
                    </p>
                  </div>
                </div>
                <div className="rounded-2xl bg-muted/10 p-5 border border-border/10">
                  <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
                    {t("app:playground.result.complaintQuestion")}
                  </p>
                  <div className="mt-3">
                    {result.is_complaint ? (
                      <Badge className="h-8 rounded-xl bg-red-500/10 px-4 font-bold text-red-600 shadow-none border-none uppercase text-[10px] tracking-wider">
                        {t("app:playground.result.actionable")}
                      </Badge>
                    ) : (
                      <Badge className="h-8 rounded-xl bg-emerald-500/10 px-4 font-bold text-emerald-600 shadow-none border-none uppercase text-[10px] tracking-wider">
                        {t("app:playground.result.notComplaint")}
                      </Badge>
                    )}
                  </div>
                </div>
              </div>
              <Separator className="bg-border/20" />
              <div className="grid gap-6 sm:grid-cols-2">
                <div className="rounded-2xl bg-muted/5 p-4 border border-border/10">
                  <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
                    {t("app:playground.result.topic")}
                  </p>
                  <p className="mt-2 text-sm font-bold text-foreground/70">
                    {topicLabel(result.topic)}
                  </p>
                </div>
                <div className="rounded-2xl bg-muted/5 p-4 border border-border/10">
                  <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
                    {t("app:playground.result.language")}
                  </p>
                  <p className="mt-2 text-sm font-bold text-foreground/70">
                    {languageLabel(result.language)}
                  </p>
                </div>
              </div>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </AppShell>
  );
}

