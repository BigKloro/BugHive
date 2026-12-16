// EN/ID dictionary audit: every key non-empty in both locales, same {placeholders}, no "(s)" in Indonesian.
// Key parity itself is enforced by tsc (Record<keyof typeof en, string>).
import { readdirSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

const dir = fileURLToPath(new URL("../lib/i18n/messages/", import.meta.url));
const ph = (s: string) => [...s.matchAll(/(?<!\{)\{(\w+)\}(?!\})/g)].map((m) => m[1]).sort().join(",");
let total = 0;
let bad = 0;
for (const f of readdirSync(dir)) {
  const m = (await import(pathToFileURL(dir + f).href)) as { en: Record<string, string>; id: Record<string, string> };
  for (const [k, en] of Object.entries(m.en)) {
    total++;
    const id = m.id[k];
    if (!en || !id || ph(en) !== ph(id) || id.includes("(s)")) {
      bad++;
      console.error(`${f} ${k}: ${JSON.stringify(en)} | ${JSON.stringify(id)}`);
    }
  }
}
console.log(`i18n: ${total} keys, ${bad} problems`);
process.exit(bad ? 1 : 0);
