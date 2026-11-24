#!/usr/bin/env node
/**
 * Guard: every logged-in route must render the <AppShell> (floating icon rail +
 * top bar + left content offset).
 *
 * Why this exists: the dashboard once shipped without its <AppShell> wrapper —
 * the import was left dangling and nothing failed, because `tsc` runs with
 * `noUnusedLocals: false` and ESLint disables `@typescript-eslint/no-unused-vars`.
 * The page then rendered edge-to-edge with no shell.
 *
 * Fails when a logged-in route does not render <AppShell>...</AppShell>, or when
 * any route imports AppShell but never renders it.
 */
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const routesDir = join(dirname(fileURLToPath(import.meta.url)), "..", "src", "routes");

// Pages reachable only while signed in -> they must show the app shell.
const LOGGED_IN_ROUTES = [
  "dashboard.tsx",
  "mentions.tsx",
  "threads.index.tsx",
  "threads.$id.tsx",
  "alerts.tsx",
  "playground.tsx",
  "settings.tsx",
];

const IMPORTS_APPSHELL =
  /import\s*\{[^}]*\bAppShell\b[^}]*\}\s*from\s*"@\/components\/AppShell"/;
const OPENS_APPSHELL = /<AppShell(\s|>)/;
const CLOSES_APPSHELL = /<\/AppShell>/;

function read(file) {
  return readFileSync(join(routesDir, file), "utf8");
}

let failed = false;
console.log("app shell check\n");

for (const file of LOGGED_IN_ROUTES) {
  const source = read(file);
  const imports = IMPORTS_APPSHELL.test(source);
  const opens = OPENS_APPSHELL.test(source);
  const closes = CLOSES_APPSHELL.test(source);
  const ok = imports && opens && closes;
  if (!ok) failed = true;
  const detail = ok ? "" : `  (import=${imports}, <AppShell>=${opens}, </AppShell>=${closes})`;
  console.log(`${ok ? "PASS" : "FAIL"}  ${file}${detail}`);
}

// Catch the dangling-import shape anywhere in the routes tree.
for (const file of readdirSync(routesDir)) {
  if (!file.endsWith(".tsx")) continue;
  const source = read(file);
  if (source.includes("@/components/AppShell") && !OPENS_APPSHELL.test(source)) {
    failed = true;
    console.log(`FAIL  ${file} imports AppShell but never renders it`);
  }
}

if (failed) {
  console.error("\nApp shell check FAILED: a logged-in route is missing its <AppShell> wrapper.");
  process.exit(1);
}
console.log("\nAll logged-in routes render the AppShell.");
