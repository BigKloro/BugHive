"use client";

import { useEffect, useRef, useState } from "react";
import { saveApiToken, useAuthState } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Asks for BUGHIVE_API_TOKEN once the backend answers 401. The token lives in this tab only. */
export default function TokenGate() {
  const { t } = useI18n();
  const state = useAuthState();
  const ref = useRef<HTMLDialogElement>(null);
  const [value, setValue] = useState("");

  useEffect(() => {
    if (state !== "ok") ref.current?.showModal();
  }, [state]);

  if (state === "ok") return null;
  return (
    <dialog ref={ref} className="modal m-auto text-ink backdrop:bg-black/40" aria-labelledby="token-title" onCancel={(e) => e.preventDefault()}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          saveApiToken(value.trim());
          window.location.reload();
        }}
      >
        <div className="modal-head" id="token-title">
          {t("shell.token.title")}
        </div>
        <div className="modal-body">
          {state === "rejected" && (
            <div className="banner bad !mb-0" role="alert">
              {t("shell.token.rejected")}
            </div>
          )}
          <label className="grid gap-1.5 text-[13.5px] text-mute">
            <span>{t("shell.token.hint")}</span>
            <input type="password" className="field" autoComplete="off" autoFocus required value={value} onChange={(e) => setValue(e.target.value)} />
          </label>
        </div>
        <div className="modal-foot">
          <button type="submit" className="primary" disabled={!value.trim()}>
            {t("common.continue")}
          </button>
        </div>
      </form>
    </dialog>
  );
}
