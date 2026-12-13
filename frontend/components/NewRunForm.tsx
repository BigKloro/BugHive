"use client";

import { useState, type FormEvent } from "react";
import type { CreateRunRequest, ModelPairing, Preset, ProviderCatalog } from "@/types/api";
import ModelPairingPicker from "@/components/ModelPairingPicker";

const SAMPLE_SPEC = `# REQ-LOGIN-01 Login
A registered user can sign in with a valid username and password and lands on the product list.
Invalid credentials show an inline error message and keep the user on the login page.

# REQ-CART-01 Cart
Adding a product increments the cart badge. Removing it decrements the badge.

# REQ-CHECKOUT-01 Checkout information
Checkout requires first name, last name and postal code; a missing field shows a validation error.`;

interface Props {
  catalog: ProviderCatalog | null;
  busy: boolean;
  onCreate: (req: CreateRunRequest) => Promise<void>;
}

export default function NewRunForm({ catalog, busy, onCreate }: Props) {
  const [title, setTitle] = useState("");
  const [preset, setPreset] = useState<Preset>("saucedemo");
  const [targetUrl, setTargetUrl] = useState("");
  const [extraHosts, setExtraHosts] = useState("");
  const [persona, setPersona] = useState("standard_user");
  const [spec, setSpec] = useState("");
  const [useRag, setUseRag] = useState(false);
  const [featureQuery, setFeatureQuery] = useState("");
  const [pairing, setPairing] = useState<ModelPairing | null>(null);

  const effectivePairing = pairing ?? catalog?.default_pairing ?? null;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!effectivePairing) return;
    const req: CreateRunRequest = {
      title: title.trim() || (preset === "saucedemo" ? "SwagLabs SIT run" : "SIT run"),
      preset,
      extra_allowed_hosts: extraHosts
        .split(/[\s,]+/)
        .map((h) => h.trim())
        .filter(Boolean),
      pasted_spec: spec,
      use_rag: useRag,
      feature_query: featureQuery.trim(),
      persona: persona.trim() || "standard_user",
      model_pairing: effectivePairing,
    };
    if (preset === "custom") req.target_url = targetUrl.trim();
    void onCreate(req);
  };

  return (
    <form onSubmit={submit} className="card mx-auto max-w-3xl space-y-5">
      <div>
        <h2 className="text-lg font-semibold">New SIT run</h2>
        <p className="text-xs text-zinc-500">Scope the target and requirements, then let the swarm draft a test suite for your review.</p>
      </div>

      <label className="block">
        <span className="label">Title</span>
        <input className="input" value={title} maxLength={200} placeholder="e.g. Checkout release 2.4 SIT" onChange={(e) => setTitle(e.target.value)} />
      </label>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <span className="label">Target</span>
          <div className="flex overflow-hidden rounded-md border border-zinc-700 text-sm">
            {(["saucedemo", "custom"] as const).map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setPreset(p)}
                className={`flex-1 px-3 py-2 ${preset === p ? "bg-zinc-100 text-zinc-900" : "text-zinc-300 hover:bg-zinc-800"}`}
              >
                {p === "saucedemo" ? "SwagLabs demo preset" : "Custom URL"}
              </button>
            ))}
          </div>
        </div>
        <label className="block">
          <span className="label">Persona</span>
          <input className="input" value={persona} onChange={(e) => setPersona(e.target.value)} />
        </label>
      </div>

      {preset === "custom" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="label">Target URL</span>
            <input
              className="input"
              type="url"
              required
              pattern="https?://.+"
              placeholder="https://staging.example.com"
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
            />
          </label>
          <label className="block">
            <span className="label">Extra allowed hosts (optional)</span>
            <input className="input" placeholder="auth.example.com, cdn.example.com" value={extraHosts} onChange={(e) => setExtraHosts(e.target.value)} />
          </label>
          <p className="text-[11px] text-zinc-500 sm:col-span-2">
            The browser agent may only navigate to the target origin plus the hosts listed here. Payment-like fields are always blocked.
          </p>
        </div>
      )}

      <label className="block">
        <span className="label flex items-center justify-between">
          <span>Pasted requirements (Markdown)</span>
          <button type="button" className="normal-case tracking-normal text-zinc-400 hover:text-zinc-100" onClick={() => setSpec(SAMPLE_SPEC)}>
            Insert synthetic sample
          </button>
        </span>
        <textarea
          className="input h-40 font-mono text-xs"
          placeholder={"# REQ-001 Feature title\nDescribe the expected behaviour..."}
          value={spec}
          onChange={(e) => setSpec(e.target.value)}
        />
      </label>

      <div className="grid gap-3 sm:grid-cols-[auto_1fr] sm:items-end">
        <label className="flex items-center gap-2 pb-2 text-sm text-zinc-300">
          <input type="checkbox" checked={useRag} onChange={(e) => setUseRag(e.target.checked)} className="accent-zinc-200" />
          Also retrieve specs from the local knowledge base
        </label>
        {useRag && (
          <label className="block">
            <span className="label">Feature query</span>
            <input className="input" placeholder="e.g. checkout form validation" value={featureQuery} onChange={(e) => setFeatureQuery(e.target.value)} />
          </label>
        )}
      </div>

      <div>
        <span className="label">Model pairing per role</span>
        {catalog && effectivePairing ? (
          <ModelPairingPicker catalog={catalog} value={effectivePairing} onChange={setPairing} disabled={busy} />
        ) : (
          <p className="text-xs text-zinc-500">Loading providers from the backend…</p>
        )}
      </div>

      <div className="flex justify-end">
        <button type="submit" className="btn" disabled={busy || !effectivePairing}>
          Create run
        </button>
      </div>
      {!spec.trim() && !useRag && (
        <p className="text-right text-[11px] text-zinc-600">No requirements given: the swarm will plan a generic smoke scope for the target.</p>
      )}
    </form>
  );
}
