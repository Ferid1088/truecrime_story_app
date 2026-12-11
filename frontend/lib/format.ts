export const LANGUAGES: Record<string, string> = {
  en: "English",
  de: "German",
  fa: "Persian",
  ar: "Arabic",
  ja: "Japanese",
  zh: "Chinese",
  fr: "French",
  es: "Spanish",
  it: "Italian",
  pt: "Portuguese (Brazil)",
  tr: "Turkish",
  sv: "Swedish",
  unknown: "Unknown",
};

/** The languages supported by the film and production workflows, in UI order. */
export const PRODUCTION_LANGUAGES = ["en", "de", "fa", "ar", "es", "it", "fr", "pt", "tr"] as const;

export const RTL_LANGS = new Set(["fa", "ar", "he", "ur"]);

export function isRtl(lang: string | null | undefined): boolean {
  return !!lang && RTL_LANGS.has(lang.toLowerCase());
}

export function langLabel(code: string | null | undefined): string {
  if (!code) return "—";
  return LANGUAGES[code] ?? code.toUpperCase();
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms}ms`;
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)}m ${s % 60}s`;
}

export function formatUsd(value: number | null | undefined): string {
  if (value == null) return "Unreported";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: value < 0.01 ? 6 : 4,
  }).format(value);
}

export function estimateMinutes(words: number): number {
  return Math.max(1, Math.round(words / 135));
}

export function confidenceLabel(c: number): "high" | "medium" | "low" {
  if (c >= 0.75) return "high";
  if (c >= 0.45) return "medium";
  return "low";
}

export interface NarrativePlanSummary {
  title: string | null;
  central_question: string | null;
}

/**
 * `narrative_angle` may hold a serialized director plan (JSON) or plain prose.
 * Returns structured fields when parseable, otherwise null — callers should
 * render the raw string as-is in that case.
 */
export function parseNarrativePlan(raw: string | null | undefined): NarrativePlanSummary | null {
  if (!raw) return null;
  const t = raw.trim();
  if (!t.startsWith("{")) return null;
  try {
    const obj = JSON.parse(t) as Record<string, unknown>;
    const title = typeof obj.title === "string" ? obj.title : null;
    const cq = typeof obj.central_question === "string" ? obj.central_question : null;
    if (!title && !cq) return null;
    return { title, central_question: cq };
  } catch {
    return null;
  }
}

/**
 * Film timecode as total minutes and seconds ("95:07") — the same mm:ss
 * convention the documentary critics use for 45–120 minute films.
 * `tenths` adds a decimal for shot-accurate times ("03:05.4").
 */
export function formatTimecode(
  seconds: number | null | undefined,
  { tenths = false }: { tenths?: boolean } = {},
): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, seconds);
  const whole = tenths ? Math.floor(total) : Math.round(total);
  const mm = String(Math.floor(whole / 60)).padStart(2, "0");
  const ss = String(whole % 60).padStart(2, "0");
  if (!tenths) return `${mm}:${ss}`;
  return `${mm}:${ss}.${Math.floor((total - whole) * 10)}`;
}

/** "snake_case" enum value → "snake case" for display. */
export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  return value.replace(/[_:]+/g, " ").toLowerCase();
}
