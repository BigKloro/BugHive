"use client";

import { useEffect, useMemo, useRef } from "react";
import type { ModelPairing } from "@/types/api";
import { rosterCards, type SwarmView } from "@/lib/swarm";
import Hive from "@/components/Hive";
import { Icon } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

function ActivityBoard({ view }: { view: SwarmView }) {
  const { t, intlLocale } = useI18n();
  const box = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [view.messages.length]);
  if (view.messages.length === 0) return <p className="hint">{t("hive.noActivity")}</p>;
  return (
    <ol ref={box} className="max-h-80 overflow-y-auto border-t border-line text-[13.5px]" aria-label={t("hive.agentMessages")}>
      {view.messages.map((m, i) => (
        <li key={i} className="border-b border-line py-2">
          <div className="mono">
            {new Date(m.timestamp).toLocaleTimeString(intlLocale)} · {m.sender} → {m.recipient} · {m.kind}
          </div>
          <div>{m.text}</div>
        </li>
      ))}
    </ol>
  );
}

interface Props {
  open: boolean;
  onClose: () => void;
  view: SwarmView;
  pairing: ModelPairing | null;
  runTitle: string | null;
}

/** Slide-over dialog: inert while closed, Escape/backdrop close, focus moves in on open (the caller restores it). */
export default function HiveDrawer({ open, onClose, view, pairing, runTitle }: Props) {
  const { t } = useI18n();
  const closeBtn = useRef<HTMLButtonElement>(null);
  const cards = useMemo(() => (pairing ? rosterCards(view, pairing) : []), [view, pairing]);

  useEffect(() => {
    if (!open) return;
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <>
      {open && <div className="backdrop" onClick={onClose} aria-hidden="true" />}
      <div className={`drawer ${open ? "open" : ""}`} role="dialog" aria-modal="true" aria-labelledby="hive-title" inert={!open}>
        <div className="flex items-center justify-between border-b border-line py-2.5 pl-5 pr-3 font-semibold">
          <span id="hive-title">Swarm hive{runTitle ? ` · ${runTitle}` : ""}</span>
          <button ref={closeBtn} type="button" className="icon-btn" onClick={onClose} aria-label={t("hive.closeHive")}>
            <Icon name="x" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">
          {pairing ? (
            <>
              <Hive roster={cards} timeline={view.timeline} runTitle={runTitle ?? undefined} />
              <h2 className="h2">{t("hive.activity")}</h2>
              <ActivityBoard view={view} />
            </>
          ) : (
            <p className="hint">{t("hive.openRun")}</p>
          )}
        </div>
      </div>
    </>
  );
}
