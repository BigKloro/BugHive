import path from "node:path";
import type { NextConfig } from "next";

// Share the repo-root .env with the backend (BUGHIVE_EXTRA_ORIGINS, e.g. a dev tunnel URL).
try {
  process.loadEnvFile(path.join(__dirname, "..", ".env"));
} catch {
  // no root .env: nothing extra to allow
}
const extraHosts = (process.env.BUGHIVE_EXTRA_ORIGINS ?? "")
  .split(",")
  .map((o) => o.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, ""))
  .filter(Boolean);

const nextConfig: NextConfig = {
  allowedDevOrigins: extraHosts,
  // Don't let `next dev` / `next build` write AGENTS.md into the repo.
  agentRules: false,
  experimental: { agentUpgrade: false },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
