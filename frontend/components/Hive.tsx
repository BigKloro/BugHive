"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactElement } from "react";
import type { AgentStatus } from "@/types/api";
import type { AgentCard, HiveEvent } from "@/lib/swarm";
import { useI18n, type MessageKey, type Translate } from "@/lib/i18n";

type HiveKey = "waiting" | "working" | "done" | "failed";
interface Point {
  x: number;
  y: number;
}

const R = 138;
const DIST = 250;
const QUEEN: Point = { x: 0, y: -18 };
const FLIGHT_MS = 800;
const PLAY_MS = 1200;
const rad = (d: number) => (d * Math.PI) / 180;

const HIVES: ReadonlyArray<{ key: HiveKey; label: MessageKey; at: Point }> = (
  [
    ["waiting", "common.agent.waiting", 210],
    ["working", "common.agent.working", 330],
    ["done", "common.agent.done", 30],
    ["failed", "common.agent.failed", 150],
  ] as const
).map(([key, label, angle]) => ({ key, label, at: { x: DIST * Math.cos(rad(angle)), y: DIST * Math.sin(rad(angle)) } }));

const hexPath = ({ x, y }: Point) =>
  "M" + [0, 60, 120, 180, 240, 300].map((a) => `${(x + R * Math.cos(rad(a))).toFixed(1)},${(y + R * Math.sin(rad(a))).toFixed(1)}`).join("L") + "Z";
const hiveOf = (s: AgentStatus): HiveKey => (s === "revising" ? "working" : s);
const tf = (p: Point) => `translate(${p.x}px,${p.y}px)`;

const DOT: Record<AgentStatus, string> = {
  waiting: "transparent",
  working: "#f2b84b",
  revising: "#ff8a3d",
  done: "#6fbf73",
  failed: "#e5534b",
};
const COLORS: Record<string, string> = {
  "spec-analyst": "#f5c542",
  "happy-path-writer": "#ff6fae",
  "edge-writer": "#4fd1c5",
  "negative-auth-writer": "#a78bfa",
  "qa-reviewer": "#ff8a3d",
  "signoff-author": "#9be36b",
};
const RUNNER_COLORS = ["#5aa9ff", "#3ddbf5", "#7c8cff"];
const SHORT: Record<string, string> = {
  "spec-analyst": "spec",
  "happy-path-writer": "happy-path",
  "edge-writer": "edge",
  "negative-auth-writer": "neg-auth",
  "qa-reviewer": "reviewer",
  "signoff-author": "sign-off",
};
function beeColor(agent: string): string {
  const runner = /^browser-runner-(\d+)$/.exec(agent);
  if (runner) return RUNNER_COLORS[(Number(runner[1]) - 1) % RUNNER_COLORS.length];
  return COLORS[agent] ?? "#d4d4d8";
}
const shortName = (agent: string) => SHORT[agent] ?? agent.replace(/^browser-runner-/, "runner-");

// 16x10 pixel bee facing left. W wing, H head, E eye, Y agent colour, D shaded belly, K stripe, S stinger, L legs, C crown.
const BEE = [
  "......WWW.WWW...",
  ".....WWWWWWWWW..",
  "......WWWWWWW...",
  "....HYYKKYYKKY..",
  "..HHYYYKKYYKKYY.",
  ".HEHYYYKKYYKKYYS",
  ".HHHYYYKKYYKKYY.",
  "..HHYYYKKYYKKYY.",
  "....DDDKKDDKKD..",
  ".....L..L..L....",
];
const QUEEN_BEE = [".C.C.C..........", ".CCCCCWWWWWWWW..", "..CCC.WWWWWWW...", ...BEE.slice(3)];
const PAL: Record<string, string> = { H: "#5b4a3a", E: "#ffffff", K: "#2a1f14", S: "#2a1f14", L: "#5b4a3a", W: "rgba(222,233,246,.88)", C: "#ffd54a" };

export function BeeSprite({ color, p, queen = false }: { color: string; p: number; queen?: boolean }) {
  const rows = queen ? QUEEN_BEE : BEE;
  const shade = `color-mix(in srgb, ${color} 70%, black)`;
  const ox = -(16 * p) / 2;
  const oy = -(rows.length * p) / 2;
  const wing: ReactElement[] = [];
  const body: ReactElement[] = [];
  rows.forEach((row, y) =>
    [...row].forEach((ch, x) => {
      if (ch === ".") return;
      const rect = <rect key={`${x}-${y}`} x={ox + x * p} y={oy + y * p} width={p} height={p} fill={ch === "Y" ? color : ch === "D" ? shade : PAL[ch]} />;
      (ch === "W" ? wing : body).push(rect);
    }),
  );
  return (
    <g className="bee-body" shapeRendering="crispEdges">
      <g className="bee-wing">{wing}</g>
      {body}
    </g>
  );
}

/** Message lines that follow both bees every frame until they fade out. */
class ArcLayer {
  private arcs: { path: SVGPathElement; from: string; to: string; born: number }[] = [];
  private raf = 0;

  constructor(
    private layer: SVGGElement,
    private svg: SVGSVGElement,
    private bees: Map<string, SVGGElement>,
  ) {}

  private pointOf(name: string): Point {
    const body = this.bees.get(name)?.querySelector(".bee-body");
    const m = this.svg.getScreenCTM();
    if (!body || !m) return QUEEN;
    const r = body.getBoundingClientRect();
    const p = new DOMPoint(r.x + r.width / 2, r.y + r.height / 2).matrixTransform(m.inverse());
    return { x: p.x, y: p.y };
  }

  private d(from: string, to: string): string {
    const a = this.pointOf(from);
    const b = this.pointOf(to);
    const cx = (a.x + b.x) / 2 - (b.y - a.y) * 0.25;
    const cy = (a.y + b.y) / 2 + (b.x - a.x) * 0.25;
    return `M${a.x},${a.y}Q${cx},${cy} ${b.x},${b.y}`;
  }

  add(from: string, to: string, animate: boolean) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("class", "hive-arc");
    path.setAttribute("pathLength", "1");
    path.style.strokeDasharray = "1";
    path.style.strokeDashoffset = animate ? "1" : "0";
    path.setAttribute("d", this.d(from, to));
    this.layer.appendChild(path);
    this.arcs.push({ path, from, to, born: performance.now() });
    if (this.arcs.length === 1) this.raf = requestAnimationFrame(this.tick);
  }

  clear() {
    this.arcs.splice(0).forEach((a) => a.path.remove());
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.clear();
  }

  private tick = (now: number) => {
    for (let k = this.arcs.length - 1; k >= 0; k--) {
      const a = this.arcs[k];
      const t = now - a.born;
      if (t > 1800) {
        a.path.remove();
        this.arcs.splice(k, 1);
        continue;
      }
      a.path.setAttribute("d", this.d(a.from, a.to));
      a.path.style.strokeDashoffset = String(Math.max(0, 1 - t / 350));
      a.path.style.opacity = String(t < 1300 ? 1 : 1 - (t - 1300) / 500);
    }
    // ponytail: frame loop runs only while a line is on screen
    if (this.arcs.length) this.raf = requestAnimationFrame(this.tick);
  };
}

const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const clock = (ts: string, intlLocale: string) => new Date(ts).toLocaleTimeString(intlLocale);
function offset(t: Translate, ts: string, start: string): string {
  const s = Math.max(0, Math.round((Date.parse(ts) - Date.parse(start)) / 1000));
  return Number.isFinite(s) ? t("hive.offset", { m: Math.floor(s / 60), s: s % 60 }) : "";
}

function lastMessageAt(timeline: HiveEvent[], idx: number) {
  for (let k = idx; k >= 0; k--) {
    const ev = timeline[k];
    if (ev.event === "swarm.message") return { k, m: ev.data };
  }
  return null;
}

function Icon({ d, fill = false }: { d: string; fill?: boolean }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <path d={d} fill={fill ? "currentColor" : "none"} stroke="currentColor" strokeWidth={fill ? 1 : 2} />
    </svg>
  );
}

export default function Hive({ roster, timeline, runTitle }: { roster: AgentCard[]; timeline: HiveEvent[]; runTitle?: string }) {
  const { t, tr, intlLocale } = useI18n();
  const n = timeline.length;
  const [cursor, setCursor] = useState<number | null>(null); // null = follow live events
  const [playing, setPlaying] = useState(false);
  const idx = cursor === null ? n - 1 : Math.min(cursor, n - 1);
  const isPlaying = playing && cursor !== null;

  const { statuses, details } = useMemo(() => {
    const statuses: Record<string, AgentStatus> = {};
    const details: Record<string, string> = {};
    for (let k = 0; k <= idx; k++) {
      const ev = timeline[k];
      if (ev.event === "swarm.agent_status") {
        statuses[ev.data.agent] = ev.data.status;
        details[ev.data.agent] = ev.data.detail;
      }
    }
    return { statuses, details };
  }, [timeline, idx]);

  const agents = useMemo(() => {
    const names = roster.map((c) => c.agent);
    for (const a of Object.keys(statuses)) if (!names.includes(a)) names.push(a);
    return names;
  }, [roster, statuses]);

  const layout = useMemo(() => {
    const pos: Record<string, Point> = {};
    const counts: Record<HiveKey, number> = { waiting: 0, working: 0, done: 0, failed: 0 };
    for (const h of HIVES) {
      const list = agents.filter((a) => hiveOf(statuses[a] ?? "waiting") === h.key);
      counts[h.key] = list.length;
      list.forEach((a, j) => {
        const row = Math.floor(j / 3);
        const inRow = Math.min(3, list.length - row * 3);
        pos[a] = { x: h.at.x + ((j % 3) - (inRow - 1) / 2) * 72, y: h.at.y - 36 + row * 58 };
      });
    }
    return { pos, counts };
  }, [agents, statuses]);

  const svgRef = useRef<SVGSVGElement>(null);
  const arcsRef = useRef<SVGGElement>(null);
  const beeRefs = useRef(new Map<string, SVGGElement>());
  const arcLayer = useRef<ArcLayer | null>(null);
  const prev = useRef<{ idx: number; pos: Record<string, Point>; status: Record<string, AgentStatus> }>({ idx: -1, pos: {}, status: {} });

  useLayoutEffect(() => {
    if (!arcsRef.current || !svgRef.current) return;
    const layer = new ArcLayer(arcsRef.current, svgRef.current, beeRefs.current);
    arcLayer.current = layer;
    return () => layer.dispose();
  }, []);

  // Fly bees, pulse/shake on status change, and draw message lines for the events just stepped over.
  useLayoutEffect(() => {
    const p = prev.current;
    const step = idx - p.idx;
    const animate = p.idx >= 0 && step > 0 && step <= 6 && !reducedMotion();
    if (!animate) arcLayer.current?.clear();
    for (const a of agents) {
      const el = beeRefs.current.get(a);
      const to = layout.pos[a];
      const from = p.pos[a];
      const st = statuses[a] ?? "waiting";
      if (!el || !to || !animate) continue;
      if (from && (from.x !== to.x || from.y !== to.y)) {
        const lift = Math.min(70, Math.hypot(to.x - from.x, to.y - from.y) * 0.3);
        const mid = { x: (from.x + to.x) / 2, y: Math.min(from.y, to.y) - lift };
        el.animate([{ transform: tf(from) }, { transform: tf(mid) }, { transform: tf(to) }], { duration: FLIGHT_MS, easing: "ease-in-out" });
      }
      if ((p.status[a] ?? "waiting") === st) continue;
      if (st === "done") {
        el.querySelector(".bee-ring")?.animate(
          [{ transform: "scale(1)", opacity: 1 }, { transform: "scale(4)", opacity: 0 }],
          { duration: 1000, delay: FLIGHT_MS, easing: "ease-out" },
        );
      } else if (st === "failed") {
        el.querySelector(".bee-body")?.animate(
          [0, -4, 4, -3, 0].map((x) => ({ transform: `translateX(${x}px)` })),
          { duration: 420, delay: FLIGHT_MS },
        );
      }
    }
    if (animate) {
      for (let k = p.idx + 1; k <= idx; k++) {
        const ev = timeline[k];
        if (ev.event === "swarm.message") arcLayer.current?.add(ev.data.sender, ev.data.recipient, true);
      }
    }
    prev.current = { idx, pos: layout.pos, status: { ...statuses } };
  }, [idx, layout, agents, statuses, timeline]);

  useEffect(() => {
    if (!isPlaying) return;
    const timer = setInterval(() => setCursor((c) => (c === null || c + 1 >= n - 1 ? null : c + 1)), PLAY_MS);
    return () => clearInterval(timer);
  }, [isPlaying, n]);

  const lastMsg = lastMessageAt(timeline, idx);

  const go = (i: number) => {
    setPlaying(false);
    setCursor(i >= n - 1 ? null : Math.max(0, i));
  };
  const done = agents.filter((a) => statuses[a] === "done").length;
  const anyWorking = agents.some((a) => hiveOf(statuses[a] ?? "waiting") === "working");
  const current = idx >= 0 ? timeline[idx] : null;
  const title = runTitle && runTitle.length > 30 ? `${runTitle.slice(0, 29)}…` : runTitle;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1">
        <button type="button" className="hive-btn" aria-label={t("hive.firstEvent")} disabled={n === 0} onClick={() => go(0)}>
          <Icon d="M3 3v10M13 3 6 8l7 5z" fill />
        </button>
        <button type="button" className="hive-btn" aria-label={t("hive.prevEvent")} disabled={idx <= 0} onClick={() => go(idx - 1)}>
          <Icon d="M10 3 5 8l5 5" />
        </button>
        <button
          type="button"
          className={`hive-btn ${isPlaying ? "bg-hover" : ""}`}
          aria-label={t(isPlaying ? "hive.pauseReplay" : "hive.playReplay")}
          disabled={n < 2}
          onClick={() => {
            if (isPlaying) return setPlaying(false);
            if (cursor === null) setCursor(0);
            setPlaying(true);
          }}
        >
          <Icon d={isPlaying ? "M4 3h3v10H4zM9 3h3v10H9z" : "M4 2.5v11L13 8z"} fill />
        </button>
        <button type="button" className="hive-btn" aria-label={t("hive.nextEvent")} disabled={cursor === null} onClick={() => go(idx + 1)}>
          <Icon d="m6 3 5 5-5 5" />
        </button>
        <input
          type="range"
          aria-label={t("hive.replayPosition")}
          className="mx-2 min-w-40 flex-1 accent-[var(--acc)]"
          min={0}
          max={Math.max(0, n - 1)}
          value={Math.max(0, idx)}
          disabled={n < 2}
          onChange={(e) => go(Number(e.target.value))}
        />
        <button
          type="button"
          onClick={() => go(n - 1)}
          className={`flex items-center gap-1.5 rounded px-2 py-1 text-xs ${cursor === null ? "text-ink" : "text-faint hover:text-mute"}`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${cursor === null ? "bg-ok shadow-[0_0_0_3px_rgba(52,211,153,.2)]" : "bg-faint"}`} />
          {t("hive.live")}
        </button>
      </div>
      <p className="text-xs text-faint">
        {current ? (
          tr("hive.position", {
            n: <span className="text-ink">{idx + 1}</span>,
            total: n,
            index: idx + 1,
            time: clock(current.data.timestamp, intlLocale),
            offset: offset(t, current.data.timestamp, timeline[0].data.timestamp),
          })
        ) : (
          t("hive.noEvents")
        )}
      </p>

      <div className="relative overflow-x-auto">
        <svg ref={svgRef} viewBox="-385 -268 770 536" className="hive-svg" role="img" aria-label={t("hive.svgLabel")}>
          {HIVES.map((h) => {
            const c = layout.counts[h.key];
            return (
              <g key={h.key}>
                <path className={`hive-hex ${c && h.key !== "waiting" ? `hive-hex-${h.key}` : ""}`} d={hexPath(h.at)} />
                <text className="hive-label" x={h.at.x} y={h.at.y - 92}>
                  {t(h.label)}
                </text>
                <text className="hive-count" x={h.at.x} y={h.at.y - 75}>
                  {c}
                </text>
              </g>
            );
          })}
          <path className="hive-hex hive-hex-queen" d={hexPath({ x: 0, y: 0 })} />
          <g transform={`translate(${QUEEN.x},${QUEEN.y})`} className={anyWorking ? "bee-working" : ""}>
            <BeeSprite color="#f2a93b" p={5} queen />
          </g>
          <text className="hive-label" x={0} y={48}>
            {t("hive.coordinator")}
          </text>
          <text className="hive-count" x={0} y={66}>
            {t("hive.doneCount", { done, total: agents.length })}
          </text>
          {title && (
            <text className="hive-count" x={0} y={84}>
              {title}
            </text>
          )}
          <g ref={arcsRef} />
          {agents.map((a) => {
            const st = statuses[a] ?? "waiting";
            const to = layout.pos[a];
            const model = roster.find((c) => c.agent === a)?.model;
            return (
              <g
                key={a}
                ref={(el) => {
                  if (el) beeRefs.current.set(a, el);
                  else beeRefs.current.delete(a);
                }}
                className={hiveOf(st) === "working" ? "bee-working" : ""}
                style={{ transform: tf(to) }}
              >
                <title>{[`${a} · ${t(`common.agent.${st}`)}`, model, details[a]].filter(Boolean).join("\n")}</title>
                <BeeSprite color={beeColor(a)} p={3} />
                <circle className="bee-ring" cx={22} cy={-14} r={4} />
                <circle cx={22} cy={-14} r={4} fill={DOT[st]} />
                <text className="bee-name" y={31}>
                  {shortName(a)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      <div className="rounded-lg border border-line bg-raise px-4 py-3">
        {lastMsg ? (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs text-faint">
              <svg width="30" height="20" viewBox="-17 -11 34 22" aria-hidden="true">
                <BeeSprite color={beeColor(lastMsg.m.sender)} p={2} />
              </svg>
              <span className="text-sm font-semibold text-ink">{lastMsg.m.sender}</span>
              <span>→ @{lastMsg.m.recipient}</span>
              <span className="rounded bg-hover px-1.5 py-0.5 text-[12px] uppercase tracking-wide text-mute">{lastMsg.m.kind}</span>
              <span className="ml-auto whitespace-nowrap">
                #{lastMsg.k + 1} · {clock(lastMsg.m.timestamp, intlLocale)}
              </span>
            </div>
            <p className="mt-1.5 text-sm text-ink">{lastMsg.m.text}</p>
          </>
        ) : (
          <p className="text-sm text-faint">{t("hive.noMessages")}</p>
        )}
      </div>
    </div>
  );
}
