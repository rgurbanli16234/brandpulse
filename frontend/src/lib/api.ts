/**
 * Typed client for the SentrioPulse API.
 *
 * The token is held in module state (set by the auth provider) and attached to
 * every request. All errors are surfaced as `ApiError` so the UI can show a
 * readable message instead of a raw fetch failure.
 */

import { i18n } from "@/i18n";

// Same-origin by default: in production the API is served by the same FastAPI app
// that serves this SPA (e.g. "/api/v1"). Override with VITE_API_URL for split hosting.
const API_URL: string = (import.meta.env["VITE_API_URL"] as string | undefined) ?? "/api/v1";

export class ApiError extends Error {
  status: number;
  /** Machine-readable code from the API (`{"detail": {"code", "message"}}`), when present. */
  code?: string | undefined;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }

  /** True when the request never reached the server (connection refused, DNS, CORS). */
  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

/** Fired when the server rejects the token we sent, so the session store can sign out. */
export const UNAUTHORIZED_EVENT = "brandpulse:unauthorized";

/**
 * Turn any thrown value into a message we can show the user. API failures carry the
 * real reason (network / 401 / 409 / 422 / 500); anything else falls back.
 */
export function describeError(error: unknown, fallback?: string): string {
  const text = fallback ?? i18n.t("errors:api.requestFailed");
  if (error instanceof ApiError) return error.message || text;
  if (error instanceof Error) return error.message || text;
  return text;
}

/** Translated fallback for the statuses the API does not describe itself. */
function statusMessage(status: number): string {
  if (status === 401) return i18n.t("errors:api.unauthorized");
  if (status === 403) return i18n.t("errors:api.forbidden");
  if (status === 404) return i18n.t("errors:api.notFound");
  if (status === 409) return i18n.t("errors:api.conflict");
  if (status === 422) return i18n.t("errors:api.validation");
  if (status >= 500) return i18n.t("errors:api.server");
  return i18n.t("errors:api.requestFailed");
}

function notifyUnauthorized(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

let authToken: string | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

type Query = Record<string, string | number | boolean | undefined | null>;

interface RequestOptions {
  method?: string;
  body?: unknown;
  formData?: FormData;
  query?: Query;
}

function buildUrl(path: string, query?: Query): string {
  const url = `${API_URL}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (authToken) headers["Authorization"] = `Bearer ${authToken}`;

  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  const init: RequestInit = { method: options.method ?? "GET", headers };
  if (body !== undefined) init.body = body;

  const url = buildUrl(path, options.query);

  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    // fetch only rejects for network-level failures, so surface the real cause.
    throw new ApiError(0, i18n.t("errors:api.unreachable", { url: API_URL }));
  }

  if (!response.ok) {
    // The API answers with `{"detail": {"code", "message"}}` (a translatable code
    // plus a human message) or, for plain framework errors, a string `detail`.
    // Prefer the code so the UI can show localized copy; otherwise fall back to a
    // translated message for the status code.
    let detailMessage = "";
    let detailCode: string | undefined;
    try {
      const data = (await response.json()) as { detail?: unknown };
      const detail = data.detail;
      if (typeof detail === "string") {
        detailMessage = detail;
      } else if (detail && typeof detail === "object") {
        const record = detail as { code?: unknown; message?: unknown };
        if (typeof record.message === "string") detailMessage = record.message;
        if (typeof record.code === "string") detailCode = record.code;
      }
    } catch {
      /* no JSON body — fall back to the status message below */
    }
    // Only a *token-authenticated* 401 means the session is dead; a failed login
    // (no token was attached) must not sign the user out.
    if (response.status === 401 && authToken) notifyUnauthorized();
    throw new ApiError(response.status, detailMessage || statusMessage(response.status), detailCode);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/* ---------- Types (mirror the backend schemas) ---------- */

export type SentimentLabel =
  | "strongly_negative"
  | "negative"
  | "neutral"
  | "positive"
  | "spam";
export type PriorityTier = "Low" | "Medium" | "High" | "Critical";
export type ThreadStatus = "open" | "investigating" | "resolved";
export type KeywordType = "brand" | "product" | "executive" | "typo" | "competitor";
export type SourceType =
  | "csv"
  | "manual"
  | "reddit"
  | "rss"
  | "demo"
  | "screenshot"
  | "instagram";
/** Reply tone used when drafting AI replies for a business. */
export type ReplyTone = "friendly" | "formal" | "short";
/**
 * How Instagram comments are answered during sync:
 * `manual` (draft only), `positive` (auto-reply to positive + FAQ questions),
 * `auto` (auto-reply to every non-spam comment).
 */
export type AutoReplyMode = "manual" | "positive" | "auto";

export interface User {
  id: number;
  email: string;
  created_at: string;
}

export interface Business {
  id: number;
  name: string;
  plan: string;
  alert_email: string | null;
  webhook_url: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: User;
  business: Business;
}

export interface Mention {
  id: number;
  source: string;
  author: string | null;
  author_followers: number;
  text: string;
  url: string | null;
  language: string;
  created_at: string;
  engagement: number;
  sentiment_label: SentimentLabel | null;
  sentiment_score: number | null;
  is_complaint: boolean;
  topic: string | null;
  thread_id: number | null;
  priority_score: number | null;
  priority_tier: PriorityTier | null;
  /** Latest reply recorded for this mention, if any (used to show "replied" state). */
  reply_text: string | null;
  reply_sent: boolean;
  /** True when that reply was posted automatically by the sync auto-reply rules. */
  reply_auto: boolean;
}

export interface ScoreBreakdown {
  score: number;
  weights: Record<string, number>;
  factors: { severity: number; reach: number; velocity: number };
  inputs: Record<string, number>;
  tier: string;
}

export interface Thread {
  id: number;
  title: string;
  topic: string;
  first_seen: string;
  last_seen: string;
  mention_count: number;
  priority_tier: PriorityTier;
  status: ThreadStatus;
}

export interface ThreadDetail extends Thread {
  priority_score: number | null;
  score_breakdown: ScoreBreakdown | null;
  mentions: Mention[];
}

export interface AlertItem {
  id: number;
  thread_id: number;
  thread_title: string | null;
  tier: PriorityTier;
  summary: string;
  channel: string;
  sent_at: string;
  acknowledged: boolean;
}

export interface TopicStat {
  topic: string;
  count: number;
  complaints: number;
  avg_sentiment: number;
}

export interface Summary {
  total_mentions: number;
  mentions_24h: number;
  complaints: number;
  open_threads: number;
  high_threads: number;
  critical_threads: number;
  unacknowledged_alerts: number;
  avg_sentiment: number;
  sentiment_distribution: Record<string, number>;
  top_topics: TopicStat[];
}

export interface SentimentPoint {
  date: string;
  positive: number;
  neutral: number;
  negative: number;
  strongly_negative: number;
  total: number;
}

export interface SentimentTrend {
  days: number;
  points: SentimentPoint[];
}

export interface Spike {
  topic: string;
  last_24h: number;
  daily_average: number;
  ratio: number;
  detected: boolean;
}

export interface Spikes {
  window_hours: number;
  lookback_days: number;
  multiplier: number;
  spikes: Spike[];
}

export interface Keyword {
  id: number;
  term: string;
  type: KeywordType;
}

export interface Source {
  id: number;
  type: SourceType;
  config_json: Record<string, unknown> | null;
  enabled: boolean;
}

export interface AnalyzeResult {
  sentiment_label: SentimentLabel;
  sentiment_score: number;
  is_complaint: boolean;
  topic: string;
  language: string;
}

export interface CsvUploadResult {
  imported: number;
  skipped: number;
  pipeline: Record<string, number>;
}

export interface ScreenshotUploadResult {
  imported: number;
  skipped: number;
  extracted: number;
  pipeline: Record<string, number>;
}

export interface WeeklySummary {
  days: number;
  total: number;
  complaints: number;
  unanswered: number;
  distribution: Record<string, number>;
  top_topic: string | null;
  ai_summary: string | null;
}

export interface BusinessProfile {
  business_name: string;
  display_name: string | null;
  info_faq: string | null;
  reply_style: ReplyTone;
  auto_reply_mode: AutoReplyMode;
}

export interface ReplyDraft {
  mention_id: number;
  text: string;
  tone: string;
  generated_by: string;
}

export interface ReplyRecord {
  id: number;
  mention_id: number;
  text: string;
  tone: string;
  channel: string;
  sent: boolean;
  created_at: string;
}

export interface ReplySendResult {
  sent: boolean;
  reply: ReplyRecord;
}

export interface InstagramStatus {
  configured: boolean;
  connected: boolean;
  username: string | null;
  account_id: string | null;
  connected_at: string | null;
}

export interface InstagramSyncResult {
  imported: number;
  skipped: number;
  /** Number of comments answered automatically during this sync. */
  auto_replied: number;
  pipeline: Record<string, number>;
}

export interface ManualMentionInput {
  text: string;
  author?: string | null;
  author_followers?: number;
  url?: string | null;
  engagement?: number;
  created_at?: string | null;
}

/* ---------- Endpoints ---------- */

export const api = {
  register(input: {
    business_name: string;
    email: string;
    password: string;
    alert_email?: string;
    invite_code?: string;
  }): Promise<TokenResponse> {
    return request("/auth/register", { method: "POST", body: input });
  },

  login(input: { email: string; password: string }): Promise<TokenResponse> {
    return request("/auth/login", { method: "POST", body: input });
  },

  me(): Promise<User> {
    return request("/auth/me");
  },

  changePassword(input: { current_password: string; new_password: string }): Promise<void> {
    return request("/auth/change-password", { method: "POST", body: input });
  },

  deleteAccount(): Promise<void> {
    return request("/auth/me", { method: "DELETE" });
  },

  passwordResetRequest(input: { email: string }): Promise<void> {
    return request("/auth/password-reset/request", { method: "POST", body: input });
  },

  passwordResetConfirm(input: { token: string; new_password: string }): Promise<void> {
    return request("/auth/password-reset/confirm", { method: "POST", body: input });
  },

  analyze(text: string): Promise<AnalyzeResult> {
    return request("/analyze", { method: "POST", body: { text } });
  },

  summary(): Promise<Summary> {
    return request("/analytics/summary");
  },

  sentimentTrend(days = 14): Promise<SentimentTrend> {
    return request("/analytics/sentiment-trend", { query: { days } });
  },

  topics(): Promise<{ total: number; topics: TopicStat[] }> {
    return request("/analytics/topics");
  },

  spikes(): Promise<Spikes> {
    return request("/analytics/spikes");
  },

  mentions(filters: {
    sentiment?: string;
    topic?: string;
    tier?: string;
    complaint_only?: boolean;
    negative?: boolean;
    unreplied?: boolean;
    q?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<Mention[]> {
    return request("/mentions", { query: filters });
  },

  addMention(input: ManualMentionInput): Promise<Mention> {
    return request("/mentions/manual", { method: "POST", body: input });
  },

  uploadCsv(file: File): Promise<CsvUploadResult> {
    const formData = new FormData();
    formData.append("file", file);
    return request("/mentions/upload-csv", { method: "POST", formData });
  },

  /** Read comments out of one or more screenshots (Groq Vision) and analyze them. */
  uploadScreenshot(files: File[]): Promise<ScreenshotUploadResult> {
    const formData = new FormData();
    for (const file of files) formData.append("files", file);
    return request("/mentions/upload-screenshot", { method: "POST", formData });
  },

  /** Generate a reply draft for one mention (not stored). */
  draftReply(input: { mention_id: number; tone?: ReplyTone; winback?: boolean }): Promise<ReplyDraft> {
    return request("/replies/draft", { method: "POST", body: input });
  },

  /** Store the (possibly edited) reply and push it to Instagram when possible. */
  sendReply(input: { mention_id: number; text: string }): Promise<ReplySendResult> {
    return request("/replies/send", { method: "POST", body: input });
  },

  businessProfile(): Promise<BusinessProfile> {
    return request("/business/profile");
  },

  updateBusinessProfile(input: {
    display_name?: string | null;
    info_faq?: string | null;
    reply_style: ReplyTone;
    auto_reply_mode: AutoReplyMode;
  }): Promise<BusinessProfile> {
    return request("/business/profile", { method: "PUT", body: input });
  },

  instagramStatus(): Promise<InstagramStatus> {
    return request("/social/instagram/status");
  },

  /** Returns the Meta OAuth URL the browser should open to connect Instagram. */
  instagramConnect(): Promise<{ url: string }> {
    return request("/social/instagram/connect");
  },

  /** Connect Instagram with a manually pasted Meta user access token. */
  instagramConnectToken(input: { access_token: string }): Promise<InstagramStatus> {
    return request("/social/instagram/connect-token", { method: "POST", body: input });
  },

  /**
   * Connect any Instagram account directly (Personal or Business) via the private
   * API — with a `session_id` or a `username` + `password` (plus an optional 2FA code).
   */
  instagramConnectSession(input: {
    session_id?: string;
    username?: string;
    password?: string;
    verification_code?: string;
  }): Promise<InstagramStatus> {
    return request("/social/instagram/connect-session", { method: "POST", body: input });
  },

  instagramSync(): Promise<InstagramSyncResult> {
    return request("/social/instagram/sync", { method: "POST" });
  },

  instagramDisconnect(): Promise<void> {
    return request("/social/instagram", { method: "DELETE" });
  },

  weeklySummary(days = 7, lang = "en"): Promise<WeeklySummary> {
    return request("/analytics/weekly-summary", { query: { days, lang } });
  },

  threads(filters: { status?: string; tier?: string; limit?: number } = {}): Promise<Thread[]> {
    return request("/threads", { query: filters });
  },

  thread(id: number): Promise<ThreadDetail> {
    return request(`/threads/${id}`);
  },

  updateThreadStatus(id: number, status: ThreadStatus): Promise<Thread> {
    return request(`/threads/${id}`, { method: "PATCH", body: { status } });
  },

  alerts(filters: { acknowledged?: boolean; limit?: number } = {}): Promise<AlertItem[]> {
    return request("/alerts", { query: filters });
  },

  acknowledgeAlert(id: number): Promise<AlertItem> {
    return request(`/alerts/${id}/ack`, { method: "POST" });
  },

  keywords(): Promise<Keyword[]> {
    return request("/keywords");
  },

  createKeyword(input: { term: string; type: KeywordType }): Promise<Keyword> {
    return request("/keywords", { method: "POST", body: input });
  },

  deleteKeyword(id: number): Promise<void> {
    return request(`/keywords/${id}`, { method: "DELETE" });
  },

  sources(): Promise<Source[]> {
    return request("/sources");
  },

  createSource(input: {
    type: SourceType;
    config_json?: Record<string, unknown> | null;
    enabled?: boolean;
  }): Promise<Source> {
    return request("/sources", { method: "POST", body: input });
  },

  updateSource(id: number, input: { config_json?: Record<string, unknown>; enabled?: boolean }): Promise<Source> {
    return request(`/sources/${id}`, { method: "PATCH", body: input });
  },

  deleteSource(id: number): Promise<void> {
    return request(`/sources/${id}`, { method: "DELETE" });
  },

  syncSource(id: number): Promise<{ mentions_created: number; pipeline: Record<string, number> }> {
    return request(`/sources/${id}/sync`, { method: "POST" });
  },

  seedDemo(): Promise<{
    mentions_created: number;
    mentions_generated: number;
    pipeline: Record<string, number>;
  }> {
    return request("/demo/seed", { method: "POST" });
  },
};
