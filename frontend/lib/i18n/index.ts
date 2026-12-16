"use client";

import { createElement, Fragment, useCallback, useSyncExternalStore, type ReactNode } from "react";
import * as common from "./messages/common";
import * as shell from "./messages/shell";
import * as settings from "./messages/settings";
import * as scopeGenerate from "./messages/scopeGenerate";
import * as review from "./messages/review";
import * as importModal from "./messages/importModal";
import * as execute from "./messages/execute";
import * as signoff from "./messages/signoff";
import * as hive from "./messages/hive";

export type Locale = "en" | "id";
export type MessageParams = Record<string, string | number>;

// ponytail: one flat dictionary per locale; domain files keep each module small.
const EN = { ...common.en, ...shell.en, ...settings.en, ...scopeGenerate.en, ...review.en, ...importModal.en, ...execute.en, ...signoff.en, ...hive.en };
export type MessageKey = keyof typeof EN;
const ID: Record<MessageKey, string> = { ...common.id, ...shell.id, ...settings.id, ...scopeGenerate.id, ...review.id, ...importModal.id, ...execute.id, ...signoff.id, ...hive.id };
const MESSAGES: Record<Locale, Record<MessageKey, string>> = { en: EN, id: ID };

const KEY = "qa.lang";
const listeners = new Set<() => void>();
// Keeps the switch working when localStorage is blocked.
let memory: Locale | null = null;
const snapshot = () => memory ?? read();

function read(): Locale {
  try {
    return localStorage.getItem(KEY) === "id" ? "id" : "en";
  } catch {
    return "en";
  }
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  const onStorage = (e: StorageEvent) => {
    if (e.key !== KEY) return;
    memory = null;
    document.documentElement.lang = read();
    cb();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", onStorage);
  };
}

export function setLocale(next: Locale) {
  try {
    localStorage.setItem(KEY, next);
  } catch {
    // blocked storage: switch still applies for this page view
  }
  memory = next;
  document.documentElement.lang = next;
  listeners.forEach((l) => l());
}

export function formatMessage(locale: Locale, key: MessageKey, params?: MessageParams): string {
  const s = MESSAGES[locale][key] ?? EN[key];
  return params ? s.replace(/\{(\w+)\}/g, (m, p: string) => (p in params ? String(params[p]) : m)) : s;
}

export type Translate = (key: MessageKey, params?: MessageParams) => string;
/** Like t, but {name} tokens may be React nodes (e.g. <code>, <b>, links). */
export type TranslateRich = (key: MessageKey, parts: Record<string, ReactNode>) => ReactNode;

export function useI18n() {
  const locale = useSyncExternalStore(subscribe, snapshot, () => "en" as Locale);
  const t: Translate = useCallback((key, params) => formatMessage(locale, key, params), [locale]);
  const tr: TranslateRich = useCallback(
    (key, parts) =>
      formatMessage(locale, key)
        .split(/\{(\w+)\}/)
        .map((chunk, i) => createElement(Fragment, { key: i }, i % 2 ? (parts[chunk] ?? `{${chunk}}`) : chunk)),
    [locale],
  );
  return { locale, setLocale, t, tr, intlLocale: locale === "id" ? "id-ID" : "en-US" };
}

/** Pick English or Indonesian plural form: id never inflects. */
export const plural = (locale: Locale, n: number, one: MessageKey, many: MessageKey) => (locale === "en" && n === 1 ? one : many);
