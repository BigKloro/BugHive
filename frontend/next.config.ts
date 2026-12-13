import type { NextConfig } from "next";

const nextConfig: NextConfig = {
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
