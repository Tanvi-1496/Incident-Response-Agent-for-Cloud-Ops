// End-to-end demonstration of AEGIS on the local Compose stack, driven through the real UI.
//
//   fault → telemetry → Sentinel detection → incident → investigation → Tribunal → RCA → plan → pre-flight
//   → human approval IN THE BROWSER → Warden (compose executor, local simulation) → independent verification
//   → resolved → report → audit
//
// Requirements: the stack is up with profiles obs, demo and ml; the frontend dev server (pnpm dev) serves
// http://127.0.0.1:5173; Playwright is importable (`npm i -g playwright` or the preinstalled copy).
// Usage:   AEGIS_DEMO_PASSWORD=... node scripts/e2e/live-demo.mjs
// Exit code 0 only if every assertion held. Screenshots go to $AEGIS_E2E_OUT (default ./e2e-output).
//
// The fault is a labelled LOCAL SIMULATION (Meridian demo app); nothing here touches a real cloud.

import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const UI = process.env.AEGIS_UI_URL ?? "http://127.0.0.1:5173";
const API = `${UI}/api/v1`;
const PASSWORD = process.env.AEGIS_DEMO_PASSWORD;
const OUT = process.env.AEGIS_E2E_OUT ?? "e2e-output";
const SERVICE = "inventory";
const FAULT = "db_pool_leak";
if (!PASSWORD) throw new Error("set AEGIS_DEMO_PASSWORD (the bootstrap demo password)");
mkdirSync(OUT, { recursive: true });

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
}
const log = (m) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
const compose = (...args) => execFileSync("docker", ["compose", ...args], { encoding: "utf8" }).trim();

// One token for the whole run: the login endpoint is rate-limited.
async function token(user) {
  const r = await fetch(`${API}/auth/token`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ username: user, password: PASSWORD }),
  });
  if (!r.ok) throw new Error(`login ${user}: ${r.status}`);
  return (await r.json()).access_token;
}
let TOKEN;
const get = async (path) => {
  const r = await fetch(`${API}${path}`, { headers: { authorization: `Bearer ${TOKEN}` } });
  if (!r.ok) throw new Error(`GET ${path}: ${r.status}`);
  return r.json();
};
async function until(what, fn, timeoutS, everyS = 10) {
  const end = Date.now() + timeoutS * 1000;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) throw new Error(`timed out waiting for ${what}`);
    await new Promise((r) => setTimeout(r, everyS * 1000));
  }
}

const browser = await chromium.launch();
const desktop = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
desktop.on("pageerror", (e) => errors.push(e.message));
desktop.on("console", (m) => m.type() === "error" && errors.push(m.text()));
const shot = (page, name) => page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });

let injected = false;
try {
  TOKEN = await token("approver");

  // 0. Clean start: healthy demo app, fresh Sentinel state.
  compose("exec", "-T", "warden", "aegis", "demo", "reset", SERVICE);
  execFileSync("docker", ["exec", "aegis-redis-1", "redis-cli", "del", "aegis:sentinel:state"]);
  // Recovery is verified against a pre-incident baseline. Right after a cold start, or while earlier incidents'
  // windows cover the look-back, there is none and the honest verdict is "inconclusive" (live 2026-12-10: fault
  // injected 5 minutes after the stack started). Wait until the Sentinel has stored an undisturbed reference
  // (20 minutes of clean data); with none after the timeout, stop instead of reporting a misleading failure.
  const refKey = `aegis:baseline:${SERVICE}:db_pool_utilisation`;
  await until(
    `an undisturbed ${SERVICE} baseline (${refKey}); resolve open incidents and let the stack run 20 minutes`,
    () => execFileSync("docker", ["exec", "aegis-redis-1", "redis-cli", "exists", refKey], { encoding: "utf8" }).trim() === "1",
    Number(process.env.AEGIS_E2E_BASELINE_WAIT_S ?? 2400),
    30,
  );
  // An open incident on the service would absorb the new fault's alerts (dedup and grouping are by service), so the
  // run could never see a fresh incident. Stop with the reason instead of timing out (live 2026-12-10, INC-0029).
  const openOnService = (await get("/incidents?state=open&limit=100")).items.filter((i) => i.service === SERVICE);
  if (openOnService.length) {
    throw new Error(`${openOnService.map((i) => `${i.key} (${i.status})`).join(", ")} still open on ${SERVICE}; close it first`);
  }
  const started = new Date();
  log(`injecting ${FAULT} into ${SERVICE} (local simulation)`);
  compose("exec", "-T", "warden", "aegis", "demo", "inject", SERVICE, FAULT);
  injected = true;

  // 1. Detection → investigation → plan → pre-flight → approval_pending.
  const inc = await until(
    "an incident awaiting approval",
    async () => (await get("/incidents?limit=20")).items.find(
      (i) => i.service === SERVICE && new Date(i.detected_at) >= started && i.status === "approval_pending",
    ),
    15 * 60,
  );
  log(`${inc.key} awaiting approval (detected ${inc.detected_at})`);
  const hyps = await get(`/incidents/${inc.key}/hypotheses`);
  const root = hyps.find((h) => h.is_root_cause);
  check("RCA names DB pool exhaustion in inventory", root?.fault_class === "db_pool_exhaustion" && root?.component === SERVICE,
    root ? `${root.statement} (${Math.round(root.confidence * 100)}%)` : "no root cause");
  const actions = await get(`/incidents/${inc.key}/actions`);
  const act = actions.find((a) => a.status === "approval_pending");
  check("restart proposed and pre-flighted", act?.action_type === "rollout_restart" && act?.preflight?.ok === true,
    act ? `${act.key} RCI ${act.rci?.score}` : "none pending");

  // 2. The browser: sign in, Approval Center, evidence link, approve.
  await desktop.goto(`${UI}/login`);
  await desktop.getByLabel("Username").fill("approver");
  await desktop.getByLabel("Password").fill(PASSWORD);
  await desktop.getByRole("button", { name: /sign in/i }).click();
  await desktop.waitForURL((u) => !u.pathname.startsWith("/login"));

  await desktop.goto(`${UI}/approvals`);
  const card = desktop.getByRole("article", { name: new RegExp(act.key) });
  await card.waitFor();
  await shot(desktop, "01-approvals-pending");
  const ev = act.evidence[0];
  await card.getByRole("button", { name: ev }).first().click();
  await desktop.waitForURL((u) => u.pathname === `/incidents/${inc.key}` && u.searchParams.get("evidence") === ev);
  const ledgerTab = desktop.getByRole("tab", { name: /ledger/i });
  check("evidence chip opens the workspace Ledger on that item", (await ledgerTab.getAttribute("aria-selected")) === "true", ev);

  await desktop.goto(`${UI}/approvals`);
  await card.getByRole("button", { name: /approve…/i }).click();
  await desktop.getByText(`approving digest ${act.action_digest.slice(0, 16)}`).waitFor();
  await desktop.getByRole("button", { name: /approve and execute/i }).click();
  log(`${act.key} approved in the UI`);

  // 3. Execution → verification → resolved.
  const done = await until("verification", async () => {
    const i = await get(`/incidents/${inc.key}`);
    return ["resolved", "escalated", "failed"].includes(i.status) ? i : null;
  }, 6 * 60);
  check("incident resolved after verification", done.status === "resolved", done.status);
  const executed = await get(`/actions/${act.key}`);
  const exe = executed.result?.execution ?? {};
  check("action verified", executed.status === "verified", executed.result?.verification?.outcome);
  check("execution labelled as compose local simulation", exe.executor === "compose" && exe.simulated === true, JSON.stringify(exe));

  // 4. Audit records of the execution, after the run started.
  const audit = async (action) => (await get(`/audit?action=${action}&limit=20`)).filter((r) => new Date(r.ts) >= started);
  const [approved, startedRec, succeeded] = await Promise.all([
    audit("action.approved"), audit("warden.execute_started"), audit("warden.execute_succeeded"),
  ]);
  check("audit: approval, execute_started, execute_succeeded recorded",
    approved.length >= 1 && startedRec.length >= 1 && succeeded.length >= 1,
    `${approved.length}/${startedRec.length}/${succeeded.length}`);
  check("audit chain verifies", (await get("/audit/verify")).ok === true);

  // 5. The report: grounded, labelled, rendered as markdown with no raw HTML.
  await desktop.goto(`${UI}/incidents/${inc.key}/report`);
  const report = desktop.getByTestId("report");
  await report.waitFor();
  const text = await report.innerText();
  check("report names the executor and the simulation", text.includes("via the compose executor (local simulation)"));
  check("report renders headings and tables", (await report.locator("h2").count()) >= 4 && (await report.locator("table").count()) >= 2);
  check("report contains no raw HTML elements", (await report.locator("img, script, iframe").count()) === 0);
  await shot(desktop, "04-report");

  // One fault, one incident for the faulty service: concurrent alert groups must not open duplicates.
  const mine = (await get("/incidents?state=all&limit=50")).items.filter(
    (i) => i.service === SERVICE && new Date(i.detected_at) >= started,
  );
  check(`exactly one ${SERVICE} incident for the fault`, mine.length === 1, mine.map((i) => i.key).join(", "));

  // Topology grouping (Jaeger dependency graph): a symptom alert on a service that depends on SERVICE either
  // joins this incident or, if its incident opened first, is linked to it. Passes only if it was exercised.
  const events = await get(`/incidents/${inc.key}/events`);
  const viaTopology = events.filter((e) => e.kind === "alert_grouped" && e.summary.includes("topology"));
  const linked = events.filter((e) => e.kind === "linked_incident").map((e) => e.payload.incident);
  const others = (await get("/incidents?state=all&limit=50")).items.filter(
    (i) => i.service !== SERVICE && new Date(i.detected_at) >= started,
  );
  const unlinked = others.filter((o) => !linked.includes(o.key));
  check("topology grouping: downstream symptoms joined or linked, none left separate",
    (viaTopology.length > 0 || linked.length > 0) && unlinked.length === 0,
    `${viaTopology.length} grouped by topology [${viaTopology.map((e) => e.summary.split(" grouped")[0]).join("; ")}], ` +
    `linked ${linked.join(", ") || "none"}, unlinked ${unlinked.map((o) => `${o.key}/${o.service}`).join(", ") || "none"}`);

  // Command Center and Agents pages show this incident from stored records.
  await desktop.goto(`${UI}/`);
  await desktop.getByText("Recovery verified").waitFor();
  await desktop.waitForTimeout(2000);
  const mttr = await desktop.getByText("MTTR").locator("..").innerText();
  check("Command Center shows MTTR with its sample size", /n=\d+/.test(mttr), mttr.replaceAll("\n", " "));
  await shot(desktop, "05-command-center");
  await desktop.goto(`${UI}/agents?incident=${inc.key}`);
  const graphMeta = desktop.getByText(/\d+ nodes · \d+ edges/);
  await graphMeta.waitFor();
  await desktop.locator(".react-flow__node").filter({ hasText: "root cause" }).first().click();
  check("Decision Graph: selecting the root-cause hypothesis lists its connections",
    await desktop.getByText(/Connections \(\d+\)/).isVisible(), await graphMeta.innerText());
  await shot(desktop, "06-agents-graph");

  // 6. A resolved incident cannot be acknowledged: UI offers nothing, API refuses.
  await desktop.goto(`${UI}/incidents/${inc.key}`);
  await desktop.getByRole("heading", { name: inc.key }).waitFor();
  await desktop.waitForTimeout(1500);
  check("UI offers no Acknowledge on a resolved incident", (await desktop.getByRole("button", { name: "Acknowledge" }).count()) === 0);
  const ack = await fetch(`${API}/incidents/${inc.key}/acknowledge`, { method: "POST", headers: { authorization: `Bearer ${TOKEN}` } });
  check("API refuses to acknowledge a resolved incident", ack.status === 409, String(ack.status));
  await shot(desktop, "02-workspace-resolved");
  await desktop.goto(`${UI}/incidents`);
  await desktop.getByRole("tab", { name: "All" }).click();
  await desktop.getByRole("cell", { name: inc.key }).first().waitFor();
  await shot(desktop, "03-incidents-all");

  // 7. Narrow viewport: pages render without horizontal overflow.
  // Same signed-in page (the session lives in sessionStorage), resized to a phone.
  const mobile = desktop;
  await mobile.setViewportSize({ width: 390, height: 844 });
  for (const [name, path] of [["command-center", "/"], ["agents", `/agents?incident=${inc.key}`], ["incidents", "/incidents"], ["workspace", `/incidents/${inc.key}`], ["approvals", "/approvals"], ["report", `/incidents/${inc.key}/report`], ["history", "/history"], ["rca", "/rca"], ["settings", "/settings"]]) {
    await mobile.goto(`${UI}${path}`);
    await mobile.waitForTimeout(2500);
    const overflow = await mobile.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(`mobile ${name}: no horizontal overflow`, overflow <= 1, `${overflow}px`);
    await shot(mobile, `mobile-${name}`);
  }
  check("no browser console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
} catch (e) {
  check("run completed", false, e.message);
  await shot(desktop, "zz-failure").catch(() => {});
} finally {
  if (injected) {
    // Never leave the demo fault running, whatever happened (live 2026-12-10: a failed run left the leak on).
    try { compose("exec", "-T", "warden", "aegis", "demo", "reset", SERVICE); } catch (e) { log(`reset failed: ${e.message}`); }
  }
  await browser.close();
}

const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
