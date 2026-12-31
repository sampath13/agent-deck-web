// Dev helper: screenshots of the main screens (synthetic data) for design review.
// Usage: node e2e/shots.mjs <outdir> [suffix]
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import puppeteer from "puppeteer-core";

const ROOT = new URL("../..", import.meta.url).pathname;
const OUT = process.argv[2] ?? "/tmp/agent-ui-shots";
const TAG = process.argv[3] ?? "";
const PORT = 8796;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(OUT, { recursive: true });
const server = spawn(`${ROOT}backend/.venv/bin/python`, [`${ROOT}backend/tests/e2e_server.py`, String(PORT)], { cwd: `${ROOT}backend`, stdio: "ignore" });
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/api/health`)).ok) break; } catch {} await sleep(200); }
  const browser = await puppeteer.launch({ executablePath: "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", headless: true, args: ["--no-sandbox"] });
  const page = await browser.newPage();
  page.on("dialog", (d) => d.accept());
  await page.setViewport({ width: 1440, height: 900 });
  const base = `http://127.0.0.1:${PORT}`;
  const shot = async (name) => { await sleep(700); await page.screenshot({ path: `${OUT}/${name}${TAG}.png` }); };
  await page.goto(base + "/#claude/11111111-1111-4111-8111-111111111111"); await page.waitForSelector(".row"); await shot("1-thread");
  await page.goto(base + "/#fake/fafafafa-0000-4000-8000-000000000001"); await page.reload();
  await page.waitForSelector("[data-testid=take-over]"); await page.click("[data-testid=take-over]");
  await page.waitForSelector("[data-testid=prompt]"); await page.type("[data-testid=prompt]", "push it"); await page.click("[data-testid=send]");
  await page.waitForSelector("[data-testid=permission-card]"); await shot("2-control-card");
  await page.goto(base + "/#stories"); await page.reload(); await page.waitForSelector("[data-testid=refresh]"); await page.click("[data-testid=refresh]");
  await page.waitForFunction(() => document.querySelectorAll("[data-testid=group]").length === 3);
  await page.evaluate(() => [...document.querySelectorAll("button")].find((b) => b.textContent === "Expand all").click()); await shot("3-stories");
  await page.goto(base + "/"); await page.reload(); await page.waitForSelector(".row"); await page.type("nav input", "demo"); await shot("4-search");
  await browser.close();
} finally { server.kill(); }
