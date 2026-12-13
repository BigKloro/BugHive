"use client";

import { useState, type FormEvent } from "react";
import type { CreateRunRequest, Preset, ProviderCatalog } from "@/types/api";
import { PRESET_OPTIONS, PRESETS } from "@/lib/presets";
import { BarNote, PageFrame, prefs, Segmented } from "@/components/ui";

interface Props {
  catalog: ProviderCatalog | null;
  busy: boolean;
  error: string | null;
  onDismissError: () => void;
  onCreate: (req: CreateRunRequest) => void;
  onCancel: () => void;
}

export default function NewRun({ catalog, busy, error, onDismissError, onCreate, onCancel }: Props) {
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

  const urlOk = preset !== "custom" || /^https?:\/\/\S+/.test(url.trim());

  return (
    <PageFrame
      label="New run"
      title="Start a test run"
      lede="Name it and pick a target. You'll add requirements on the next page."
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote />
          <button type="button" className="ghost" onClick={onCancel}>
            Cancel
          </button>
          <button type="submit" form="new-run" className="primary" disabled={busy || !catalog || !urlOk}>
            {busy ? "Creating…" : "Create run"}
          </button>
        </>
      }
    >
      <form id="new-run" onSubmit={submit} className="rows">
        <div className="row">
          <div>
            <label className="t" htmlFor="nr-title">
              Name
            </label>
            <span className="d">Shown in the sidebar.</span>
          </div>
          <input id="nr-title" className="field sm:w-72" value={title} maxLength={200} placeholder={`e.g. ${meta.defaultTitle}`} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="row">
          <div>
            <span className="t">Target</span>
            <span className="d">{meta.hint}</span>
          </div>
          <Segmented label="Target" options={PRESET_OPTIONS} value={preset} onChange={setPreset} />
        </div>
        {preset === "custom" && (
          <div className="row">
            <div>
              <label className="t" htmlFor="nr-url">
                Target URL
              </label>
              <span className="d">Must start with http:// or https://</span>
            </div>
            <input id="nr-url" className="field sm:w-72" type="url" required placeholder="https://staging.example.com" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
        )}
      </form>
      {!catalog && <p className="hint mt-4">Loading providers from the backend…</p>}
    </PageFrame>
  );
}
