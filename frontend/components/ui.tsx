"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { BrowserOutcome, ExportMeta, ModelPairing, RtmStatus, Severity, TokenUsage, Verdict } from "@/types/api";
import { artifactUrl, fetchArtifact, getApiToken } from "@/lib/api";
import { useI18n, type MessageKey } from "@/lib/i18n";

// ---- Icons (16px, currentColor) ----

const PATHS = {
  check: <path d="m3 8.5 3 3 7-7" strokeWidth="2" />,
  warn: (
    <>
      <path d="M8 1.8 15 14H1z" />
      <path d="M8 6v3.6M8 11.6v.4" />
    </>
  ),
  stop: (
    <>
      <path d="M5.2 1.5h5.6l3.7 3.7v5.6l-3.7 3.7H5.2l-3.7-3.7V5.2z" />
      <path d="M5.5 5.5l5 5M10.5 5.5l-5 5" />
    </>
  ),
  minus: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M5 8h6" />
    </>
  ),
  clock: (
    <>
      <circle cx="8" cy="8" r="6.2" />
      <path d="M8 4.5V8l2.5 1.6" />
    </>
  ),
  spin: <path d="M8 2a6 6 0 1 1-6 6" />,
  edit: <path d="M11 2.5l2.5 2.5L6 12.5l-3.2.7.7-3.2z" />,
  trash: <path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 9h5.8l.6-9" />,
  lock: (
    <>
      <rect x="3" y="7" width="10" height="7" rx="1.5" />
      <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
    </>
  ),
  x: <path d="M3 3l10 10M13 3 3 13" />,
  menu: <path d="M2 4h12M2 8h12M2 12h12" />,
  hex: <path d="M4.5 2h7l3.5 6-3.5 6h-7L1 8z" />,
  gear: (
    <>
      <circle cx="8" cy="8" r="2.2" />
      <path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4" />
    </>
  ),
  plus: <path d="M8 3v10M3 8h10" strokeWidth="2" />,
  download: (
    <>
      <path d="M8 2.5v8M5 7.5l3 3 3-3" />
      <path d="M3 12.5h10" />
    </>
  ),
  upload: (
    <>
      <path d="M8 10.5v-8M5 5.5l3-3 3 3" />
      <path d="M3 12.5h10" />
    </>
  ),
  sparkle: (
    <>
      <path d="M8 1.8 9.4 5.6 13.2 7 9.4 8.4 8 12.2 6.6 8.4 2.8 7 6.6 5.6z" />
      <path d="M13 11.2v2.4M11.8 12.4h2.4" />
    </>
  ),
  copy: (
    <>
      <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
      <path d="M3 10.5V3.5A1.5 1.5 0 0 1 4.5 2h7" />
    </>
  ),
  undo: (
    <>
      <path d="M4.5 5.5H10a3.5 3.5 0 1 1 0 7H7.5" />
      <path d="M6.5 3 4 5.5 6.5 8" />
    </>
  ),
  redo: (
    <>
      <path d="M11.5 5.5H6a3.5 3.5 0 1 0 0 7h2.5" />
      <path d="M9.5 3 12 5.5 9.5 8" />
    </>
  ),
  up: <path d="m4 10 4-4 4 4" />,
  down: <path d="m4 6 4 4 4-4" />,
  sheet: (
    <>
      <rect x="2.5" y="2.5" width="11" height="11" rx="1.5" />
      <path d="M2.5 6.5h11M2.5 10h11M6.5 6.5v7" />
    </>
  ),
  doc: (
    <>
      <path d="M4 2h5.5L13 5.5V14H4z" />
      <path d="M9.5 2v3.5H13M6 8.5h4.5M6 11h4.5" />
    </>
  ),
  external: (
    <>
      <path d="M9.5 2.5h4v4M13.5 2.5 7.5 8.5" />
      <path d="M12.5 9v4.5h-9v-9H8" />
    </>
  ),
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {PATHS[name]}
    </svg>
  );
}

// ---- Status pills: colour is never the only signal (icon + label) ----

type Tone = "ok" | "warn" | "bad" | "acc" | "";

export function Pill({ tone = "", icon, children }: { tone?: Tone; icon?: IconName; children: ReactNode }) {
  return (
    <span className={`pill ${tone}`}>
      {icon && <Icon name={icon} size={14} />}
      {children}
    </span>
  );
}

const SEVERITY: Record<Severity, [Tone, IconName, MessageKey]> = {
  critical: ["bad", "stop", "common.sev.critical"],
  high: ["bad", "stop", "common.sev.high"],
  medium: ["warn", "warn", "common.sev.medium"],
  low: ["", "minus", "common.sev.low"],
};
export function SeverityBadge({ severity }: { severity: Severity }) {
  const { t } = useI18n();
  const s = SEVERITY[severity];
  return s ? <Pill tone={s[0]} icon={s[1]}>{t(s[2])}</Pill> : <Pill icon="minus">{severity}</Pill>;
}

const OUTCOME: Record<BrowserOutcome, [Tone, IconName, MessageKey]> = {
  in_progress: ["acc", "spin", "common.status.running"],
  test_passed: ["ok", "check", "common.status.passed"],
  bug_detected: ["bad", "stop", "common.status.failed"],
  agent_blocked: ["warn", "warn", "common.status.blocked"],
};
export function OutcomeBadge({ outcome, extra }: { outcome: BrowserOutcome; extra?: string }) {
  const { t } = useI18n();
  const o = OUTCOME[outcome];
  return (
    <Pill tone={o?.[0] ?? ""} icon={o?.[1] ?? "minus"}>
      {o ? t(o[2]) : outcome}
      {extra}
    </Pill>
  );
}

const RTM: Record<RtmStatus, [Tone, IconName, MessageKey]> = {
  PASSED: ["ok", "check", "common.status.passed"],
  FAILED: ["bad", "stop", "common.status.failed"],
  BLOCKED: ["warn", "warn", "common.status.blocked"],
  NOT_RUN: ["", "minus", "common.status.notRun"],
};
export function RtmBadge({ status }: { status: RtmStatus }) {
  const { t } = useI18n();
  const r = RTM[status];
  return r ? <Pill tone={r[0]} icon={r[1]}>{t(r[2])}</Pill> : <Pill icon="minus">{status}</Pill>;
}

export const VERDICT: Record<Verdict, { label: string; icon: IconName; tone: Tone }> = {
  GO: { label: "Go", icon: "check", tone: "ok" },
  CONDITIONAL_GO: { label: "Conditional go", icon: "warn", tone: "warn" },
  NO_GO: { label: "No-go", icon: "stop", tone: "bad" },
};

// ---- Controls ----

/** Segmented control as an ARIA radiogroup with roving focus and arrow keys. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  disabled = [],
  small = false,
}: {
  label: string;
  options: ReadonlyArray<readonly [T, string]>;
  /** null = nothing selected (e.g. mixed values). */
  value: T | null;
  onChange: (v: T) => void;
  disabled?: ReadonlyArray<T>;
  small?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const enabled = options.filter(([v]) => !disabled.includes(v)).map(([v]) => v);
  const onKey = (e: KeyboardEvent) => {
    const dir = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!dir || enabled.length === 0) return;
    e.preventDefault();
    const at = value === null ? -1 : enabled.indexOf(value);
    const next = enabled[(at + dir + enabled.length) % enabled.length];
    onChange(next);
    requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>(`[data-v="${next}"]`)?.focus());
  };
  return (
    <div className={small ? "seg sm" : "seg"} role="radiogroup" aria-label={label} ref={ref} onKeyDown={onKey}>
      {options.map(([v, l]) => {
        const off = disabled.includes(v);
        const tabStop = v === value || (!options.some(([o]) => o === value) && v === enabled[0]);
        return (
          <button
            key={v}
            type="button"
            role="radio"
            data-v={v}
            aria-checked={v === value}
            aria-disabled={off || undefined}
            tabIndex={tabStop ? 0 : -1}
            onClick={() => !off && onChange(v)}
          >
            {l}
          </button>
        );
      })}
    </div>
  );
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return <button type="button" className="sw" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)} />;
}

/** EN | ID switch; compact for the topbar, full names in Settings. */
export function LanguageSwitcher({ compact = false }: { compact?: boolean }) {
  const { locale, setLocale, t } = useI18n();
  const options = compact ? ([["en", "EN"], ["id", "ID"]] as const) : ([["en", "English"], ["id", "Bahasa Indonesia"]] as const);
  return <Segmented label={t("common.language")} options={options} value={locale} onChange={setLocale} small={compact} />;
}

// ---- Page frame: content column + bottom action bar, both aligned to the same width ----

export function PageFrame({
  label,
  title,
  lede,
  bar,
  error,
  onDismissError,
  children,
}: {
  label: string;
  title: string;
  lede?: ReactNode;
  bar?: ReactNode;
  error?: string | null;
  onDismissError?: () => void;
  children: ReactNode;
}) {
  const { t } = useI18n();
  const h1 = useRef<HTMLHeadingElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  // Mount only: pages remount per route, and a language switch renames the title without moving focus.
  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
    h1.current?.focus({ preventScroll: true });
  }, []);
  return (
    <>
      <div className="flex-1 overflow-y-auto" ref={scroller}>
        <div className="wrap pb-10 pt-8">
          <p className="step-label">{label}</p>
          <h1 className="h1" tabIndex={-1} ref={h1}>
            {title}
          </h1>
          {lede && <p className="lede">{lede}</p>}
          {error && (
            <div className="banner bad" role="alert">
              <Icon name="stop" />
              <span className="flex-1 whitespace-pre-wrap">{error}</span>
              {onDismissError && (
                <button type="button" className="icon-btn" onClick={onDismissError} aria-label={t("common.dismissError")}>
                  <Icon name="x" />
                </button>
              )}
            </div>
          )}
          {children}
        </div>
      </div>
      <div className="bar">
        <div className="wrap flex min-h-16 flex-wrap items-center gap-2.5 py-2.5">{bar}</div>
      </div>
    </>
  );
}

/** Bottom-bar note that pushes the buttons right. */
export function BarNote({ id, children }: { id?: string; children?: ReactNode }) {
  return (
    <span id={id} className="mr-auto text-[13.5px] text-mute" aria-live="polite">
      {children}
    </span>
  );
}

// ---- Evidence ----

// ponytail: loads eagerly; add an IntersectionObserver if token-mode pages with many screenshots get slow.
function TokenImage({ src, alt, className }: { src: string; alt: string; className?: string }) {
  const [blobUrl, setBlobUrl] = useState<string | undefined>(undefined);
  useEffect(() => {
    const ctrl = new AbortController();
    let url: string | undefined;
    fetchArtifact(src, ctrl.signal).then(
      (blob) => {
        if (ctrl.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setBlobUrl(url);
      },
      () => undefined, // alt text stays visible, like a broken <img>
    );
    return () => {
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [src]);
  // eslint-disable-next-line @next/next/no-img-element -- blob URL
  return <img src={blobUrl} alt={alt} className={className ?? "shot"} />;
}

/** Annotated WebP evidence served by the backend artifact route. */
export function Screenshot({ path, alt, className }: { path: string | null; alt: string; className?: string }) {
  const { t } = useI18n();
  const src = artifactUrl(path);
  if (!src) return <div className={`shot shot-empty ${className ?? ""}`}>{t("common.noScreenshot")}</div>;
  if (getApiToken()) return <TokenImage key={src} src={src} alt={alt} className={className} />;
  // eslint-disable-next-line @next/next/no-img-element -- local API-served artifact, no optimization needed
  return <img src={src} alt={alt} loading="lazy" className={className ?? "shot"} />;
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function fmtElapsed(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Every token the model processed: fresh input + cache reads/writes + output. */
export function usageTokens(u?: Partial<TokenUsage> | null): number {
  if (!u) return 0;
  return (u.input_tokens ?? 0) + (u.cache_read_tokens ?? 0) + (u.cache_write_tokens ?? 0) + (u.output_tokens ?? 0);
}

export function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(Math.round(n));
}

// ---- Per-browser preferences (theme, default models, export metadata). Never credentials. ----

export type PrefKey = "qa.theme" | "qa.defaultPairing" | "qa.exportMeta";

const EMPTY_EXPORT_META: ExportMeta = { project_name: "", project_no: "", created_by: "" };

export const prefs = {
  get(key: PrefKey): string | null {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key: PrefKey, value: string | null) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch {
      // private mode / blocked storage: preference just isn't remembered
    }
  },
  defaultPairing(fallback: ModelPairing): ModelPairing {
    const raw = prefs.get("qa.defaultPairing");
    if (!raw) return fallback;
    try {
      return { ...fallback, ...(JSON.parse(raw) as Partial<ModelPairing>) };
    } catch {
      return fallback;
    }
  },
  exportMeta(fallbackProjectName = ""): ExportMeta {
    const raw = prefs.get("qa.exportMeta");
    if (!raw) return { ...EMPTY_EXPORT_META, project_name: fallbackProjectName };
    try {
      const parsed = JSON.parse(raw) as Partial<ExportMeta>;
      return {
        project_name: typeof parsed.project_name === "string" && parsed.project_name ? parsed.project_name : fallbackProjectName,
        project_no: typeof parsed.project_no === "string" ? parsed.project_no : "",
        created_by: typeof parsed.created_by === "string" ? parsed.created_by : "",
      };
    } catch {
      return { ...EMPTY_EXPORT_META, project_name: fallbackProjectName };
    }
  },
  setExportMeta(meta: ExportMeta) {
    prefs.set("qa.exportMeta", JSON.stringify(meta));
  },
};
