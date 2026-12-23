import { createFileRoute } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import {
  ChevronDown,
  Instagram,
  KeyRound,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";

import { AppShell } from "@/components/AppShell";
import { LanguageOptions } from "@/components/LanguageSwitcher";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, type AutoReplyMode, type ReplyTone } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { AUTO_REPLY_MODE_KEYS, REPLY_TONE_KEYS } from "@/lib/enums";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/settings")({
  head: () => ({ meta: [{ title: "Settings — SentrioPulse" }] }),
  // Carries the result of the Instagram OAuth round-trip back from the backend.
  validateSearch: (
    search: Record<string, unknown>,
  ): { instagram?: "connected" | "denied" | "error" | "no_account" } => {
    const raw = search["instagram"];
    const instagram =
      raw === "connected" || raw === "denied" || raw === "error" || raw === "no_account"
        ? raw
        : undefined;
    return instagram ? { instagram } : {};
  },
  component: SettingsPage,
});

/** Reply-tone options the AI uses when drafting a reply. */
const REPLY_TONES = [
  { value: "friendly", labelKey: `common:${REPLY_TONE_KEYS.friendly}` },
  { value: "formal", labelKey: `common:${REPLY_TONE_KEYS.formal}` },
  { value: "short", labelKey: `common:${REPLY_TONE_KEYS.short}` },
] as const satisfies ReadonlyArray<{ value: ReplyTone; labelKey: string }>;

/** Reused input styling so new controls match the existing settings look. */
const INPUT_CLASS =
  "h-11 rounded-2xl border-none bg-muted/20 p-4 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary/30";

/** How Instagram comments are auto-answered during sync. */
const AUTO_REPLY_MODES = [
  { value: "manual", labelKey: `common:${AUTO_REPLY_MODE_KEYS.manual}` },
  { value: "positive", labelKey: `common:${AUTO_REPLY_MODE_KEYS.positive}` },
  { value: "auto", labelKey: `common:${AUTO_REPLY_MODE_KEYS.auto}` },
] as const satisfies ReadonlyArray<{ value: AutoReplyMode; labelKey: string }>;

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function SettingsPage() {
  const { t } = useTranslation(["app", "common"]);
  const { session } = useAuth();
  const queryClient = useQueryClient();
  const search = Route.useSearch();

  // Surface the result of the Instagram OAuth round-trip, then refresh status.
  useEffect(() => {
    const result = search.instagram;
    if (!result) return;
    if (result === "connected") {
      toast.success(t("app:settings.instagram.connectedToast"));
    } else if (result === "denied") {
      toast.error(t("app:settings.instagram.denied"));
    } else if (result === "no_account") {
      toast.error(t("app:settings.instagram.noAccount"));
    } else {
      toast.error(t("app:settings.instagram.error"));
    }
    void queryClient.invalidateQueries({ queryKey: ["instagram-status"] });
  }, [search.instagram, t, queryClient]);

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
              <BusinessProfileSection />
              <LanguageSection />
              <AccountSection />
            </div>
            <div className="space-y-8">
              <InstagramSection />
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}

/* ---------- Business profile (AI memory & reply tone) ---------- */

function BusinessProfileSection() {
  const { t } = useTranslation(["app", "common"]);
  const queryClient = useQueryClient();
  const [displayName, setDisplayName] = useState("");
  const [infoFaq, setInfoFaq] = useState("");
  const [replyStyle, setReplyStyle] = useState<ReplyTone>("friendly");
  const [autoReplyMode, setAutoReplyMode] = useState<AutoReplyMode>("manual");

  const profile = useQuery({
    queryKey: ["business-profile"],
    queryFn: () => api.businessProfile(),
  });

  // Seed the form once the profile loads (and after a successful save).
  useEffect(() => {
    if (!profile.data) return;
    setDisplayName(profile.data.display_name ?? profile.data.business_name ?? "");
    setInfoFaq(profile.data.info_faq ?? "");
    setReplyStyle(profile.data.reply_style);
    setAutoReplyMode(profile.data.auto_reply_mode);
  }, [profile.data]);

  const saveProfile = useMutation({
    mutationFn: () =>
      api.updateBusinessProfile({
        display_name: displayName.trim().length > 0 ? displayName.trim() : null,
        info_faq: infoFaq.trim().length > 0 ? infoFaq.trim() : null,
        reply_style: replyStyle,
        auto_reply_mode: autoReplyMode,
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["business-profile"] });
      toast.success(t("app:settings.profile.saved"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.profile.saveFailed"))),
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    saveProfile.mutate();
  }

  return (
    <Card className="rounded-[2.5rem] border-none shadow-panel overflow-hidden bg-card/50 backdrop-blur-sm">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Sparkles className="h-5 w-5" />
          </div>
          {t("app:settings.profile.title")}
        </CardTitle>
        <CardDescription className="text-[11px] font-bold text-muted-foreground/40 uppercase tracking-wider">
          {t("app:settings.profile.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="p-8 pt-4">
        {profile.isPending ? (
          <div className="space-y-4">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-12 w-full rounded-2xl" />
            ))}
          </div>
        ) : profile.isError ? (
          <Alert variant="destructive" className="rounded-2xl border-none shadow-sm">
            <AlertTitle>{t("app:settings.profile.loadError")}</AlertTitle>
            <AlertDescription>
              {errorMessage(profile.error, t("app:settings.profile.loadError"))}
            </AlertDescription>
          </Alert>
        ) : (
          <form onSubmit={onSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="profile-name" className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30">
                {t("app:settings.profile.name")}
              </Label>
              <Input
                id="profile-name"
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                placeholder={t("app:settings.profile.namePlaceholder")}
                className={INPUT_CLASS}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="profile-info" className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30">
                {t("app:settings.profile.info")}
              </Label>
              <Textarea
                id="profile-info"
                value={infoFaq}
                onChange={(event) => setInfoFaq(event.target.value)}
                placeholder={t("app:settings.profile.infoPlaceholder")}
                rows={4}
                className="min-h-24 rounded-2xl border-none bg-muted/20 p-4 font-medium shadow-inner ring-1 ring-black/5 focus-visible:ring-primary/30"
              />
              <p className="text-[11px] font-medium text-muted-foreground/50">
                {t("app:settings.profile.infoHint")}
              </p>
            </div>
            <div className="space-y-2">
              <Label className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30">
                {t("app:settings.profile.replyStyle")}
              </Label>
              <Select value={replyStyle} onValueChange={(value) => setReplyStyle(value as ReplyTone)}>
                <SelectTrigger className="h-11 rounded-2xl border-none bg-muted/20 shadow-sm ring-1 ring-black/5">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                  {REPLY_TONES.map((option) => (
                    <SelectItem key={option.value} value={option.value} className="rounded-xl">
                      {t(option.labelKey)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30">
                {t("app:settings.profile.autoReplyMode")}
              </Label>
              <Select
                value={autoReplyMode}
                onValueChange={(value) => setAutoReplyMode(value as AutoReplyMode)}
              >
                <SelectTrigger className="h-11 rounded-2xl border-none bg-muted/20 shadow-sm ring-1 ring-black/5">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="rounded-2xl border-none shadow-2xl ring-1 ring-black/5">
                  {AUTO_REPLY_MODES.map((option) => (
                    <SelectItem key={option.value} value={option.value} className="rounded-xl">
                      {t(option.labelKey)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-[11px] font-medium text-muted-foreground/50">
                {t("app:settings.profile.autoReplyHint")}
              </p>
            </div>
            <Button
              type="submit"
              disabled={saveProfile.isPending}
              className="h-11 gap-2 rounded-2xl font-bold shadow-md shadow-primary/20 transition-all hover:scale-[1.02]"
            >
              <Sparkles className="h-4 w-4" />
              {saveProfile.isPending ? t("app:settings.profile.saving") : t("app:settings.profile.save")}
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

/* ---------- Instagram connection ---------- */

function InstagramSection() {
  const { t } = useTranslation(["app", "common"]);
  const queryClient = useQueryClient();

  const status = useQuery({
    queryKey: ["instagram-status"],
    queryFn: () => api.instagramStatus(),
  });

  const connect = useMutation({
    mutationFn: () => api.instagramConnect(),
    onSuccess: (result) => {
      window.location.href = result.url;
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.instagram.connectFailed"))),
  });

  const sync = useMutation({
    mutationFn: () => api.instagramSync(),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: ["mentions"] });
      await queryClient.invalidateQueries({ queryKey: ["weekly-summary"] });
      toast.success(
        result.imported > 0
          ? t("app:settings.instagram.synced", { imported: result.imported })
          : t("app:settings.instagram.noNew"),
      );
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.instagram.syncFailed"))),
  });

  const disconnect = useMutation({
    mutationFn: () => api.instagramDisconnect(),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["instagram-status"] });
    },
    onError: (error) =>
      toast.error(errorMessage(error, t("app:settings.instagram.disconnectFailed"))),
  });

  const [tokenOpen, setTokenOpen] = useState(false);
  const [accessToken, setAccessToken] = useState("");

  const connectToken = useMutation({
    mutationFn: () => api.instagramConnectToken({ access_token: accessToken.trim() }),
    onSuccess: async () => {
      setAccessToken("");
      setTokenOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["instagram-status"] });
      await queryClient.invalidateQueries({ queryKey: ["business-profile"] });
      toast.success(t("app:settings.instagram.connectedToast"));
    },
    onError: (error) => toast.error(errorMessage(error, t("app:settings.instagram.tokenFailed"))),
  });

  function onTokenSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    connectToken.mutate();
  }

  // Direct (private API) connection — works for any account, no Meta App Review.
  const [sessionOpen, setSessionOpen] = useState(false);
  const [sessionMode, setSessionMode] = useState<"session" | "credentials">("session");
  const [sessionId, setSessionId] = useState("");
  const [igUsername, setIgUsername] = useState("");
  const [igPassword, setIgPassword] = useState("");
  const [verificationCode, setVerificationCode] = useState("");
  // Set when Instagram answers the login with a checkpoint: the form then prompts for
  // the 6-digit security code it just sent (like the 2FA field) instead of a password.
  const [checkpointPending, setCheckpointPending] = useState(false);

  const connectSession = useMutation({
    mutationFn: () =>
      api.instagramConnectSession(
        sessionMode === "session"
          ? { session_id: sessionId.trim() }
          : {
              username: igUsername.trim(),
              password: igPassword,
              ...(verificationCode.trim() ? { verification_code: verificationCode.trim() } : {}),
            },
      ),
    onSuccess: async () => {
      setSessionId("");
      setIgUsername("");
      setIgPassword("");
      setVerificationCode("");
      setCheckpointPending(false);
      setSessionOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["instagram-status"] });
      await queryClient.invalidateQueries({ queryKey: ["business-profile"] });
      toast.success(t("app:settings.instagram.sessionConnectedToast"));
    },
    onError: (error) => {
      // Instagram wants the 6-digit code it just sent — reveal the code field so the
      // user can enter it; every other failure still surfaces as a toast.
      if (error instanceof ApiError && error.code === "instagram_checkpoint_code_required") {
        setCheckpointPending(true);
        return;
      }
      toast.error(errorMessage(error, t("app:settings.instagram.sessionFailed")));
    },
  });

  const sessionValid =
    sessionMode === "session"
      ? sessionId.trim().length > 0
      : igUsername.trim().length > 0 && igPassword.length > 0;

  function onSessionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    connectSession.mutate();
  }

  const data = status.data;
  const connected = Boolean(data?.connected);

  return (
    <Card className="rounded-3xl border-none shadow-panel overflow-hidden">
      <CardHeader className="p-8 pb-4">
        <CardTitle className="flex items-center gap-3 text-lg font-bold">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Instagram className="h-5 w-5" />
          </div>
          {t("app:settings.instagram.title")}
        </CardTitle>
        <CardDescription className="text-sm font-medium">
          {t("app:settings.instagram.subtitle")}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 p-8 pt-4">
        {status.isPending ? (
          <Skeleton className="h-24 w-full rounded-2xl" />
        ) : status.isError ? (
          <Alert variant="destructive" className="rounded-2xl border-none shadow-sm">
            <AlertTitle>{t("app:settings.instagram.title")}</AlertTitle>
            <AlertDescription>
              {errorMessage(status.error, t("app:settings.instagram.connectFailed"))}
            </AlertDescription>
          </Alert>
        ) : !data?.configured ? (
          <Alert className="rounded-2xl border-none bg-muted/20 shadow-sm">
            <AlertDescription className="text-sm font-medium text-muted-foreground">
              {t("app:settings.instagram.notConfigured")}
            </AlertDescription>
          </Alert>
        ) : (
          <>
            <div className="flex items-center justify-between gap-4 rounded-2xl bg-muted/10 p-4 border border-border/10">
              <div className="min-w-0">
                <p className="text-[9px] font-bold uppercase tracking-widest text-muted-foreground/30">
                  {t("app:settings.instagram.title")}
                </p>
                <p className="mt-1.5 truncate text-[13px] font-bold text-foreground/70">
                  {connected && data.username
                    ? t("app:settings.instagram.connectedAs", { username: data.username })
                    : t("app:settings.instagram.notConnected")}
                </p>
              </div>
              <Badge
                variant="outline"
                className={cn(
                  "shrink-0 rounded-lg border-none px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider shadow-none",
                  connected
                    ? "bg-primary/10 text-primary"
                    : "bg-muted/50 text-muted-foreground/50",
                )}
              >
                {connected
                  ? t("app:settings.instagram.connected")
                  : t("app:settings.instagram.notConnected")}
              </Badge>
            </div>

            <div className="flex flex-wrap gap-2">
              {connected ? (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    className="h-11 gap-2 rounded-2xl border-none bg-white px-4 font-bold shadow-sm ring-1 ring-black/5 transition-all hover:bg-muted dark:bg-zinc-800"
                    disabled={sync.isPending}
                    onClick={() => sync.mutate()}
                  >
                    <RefreshCw className={cn("h-4 w-4 text-primary", sync.isPending && "animate-spin")} />
                    {sync.isPending
                      ? t("app:settings.instagram.syncing")
                      : t("app:settings.instagram.sync")}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    className="h-11 gap-2 rounded-2xl border-red-200 font-bold text-red-600 transition-all hover:bg-red-50 dark:border-red-900/40 dark:hover:bg-red-900/20"
                    disabled={disconnect.isPending}
                    onClick={() => disconnect.mutate()}
                  >
                    <Trash2 className="h-4 w-4" />
                    {t("app:settings.instagram.disconnect")}
                  </Button>
                </>
              ) : (
                <Button
                  type="button"
                  disabled={connect.isPending}
                  onClick={() => connect.mutate()}
                  className="h-11 gap-2 rounded-2xl font-bold shadow-md shadow-primary/20 transition-all hover:scale-[1.02]"
                >
                  <Instagram className="h-4 w-4" />
                  {connect.isPending
                    ? t("app:settings.instagram.connecting")
                    : t("app:settings.instagram.connect")}
                </Button>
              )}
            </div>

            <Separator className="bg-black/5" />

            <Collapsible open={tokenOpen} onOpenChange={setTokenOpen}>
              <CollapsibleTrigger className="group flex w-full items-center justify-between gap-2 text-left text-[11px] font-bold uppercase tracking-widest text-muted-foreground/40 transition-colors hover:text-muted-foreground/70">
                <span className="flex items-center gap-2">
                  <KeyRound className="h-4 w-4" />
                  {t("app:settings.instagram.tokenToggle")}
                </span>
                <ChevronDown
                  className={cn(
                    "h-4 w-4 shrink-0 transition-transform group-data-[state=open]:rotate-180",
                  )}
                />
              </CollapsibleTrigger>
              <CollapsibleContent className="space-y-3 pt-4">
                <p className="text-[11px] font-medium text-muted-foreground/50">
                  {t("app:settings.instagram.tokenHint")}
                </p>
                <form onSubmit={onTokenSubmit} className="space-y-3">
                  <div className="space-y-2">
                    <Label
                      htmlFor="instagram-token"
                      className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30"
                    >
                      {t("app:settings.instagram.tokenLabel")}
                    </Label>
                    <Input
                      id="instagram-token"
                      type="password"
                      autoComplete="off"
                      spellCheck={false}
                      value={accessToken}
                      onChange={(event) => setAccessToken(event.target.value)}
                      placeholder={t("app:settings.instagram.tokenPlaceholder")}
                      className={INPUT_CLASS}
                    />
                  </div>
                  <Button
                    type="submit"
                    variant="outline"
                    disabled={connectToken.isPending || accessToken.trim().length === 0}
                    className="h-11 gap-2 rounded-2xl border-none bg-white font-bold shadow-sm ring-1 ring-black/5 transition-all hover:bg-muted dark:bg-zinc-800"
                  >
                    <KeyRound className="h-4 w-4 text-primary" />
                    {connectToken.isPending
                      ? t("app:settings.instagram.tokenSaving")
                      : t("app:settings.instagram.tokenSave")}
                  </Button>
                </form>
              </CollapsibleContent>
            </Collapsible>
          </>
        )}

        {!status.isPending && !status.isError && (
          <>
            <Separator className="bg-black/5" />

            <Collapsible open={sessionOpen} onOpenChange={setSessionOpen}>
              <CollapsibleTrigger className="group flex w-full items-center justify-between gap-2 text-left text-[11px] font-bold uppercase tracking-widest text-muted-foreground/40 transition-colors hover:text-muted-foreground/70">
                <span className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4" />
                  {t("app:settings.instagram.sessionToggle")}
                </span>
                <ChevronDown
                  className={cn(
                    "h-4 w-4 shrink-0 transition-transform group-data-[state=open]:rotate-180",
                  )}
                />
              </CollapsibleTrigger>
              <CollapsibleContent className="space-y-4 pt-4">
                <p className="text-[11px] font-medium text-muted-foreground/50">
                  {t("app:settings.instagram.sessionHint")}
                </p>
                <form onSubmit={onSessionSubmit} className="space-y-4">
                  <Tabs
                    value={sessionMode}
                    onValueChange={(value) => {
                      setSessionMode(value as "session" | "credentials");
                      setCheckpointPending(false);
                    }}
                  >
                    <TabsList className="grid w-full grid-cols-2 rounded-2xl bg-muted/20 p-1">
                      <TabsTrigger
                        value="session"
                        className="gap-2 rounded-xl text-[11px] font-bold"
                      >
                        {t("app:settings.instagram.sessionTabSession")}
                        <Badge
                          variant="outline"
                          className="rounded-md border-none bg-primary/10 px-1.5 py-0 text-[9px] font-bold uppercase tracking-wider text-primary shadow-none"
                        >
                          {t("app:settings.instagram.sessionRecommended")}
                        </Badge>
                      </TabsTrigger>
                      <TabsTrigger
                        value="credentials"
                        className="rounded-xl text-[11px] font-bold"
                      >
                        {t("app:settings.instagram.sessionTabCredentials")}
                      </TabsTrigger>
                    </TabsList>

                    <TabsContent value="session" className="mt-4 space-y-2">
                      <Label
                        htmlFor="instagram-session-id"
                        className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30"
                      >
                        {t("app:settings.instagram.sessionIdLabel")}
                      </Label>
                      <Input
                        id="instagram-session-id"
                        type="password"
                        autoComplete="off"
                        spellCheck={false}
                        value={sessionId}
                        onChange={(event) => setSessionId(event.target.value)}
                        placeholder={t("app:settings.instagram.sessionIdPlaceholder")}
                        className={INPUT_CLASS}
                      />
                      <p className="text-[10px] font-medium text-muted-foreground/40">
                        {t("app:settings.instagram.sessionIdHelp")}
                      </p>
                    </TabsContent>

                    <TabsContent value="credentials" className="mt-4 space-y-3">
                      <div className="space-y-2">
                        <Label
                          htmlFor="instagram-username"
                          className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30"
                        >
                          {t("app:settings.instagram.usernameLabel")}
                        </Label>
                        <Input
                          id="instagram-username"
                          autoComplete="off"
                          spellCheck={false}
                          value={igUsername}
                          onChange={(event) => {
                            setIgUsername(event.target.value);
                            setCheckpointPending(false);
                          }}
                          placeholder={t("app:settings.instagram.usernamePlaceholder")}
                          className={INPUT_CLASS}
                        />
                      </div>
                      <div className="space-y-2">
                        <Label
                          htmlFor="instagram-password"
                          className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30"
                        >
                          {t("app:settings.instagram.passwordLabel")}
                        </Label>
                        <Input
                          id="instagram-password"
                          type="password"
                          autoComplete="off"
                          spellCheck={false}
                          value={igPassword}
                          onChange={(event) => setIgPassword(event.target.value)}
                          placeholder={t("app:settings.instagram.passwordPlaceholder")}
                          className={INPUT_CLASS}
                        />
                      </div>
                      {checkpointPending && (
                        <Alert className="rounded-2xl border-none bg-primary/5 shadow-sm">
                          <AlertTitle className="text-sm font-bold text-foreground">
                            {t("app:settings.instagram.checkpointTitle")}
                          </AlertTitle>
                          <AlertDescription className="text-[11px] font-medium text-muted-foreground/60">
                            {t("app:settings.instagram.checkpointHint")}
                          </AlertDescription>
                        </Alert>
                      )}
                      <div className="space-y-2">
                        <Label
                          htmlFor="instagram-verification"
                          className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground/30"
                        >
                          {checkpointPending
                            ? t("app:settings.instagram.checkpointCodeLabel")
                            : t("app:settings.instagram.verificationLabel")}
                        </Label>
                        <Input
                          id="instagram-verification"
                          autoComplete={checkpointPending ? "one-time-code" : "off"}
                          inputMode={checkpointPending ? "numeric" : "text"}
                          maxLength={checkpointPending ? 6 : undefined}
                          spellCheck={false}
                          value={verificationCode}
                          onChange={(event) =>
                            setVerificationCode(
                              checkpointPending
                                ? event.target.value.replace(/\D/g, "").slice(0, 6)
                                : event.target.value,
                            )
                          }
                          placeholder={
                            checkpointPending
                              ? t("app:settings.instagram.checkpointCodePlaceholder")
                              : t("app:settings.instagram.verificationPlaceholder")
                          }
                          className={cn(INPUT_CLASS, checkpointPending && "tracking-[0.4em]")}
                        />
                      </div>
                    </TabsContent>
                  </Tabs>

                  <Button
                    type="submit"
                    variant="outline"
                    disabled={connectSession.isPending || !sessionValid}
                    className="h-11 gap-2 rounded-2xl border-none bg-white font-bold shadow-sm ring-1 ring-black/5 transition-all hover:bg-muted dark:bg-zinc-800"
                  >
                    <ShieldCheck className="h-4 w-4 text-primary" />
                    {connectSession.isPending
                      ? t("app:settings.instagram.sessionConnecting")
                      : t("app:settings.instagram.sessionConnect")}
                  </Button>
                </form>
              </CollapsibleContent>
            </Collapsible>
          </>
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

