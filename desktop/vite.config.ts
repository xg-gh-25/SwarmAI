/// <reference types="vitest/config" />
import { execFileSync } from "node:child_process";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { startupBudget } from "./scripts/startup-budget.mjs";

const host = process.env.TAURI_DEV_HOST;

/** The commit this build is made from ('' outside git, and for the dev server, whose code
 *  changes while it runs): the window tells the backend with every message, so whether a
 *  change is live can be read (backend/core/live_build.py). */
function buildCommit(command: string): string {
  if (command !== "build") return "";
  try {
    return execFileSync("git", ["rev-parse", "HEAD"], { cwd: import.meta.dirname, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  } catch {
    return "";
  }
}

// https://vite.dev/config/
export default defineConfig(async ({ command }) => ({
  define: { __APP_BUILD__: JSON.stringify(buildCommit(command)) },
  // startupBudget: what loads before the first screen is checked at build time
  plugins: [react(), startupBudget()],

  // Vite options tailored for Tauri development and only applied in `tauri dev` or `tauri build`
  //
  // 1. prevent Vite from obscuring rust errors
  clearScreen: false,
  // 2. tauri expects a fixed port, fail if that port is not available
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 1421,
        }
      : undefined,
    watch: {
      // 3. tell Vite to ignore watching `src-tauri`
      ignored: ["**/src-tauri/**"],
    },
  },
  // A JSON file is imported whole (`import x from './x.json'`), so it is bundled as one
  // object. Vite's default also exports each top-level key as a variable of its own, which
  // cost the startup set 35 kB over the locale files.
  json: { namedExports: false },
  build: {
    rollupOptions: {
      output: {
        // src/i18n/index.ts loads every file of i18n/locales statically. They have one
        // chunk of their own, so the entry chunk is code; the locales chunk is still a static
        // dependency, so index.html modulepreloads it and the first render already
        // has the user's language (no flash of English). Both are in the startup set
        // scripts/startup-budget.mjs checks.
        manualChunks(id: string) {
          if (/[\\/]i18n[\\/]locales[\\/]/.test(id)) return "locales";
          return undefined;
        },
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    include: ['src/**/*.{test,spec}.{js,mjs,cjs,ts,mts,cts,jsx,tsx}'],
    setupFiles: ['./src/test-setup.ts'],
    testTimeout: 15_000,  // PBT tests need headroom under full-suite concurrency
  },
}));
