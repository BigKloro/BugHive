"use client";

import { useState, type FormEvent } from "react";
import type { CreateRunRequest, Preset, ProviderCatalog } from "@/types/api";
import { PRESET_OPTIONS, PRESETS } from "@/lib/presets";
import { BarNote, PageFrame, prefs, Segmented } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

interface Props {
  catalog: ProviderCatalog | null;
  busy: boolean;
  error: string | null;
  onDismissError: () => void;
  onCreate: (req: CreateRunRequest) => void;
  onCancel: () => void;
}

export default function NewRun({ catalog, busy, error, onDismissError, onCreate, onCancel }: Props) {
  const { t } = useI18n();
  const [title, setTitle] = useState("");
  const [preset, setPreset] = useState<Preset>("saucedemo");
  const [url, setUrl] = useState("");

  const meta = PRESETS[preset];
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (!catalog) return;
    const req: CreateRunRequest = {
      title: title.trim() || meta.defaultTitle,
      preset,
      extra_allowed_hosts: [...meta.extraAllowedHosts],
      pasted_spec: "",
      use_rag: false,
      feature_query: "",
      persona: meta.defaultPersona,
      model_pairing: prefs.defaultPairing(catalog.default_pairing),
    };
    if (preset === "custom") req.target_url = url.trim();
    onCreate(req);
  };

  const presetOptions = PRESET_OPTIONS.map(([v, l]) => [v, v === "custom" ? t("scopeGenerate.preset.custom") : l] as const);
  const urlOk = preset !== "custom" || /^https?:\/\/\S+/.test(url.trim());

  return (
    <PageFrame
      label={t("scopeGenerate.new.label")}
      title={t("scopeGenerate.new.title")}
      lede={t("scopeGenerate.new.lede")}
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote />
          <button type="button" className="ghost" onClick={onCancel}>
            {t("common.cancel")}
          </button>
          <button type="submit" form="new-run" className="primary" disabled={busy || !catalog || !urlOk}>
            {busy ? t("scopeGenerate.new.creating") : t("scopeGenerate.new.create")}
          </button>
        </>
      }
    >
      <form id="new-run" onSubmit={submit} className="rows">
        <div className="row">
          <div>
            <label className="t" htmlFor="nr-title">
              {t("scopeGenerate.name")}
            </label>
            <span className="d">{t("scopeGenerate.new.nameHint")}</span>
          </div>
          <input id="nr-title" className="field sm:w-72" value={title} maxLength={200} placeholder={t("scopeGenerate.new.namePlaceholder", { example: meta.defaultTitle })} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="row">
          <div>
            <span className="t">{t("scopeGenerate.target")}</span>
            <span className="d">{t(meta.hintKey)}</span>
          </div>
          <Segmented label={t("scopeGenerate.target")} options={presetOptions} value={preset} onChange={setPreset} />
        </div>
        {preset === "custom" && (
          <div className="row">
            <div>
              <label className="t" htmlFor="nr-url">
                {t("scopeGenerate.targetUrl")}
              </label>
              <span className="d">{t("scopeGenerate.new.urlHint")}</span>
            </div>
            <input id="nr-url" className="field sm:w-72" type="url" required placeholder="https://staging.example.com" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
        )}
      </form>
      {!catalog && <p className="hint mt-4">{t("scopeGenerate.new.loadingProviders")}</p>}
    </PageFrame>
  );
}
