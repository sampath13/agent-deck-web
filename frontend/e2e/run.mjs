// Functional UI tests: headless Microsoft Edge (puppeteer-core) against a test server that serves
// the built frontend over SYNTHETIC data. Run with `npm run e2e` (verify.sh does, after a build).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { appendFileSync, existsSync, mkdtempSync, unlinkSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, resolve } from "node:path";
import { after, before, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const EDGE = process.env.EDGE_PATH ?? "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge";
const PORT = Number(process.env.E2E_PORT ?? 8793);
const BASE = `http://127.0.0.1:${PORT}`;
const COPILOT_SID = "aaaaaaaa-0000-4000-8000-000000000001"; // held by a "terminal" in the test server
const CLAUDE_SID = "11111111-1111-4111-8111-111111111111";
const FAKE_SID = "fafafafa-0000-4000-8000-000000000001";
const rgb2 = (hex) => { const n = parseInt(hex.slice(1), 16); return `rgb(${n >> 16}, ${(n >> 8) & 255}, ${n & 255})`; };
const E2E_ROOT = mkdtempSync(`${tmpdir()}/agent-ui-e2e-`); // the server's data lives here
const WRITES_SID = "55555555-5555-4555-8555-555555555555";
const LONG_LIVE_SID = "66666666-6666-4666-8666-666666666666";
const LONG_IDLE_SID = "77777777-7777-4777-8777-777777777777";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let server;
let browser;

async function waitForServer() {
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${BASE}/api/health`)).ok) return;
    } catch {}
    await sleep(200);
  }
  throw new Error("test server did not start");
}

before(async () => {
  assert.ok(existsSync(EDGE), `Microsoft Edge not found at ${EDGE} (set EDGE_PATH)`);
  server = spawn(`${ROOT}/backend/.venv/bin/python`, [`${ROOT}/backend/tests/e2e_server.py`, String(PORT)], {
    cwd: `${ROOT}/backend`,
    stdio: "inherit",
    env: { ...process.env, E2E_ROOT },
  });
  await waitForServer();
  browser = await puppeteer.launch({ executablePath: EDGE, headless: true, args: ["--no-sandbox"] });
});

after(async () => {
  await browser?.close();
  server?.kill(); // only the process started above
});

// Every test gets its own browser context, so localStorage (filters, expanded groups) never leaks.
async function open(path = "/") {
  const context = await browser.createBrowserContext();
  await context.overridePermissions(BASE, ["clipboard-read", "clipboard-write"]); // for the Copy buttons
  const page = await context.newPage();
  await page.setViewport({ width: 1440, height: 900 }); // a normal desktop window
  page.on("close", () => context.close().catch(() => {}));
  page.on("dialog", (d) => d.accept()); // the Allow-all confirmation
  page.on("pageerror", (e) => { throw e; });
  await page.goto(BASE + path);
  return page;
}

const bodyText = (page) => page.evaluate(() => document.body.innerText);
// innerText applies CSS text-transform (the group dividers are uppercased), so compare ignoring case.
const waitText = (page, text, timeout = 15000) =>
  page.waitForFunction((t) => document.body.innerText.toLowerCase().includes(t.toLowerCase()), { timeout }, text);
const click = async (page, selector) => {
  await page.waitForSelector(selector, { timeout: 15000 });
  await page.click(selector);
};

describe("session list and search", () => {
  it("lists sessions from both providers, each labelled", async () => {
    const page = await open();
    await waitText(page, "Scripted session");
    const text = await bodyText(page);
    for (const t of ["Demo session", "Find the demo files please", "copilot", "claude", "fake"]) {
      assert.ok(text.includes(t), `missing "${t}"`);
    }
    await page.close();
  });

  it("search returns a highlighted snippet across providers", async () => {
    const page = await open();
    await page.waitForSelector(".row");
    await page.type("nav input", "demo");
    await page.waitForSelector(".snippet mark");
    const marks = await page.$$eval(".snippet mark", (els) => els.map((e) => e.textContent.toLowerCase()));
    assert.ok(marks.some((m) => m.includes("demo")));
    const chips = await page.$$eval(".row .chip", (els) => els.map((e) => e.textContent));
    assert.ok(chips.includes("copilot") && chips.includes("claude"));
    await page.close();
  });

  it("finds sessions while a word is only partly typed", async () => {
    const page = await open();
    await page.waitForSelector(".row");
    await page.type("nav input", "dem fil");
    await page.waitForSelector(".snippet mark");
    const marks = await page.$$eval(".snippet mark", (els) => els.map((e) => e.textContent.toLowerCase()));
    assert.ok(marks.includes("demo"), marks.join(","));
    await page.close();
  });

  it("pinning moves a session into the Pinned group and survives a reload", async () => {
    const page = await open();
    await waitText(page, "Scripted session");
    await page.evaluate(() => {
      [...document.querySelectorAll(".row")].find((r) => r.textContent.includes("Scripted session")).querySelector(".pin").click();
    });
    await waitText(page, "Pinned (1)");
    await page.reload();
    await waitText(page, "Pinned (1)");
    await page.close();
  });
});

// ---- helpers shared by the thread tests --------------------------------------------------------
const style = (page, selector, props) =>
  page.$eval(selector, (el, ps) => { const cs = getComputedStyle(el); return Object.fromEntries(ps.map((p) => [p, cs.getPropertyValue(p)])); }, props);
const cssVar = (page, name) => page.evaluate((n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim(), name);
const clipboard = (page) => page.evaluate(() => navigator.clipboard.readText());

describe("thread view", () => {
  it("shows a Copilot thread: collapsible tool node, and the hidden-reasoning marker", async () => {
    const page = await open(`/#copilot/${COPILOT_SID}`);
    await waitText(page, "list the demo files");
    await page.waitForSelector("[data-testid=tool-node]");
    assert.ok((await bodyText(page)).includes("reasoning · not recorded"));
    await page.close();
  });

  it("a session held by a terminal is read-only: no Take over, no composer", async () => {
    const page = await open(`/#copilot/${COPILOT_SID}`);
    await page.waitForSelector("[data-testid=readonly-note]");
    assert.equal(await page.$("[data-testid=take-over]"), null);
    assert.equal(await page.$("[data-testid=prompt]"), null);
    await page.close();
  });

  it("shows a Claude thread", async () => {
    const page = await open(`/#claude/${CLAUDE_SID}`);
    await waitText(page, "Find the demo files please");
    await waitText(page, "Looking now.");
    await page.close();
  });

  it("the title shows the session's summary, never the GUID", async () => {
    const page = await open(`/#copilot/${COPILOT_SID}`);
    await page.waitForSelector(".sticky-title h2");
    const title = await page.$eval(".sticky-title h2", (e) => e.textContent);
    assert.ok(title.includes("Demo session") && !title.includes(COPILOT_SID), title);
    await page.close();
  });
});

describe("design guideline adherence (measured, not eyeballed)", () => {
  const rgb = (hex) => { const n = parseInt(hex.slice(1), 16); return `rgb(${n >> 16}, ${(n >> 8) & 255}, ${n & 255})`; };
  const openClaude = async () => {
    const page = await open(`/#claude/${CLAUDE_SID}`);
    await page.waitForSelector("[data-testid=subagent-ref]");
    return page;
  };

  it("defines the nine tokens with the specified dark and light values", async () => {
    const page = await openClaude();
    const dark = { "--bg": "#0e1013", "--panel": "#16191e", "--fg": "#e4e6ea", "--dim": "#8b929c", "--line": "#2a2f37", "--accent": "#ff6a3d", "--user": "#1a2433", "--ok": "#3fb950", "--fail": "#f85149" };
    for (const [name, value] of Object.entries(dark)) assert.equal(await cssVar(page, name), value, `dark ${name}`);
    await page.evaluate(() => { document.documentElement.dataset.theme = "light"; });
    const light = { "--bg": "#f4f5f7", "--panel": "#ffffff", "--fg": "#1b1f24", "--dim": "#6a737d", "--line": "#d8dce1", "--accent": "#d9480f", "--user": "#e8f0fe", "--ok": "#1a7f37", "--fail": "#cf222e" };
    for (const [name, value] of Object.entries(light)) assert.equal(await cssVar(page, name), value, `light ${name}`);
    await page.close();
  });

  it("typography: 14px/1.5 base, 17px title clamped to two lines, system font", async () => {
    const page = await openClaude();
    const body = await style(page, "body", ["font-size", "line-height", "font-family"]);
    assert.equal(body["font-size"], "14px");
    assert.equal(body["line-height"], "21px");
    assert.ok(/system-ui/.test(body["font-family"]), body["font-family"]);
    const h2 = await style(page, ".sticky-title h2", ["font-size", "-webkit-line-clamp", "font-weight"]);
    assert.equal(h2["font-size"], "17px");
    assert.equal(h2["-webkit-line-clamp"], "2");
    await page.close();
  });

  it("layout: thread-main is the one scroller; sticky title and control bar bleed edge to edge", async () => {
    const page = await openClaude();
    const main = await style(page, ".thread-main", ["overflow-y", "padding", "display", "flex-direction"]);
    assert.deepEqual(main, { "overflow-y": "auto", padding: "16px 24px", display: "flex", "flex-direction": "column" });
    assert.equal((await style(page, ".content", ["overflow-y"]))["overflow-y"], "hidden", "only thread-main scrolls");
    assert.equal((await style(page, ".thread", ["max-width"]))["max-width"], "1000px");
    const title = await style(page, ".sticky-title", ["position", "top", "margin", "z-index", "border-bottom-width", "background-color"]);
    assert.deepEqual(title, { position: "sticky", top: "-16px", margin: "-16px -24px 0px", "z-index": "4", "border-bottom-width": "1px", "background-color": rgb("#0e1013") });
    const control = await style(page, ".control", ["position", "bottom", "margin", "z-index", "border-top-width", "padding"]);
    assert.deepEqual(control, { position: "sticky", bottom: "-16px", margin: "12px -24px -16px", "z-index": "3", "border-top-width": "1px", padding: "10px 24px" });
    await page.close();
  });

  it("user node: --user background, 3px accent left bar, radius 4, padding 8/12, 'user · turn N' meta", async () => {
    const page = await openClaude();
    const user = await style(page, ".node.user", ["background-color", "border-left-width", "border-left-color", "border-radius", "padding"]);
    assert.deepEqual(user, { "background-color": rgb("#1a2433"), "border-left-width": "3px", "border-left-color": rgb("#ff6a3d"), "border-radius": "4px", padding: "8px 12px" });
    assert.match(await page.$eval(".node.user .meta", (e) => e.textContent), /^user · turn 1/);
    await page.close();
  });

  it("replies rail (14px indent, 14px padding, 2px --line rule) and assistant node (--panel, 1px, 6/12, radius 4)", async () => {
    const page = await openClaude();
    const rail = await style(page, ".replies", ["margin-left", "padding-left", "border-left-width", "border-left-color"]);
    assert.deepEqual(rail, { "margin-left": "14px", "padding-left": "14px", "border-left-width": "2px", "border-left-color": rgb("#2a2f37") });
    const node = await style(page, ".node.assistant", ["background-color", "border-top-width", "border-top-color", "padding", "border-radius"]);
    assert.deepEqual(node, { "background-color": rgb("#16191e"), "border-top-width": "1px", "border-top-color": rgb("#2a2f37"), padding: "6px 12px", "border-radius": "4px" });
    assert.match(await page.$eval(".node.assistant .meta", (e) => e.textContent), /^assistant · claude-demo-1 · \d\d:\d\d:\d\d$/);
    await page.close();
  });

  it("tool node: 2px left border coloured by outcome (green when it worked)", async () => {
    const page = await openClaude();
    assert.equal(await page.$eval("[data-testid=tool-node]", (e) => e.dataset.outcome), "ok");
    const tool = await style(page, "[data-testid=tool-node]", ["border-left-width", "border-left-color", "padding-left", "margin-left"]);
    assert.deepEqual(tool, { "border-left-width": "2px", "border-left-color": rgb("#3fb950"), "padding-left": "8px", "margin-left": "8px" });
    await page.close();
  });

  it("subagent ref: one line, 2px accent left bar, --bg, right-rounded, 13px, 'view ▸'", async () => {
    const page = await openClaude();
    const ref = await style(page, "[data-testid=subagent-ref]", ["border-left-width", "border-left-color", "background-color", "border-radius", "font-size", "cursor", "margin-left", "padding"]);
    assert.deepEqual(ref, { "border-left-width": "2px", "border-left-color": rgb("#ff6a3d"), "background-color": rgb("#0e1013"), "border-radius": "0px 4px 4px 0px", "font-size": "13px", cursor: "pointer", "margin-left": "8px", padding: "3px 8px" });
    const text = await page.$eval("[data-testid=subagent-ref]", (e) => e.innerText);
    assert.ok(text.includes("explorer") && text.includes("subagent") && text.includes("view ▸"), text);
    await page.hover("[data-testid=subagent-ref]");
    assert.equal((await style(page, "[data-testid=subagent-ref]", ["background-color"]))["background-color"], rgb("#1a2433"), "hover fills --user");
    await page.close();
  });

  it("collapsible: '+' toggle, closed by default and lazy, '−' when open, keyboard and ARIA", async () => {
    const page = await openClaude();
    const head = "[data-testid=tool-head]";
    assert.equal(await page.$eval(head, (e) => e.getAttribute("role")), "button");
    assert.equal(await page.$eval(head, (e) => e.tabIndex), 0);
    assert.equal(await page.$eval(head, (e) => e.getAttribute("aria-expanded")), "false");
    assert.equal(await page.$eval(`${head} .toggle`, (e) => e.textContent), "+");
    assert.equal(await page.$(".node.tool .body"), null, "the body must not be rendered while closed");
    const glyph = await style(page, `${head} .toggle`, ["width", "color", "font-family"]);
    assert.equal(glyph.width, "16px"); assert.equal(glyph.color, rgb("#ff6a3d")); assert.ok(/mono|Consolas|Menlo/i.test(glyph["font-family"]));
    await page.focus(head);
    await page.keyboard.press("Enter");
    await page.waitForSelector(".node.tool .body");
    assert.equal(await page.$eval(`${head} .toggle`, (e) => e.textContent), "−");
    assert.equal(await page.$eval(head, (e) => e.getAttribute("aria-expanded")), "true");
    const pre = await style(page, ".node.tool .body pre", ["background-color", "color", "font-size", "border-radius", "max-height"]);
    assert.deepEqual(pre, { "background-color": rgb("#0b0d10"), color: rgb("#d6d9de"), "font-size": "12px", "border-radius": "4px", "max-height": "360px" });
    await page.keyboard.press("Space");
    await page.waitForFunction(() => !document.querySelector(".node.tool .body"));
    await page.close();
  });

  it("controls: shared look (--panel, 1px --line, radius 4, 5/8 padding); hover turns the border accent", async () => {
    const page = await openClaude();
    const sel = "[data-testid=details-btn]";
    const idle = await style(page, sel, ["background-color", "border-top-color", "border-top-width", "border-radius", "padding", "color"]);
    assert.deepEqual(idle, { "background-color": rgb("#16191e"), "border-top-color": rgb("#2a2f37"), "border-top-width": "1px", "border-radius": "4px", padding: "5px 8px", color: rgb("#e4e6ea") });
    await page.hover(sel);
    assert.equal((await style(page, sel, ["border-top-color"]))["border-top-color"], rgb("#ff6a3d"));
    await page.close();
  });

  it("stats line (accent, 13px), meta line (single line, ellipsis) and action row", async () => {
    const page = await openClaude();
    const stats = await style(page, "[data-testid=header-stats]", ["color", "font-size"]);
    assert.deepEqual(stats, { color: rgb("#ff6a3d"), "font-size": "13px" });
    assert.match(await page.$eval("[data-testid=header-stats]", (e) => e.textContent), /\d+ in \/ \d+ out \/ \d+ cache-read/);
    const meta = await style(page, ".sticky-title .meta", ["white-space", "text-overflow", "font-size"]);
    assert.deepEqual(meta, { "white-space": "nowrap", "text-overflow": "ellipsis", "font-size": "12px" });
    const actions = await page.$eval(".row-actions", (e) => e.innerText);
    for (const t of ["Export .md", "Pin", "Show details", "live refresh"]) assert.ok(actions.includes(t), `${t} in: ${actions}`);
    await page.close();
  });

  it("live badge: idle (amber), live (hollow green ring), working (pulsing green dot) with tooltips", async () => {
    const page = await open(`/#claude/${CLAUDE_SID}`);
    await page.waitForSelector("[data-testid=live-badge]");
    const idle = await page.$eval(".sticky-title [data-testid=live-badge]", (e) => ({ state: e.dataset.state, title: e.title, color: getComputedStyle(e).color, dot: getComputedStyle(e.querySelector(".dot")).backgroundColor }));
    assert.equal(idle.state, "idle"); assert.match(idle.title, /^Idle - closed or inactive for 2h\+/);
    assert.equal(idle.color, rgb("#d9a441")); assert.equal(idle.dot, rgb("#f0c36d"));
    await page.close();
    const liveSession = await open(`/#copilot/${COPILOT_SID}`);
    await liveSession.waitForSelector(".sticky-title [data-testid=live-badge]");
    const live = await liveSession.$eval(".sticky-title [data-testid=live-badge]", (e) => ({ state: e.dataset.state, title: e.title, ring: getComputedStyle(e.querySelector(".dot")).borderTopWidth, fill: getComputedStyle(e.querySelector(".dot")).backgroundColor }));
    assert.equal(live.state, "live"); assert.match(live.title, /^Live - open, waiting/);
    assert.equal(live.ring, "2px"); assert.equal(live.fill, "rgba(0, 0, 0, 0)");
    await liveSession.close();
    const working = await open(`/#claude/${LONG_LIVE_SID}`);
    await working.waitForSelector(".sticky-title [data-testid=live-badge]");
    const w = await working.$eval(".sticky-title [data-testid=live-badge]", (e) => ({ state: e.dataset.state, title: e.title, anim: getComputedStyle(e.querySelector(".dot")).animationName, dur: getComputedStyle(e.querySelector(".dot")).animationDuration }));
    assert.equal(w.state, "working"); assert.match(w.title, /^Working - wrote events in the last minute/);
    assert.equal(w.anim, "pulse"); assert.equal(w.dur, "1.2s");
    await working.close();
  });

  it("side panel: 46% default (340 to 720 px), 6px resizer, sticky head, 34px rail when collapsed", async () => {
    const page = await openClaude();
    await click(page, "[data-testid=side-rail]");
    await page.waitForSelector("[data-testid=side-panel]");
    const layout = await page.$eval("[data-testid=thread-layout]", (e) => e.clientWidth);
    const width = await page.$eval("[data-testid=side-panel]", (e) => Math.round(e.getBoundingClientRect().width));
    const want = Math.min(Math.max(Math.round(layout * 0.46), 340), 720);
    assert.ok(Math.abs(width - want) <= 2, `default width ${width}, expected ${want}`);
    assert.equal((await style(page, "[data-testid=side-resizer]", ["width", "cursor", "touch-action"])).width, "6px");
    assert.deepEqual(await style(page, ".side-head", ["position", "top", "z-index"]), { position: "sticky", top: "0px", "z-index": "1" });
    assert.ok((await page.$eval(".side-head", (e) => e.innerText)).includes("Subagents & child sessions (1)"));
    await click(page, "[data-testid=side-collapse]");
    await page.waitForSelector("[data-testid=side-rail]");
    const rail = await style(page, "[data-testid=side-rail]", ["width", "writing-mode", "color"]);
    assert.deepEqual(rail, { width: "34px", "writing-mode": "vertical-rl", color: rgb("#ff6a3d") });
    await page.close();
  });

  it("permission mode: green 'Manual', bright orange 'Allow all' with black text, unselected dimmed", async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=mode-manual]");
    const manual = await style(page, "[data-testid=mode-manual]", ["background-color", "color", "opacity"]);
    assert.deepEqual(manual, { "background-color": rgb("#3fb950"), color: "rgb(255, 255, 255)", opacity: "1" });
    assert.ok(Number((await style(page, "[data-testid=mode-allow-all]", ["opacity"])).opacity) < 1, "the unselected button is dimmed");
    await click(page, "[data-testid=mode-allow-all]");
    await page.waitForFunction(() => document.querySelector("[data-testid=mode-allow-all]").getAttribute("aria-pressed") === "true");
    const allow = await style(page, "[data-testid=mode-allow-all]", ["background-color", "color", "opacity"]);
    assert.deepEqual(allow, { "background-color": rgb("#ff8c00"), color: "rgb(0, 0, 0)", opacity: "1" });
    assert.ok(Number((await style(page, "[data-testid=mode-manual]", ["opacity"])).opacity) < 1);
    // The session now carries the bright orange chip, in the title and in the list.
    await page.waitForSelector("[data-testid=auto-chip]");
    const chip = await style(page, "[data-testid=auto-chip]", ["background-color", "color", "font-weight"]);
    assert.deepEqual(chip, { "background-color": rgb("#ff8c00"), color: "rgb(0, 0, 0)", "font-weight": "700" });
    await page.waitForFunction(() => [...document.querySelectorAll(".row .chip.auto")].some((c) => /Allow all/.test(c.textContent)), { timeout: 15000 });
    await click(page, "[data-testid=mode-manual]");
    await page.waitForFunction(() => !document.querySelector("[data-testid=auto-chip]"), { timeout: 15000 });
    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    await page.close();
  });
});

describe("subagent refs and the side panel", () => {
  const panelWidth = (page) => page.$eval("[data-testid=side-panel]", (e) => Math.round(e.getBoundingClientRect().width));
  const handle = async (page) => { const b = await (await page.$("[data-testid=side-resizer]")).boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };
  const dragTo = async (page, toX) => {
    const { x, y } = await handle(page);
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(toX, y, { steps: 6 }); await page.mouse.up();
    await sleep(150);
  };
  const openClaude = async () => { const page = await open(`/#claude/${CLAUDE_SID}`); await page.waitForSelector("[data-testid=subagent-ref]"); return page; };

  it("the panel is closed by default: a 34px rail that shows the count, and no panel", async () => {
    const page = await openClaude();
    await page.waitForSelector("[data-testid=side-rail]");
    assert.equal(await page.$("[data-testid=side-panel]"), null);
    assert.equal(await page.$("[data-testid=side-entry]"), null);
    const rail = await page.$eval("[data-testid=side-rail]", (e) => ({ text: e.innerText, width: Math.round(e.getBoundingClientRect().width) }));
    assert.equal(rail.width, 34);
    assert.ok(rail.text.includes("Subagents & child sessions (1)"), rail.text);
    await page.close();
  });

  it("the call stays inline as a one-line ref; the entry is collapsed until asked for", async () => {
    const page = await openClaude();
    await click(page, "[data-testid=side-rail]");
    await page.waitForSelector("[data-testid=side-entry]");
    assert.equal(await page.$$eval("[data-testid=subagent-ref]", (r) => r.length), 1);
    assert.ok(!(await bodyText(page)).includes("found it in the subagent"), "the subagent's output must not be dumped into the canvas or an unopened entry");
    await page.close();
  });

  it("clicking the ref opens the entry: prompt, the subagent's replies, focus style, scrolled into view", async () => {
    const page = await openClaude();
    await click(page, "[data-testid=subagent-ref]");
    await waitText(page, "found it in the subagent");
    const entry = await page.$eval("[data-testid=side-entry]", (e) => ({ text: e.innerText, focus: e.classList.contains("focus"), shadow: getComputedStyle(e).boxShadow }));
    assert.ok(entry.focus, "the entry takes the focus style");
    assert.ok(entry.shadow.includes("inset") && entry.shadow.includes("255, 106, 61"), `3px inset accent bar: ${entry.shadow}`);
    assert.ok(/prompt/i.test(entry.text) && entry.text.includes("Dig deeper"), entry.text);
    assert.ok(entry.text.includes("explorer"), entry.text);
    await page.close();
  });

  it("a collapsed panel is a rail; clicking a ref (or the rail) reopens it; the choice is remembered", async () => {
    const page = await openClaude();
    await page.waitForSelector("[data-testid=side-rail]"); // closed by default
    await click(page, "[data-testid=subagent-ref]"); // a ref opens it
    await page.waitForSelector("[data-testid=side-panel]");
    await page.reload();
    await page.waitForSelector("[data-testid=side-panel]"); // an explicit open is remembered
    await click(page, "[data-testid=side-collapse]");
    await page.waitForSelector("[data-testid=side-rail]");
    await page.reload();
    await page.waitForSelector("[data-testid=side-rail]"); // and so is closing it
    await click(page, "[data-testid=subagent-ref]");
    await page.waitForSelector("[data-testid=side-panel]");
    await waitText(page, "found it in the subagent");
    await page.keyboard.press("Escape");
    await page.waitForSelector("[data-testid=side-rail]");
    await click(page, "[data-testid=side-rail]");
    await page.waitForSelector("[data-testid=side-panel]");
    await page.close();
  });

  it("expand all / collapse all, and the empty state for a session with no subagents", async () => {
    const page = await openClaude();
    await click(page, "[data-testid=side-rail]");
    await page.waitForSelector("[data-testid=side-panel]");
    await page.evaluate(() => [...document.querySelectorAll(".side-head button")].find((b) => b.textContent === "expand all").click());
    await waitText(page, "found it in the subagent");
    await page.evaluate(() => [...document.querySelectorAll(".side-head button")].find((b) => b.textContent === "collapse all").click());
    await page.waitForFunction(() => !document.body.innerText.includes("found it in the subagent"));
    await page.close();
    const none = await open(`/#claude/22222222-2222-4222-8222-222222222222`);
    await click(none, "[data-testid=side-rail]");
    await none.waitForSelector("[data-testid=side-panel]");
    assert.ok((await bodyText(none)).includes("No subagent calls in this session"));
    await none.close();
  });

  it("drag the resizer: left = wider, clamped to 260 px .. 85% of the window; double-click resets; remembered", async () => {
    const page = await openClaude();
    await click(page, "[data-testid=side-rail]");
    await page.waitForSelector("[data-testid=side-panel]");
    const start = await panelWidth(page);
    await dragTo(page, (await handle(page)).x - 150);
    assert.ok((await panelWidth(page)) > start + 120);
    await dragTo(page, (await page.evaluate(() => window.innerWidth)) - 2);
    assert.equal(await panelWidth(page), 260);
    await dragTo(page, 2);
    assert.ok((await panelWidth(page)) <= Math.floor((await page.evaluate(() => window.innerWidth)) * 0.85) + 1);
    const at = await handle(page);
    await page.mouse.click(at.x, at.y, { count: 2 });
    await sleep(150);
    assert.ok(Math.abs((await panelWidth(page)) - start) <= 2, "double-click returns to the default");
    await dragTo(page, (await handle(page)).x - 100);
    const remembered = await panelWidth(page);
    await page.reload();
    await page.waitForSelector("[data-testid=side-panel]");
    assert.equal(await panelWidth(page), remembered);
    await page.close();
  });

  it("refs are keyboard operable", async () => {
    const page = await openClaude();
    await page.focus("[data-testid=subagent-ref]");
    await page.keyboard.press("Enter");
    await waitText(page, "found it in the subagent");
    await page.close();
  });
});

describe("live threads follow the conversation", () => {
  const atBottom = (page) => page.$eval("[data-testid=thread-main]", (e) => e.scrollHeight - e.scrollTop - e.clientHeight <= 4);
  const longLivePath = `${E2E_ROOT}/claude/projects/-work-claude-demo/${LONG_LIVE_SID}.jsonl`;
  const message = (n, text) => JSON.stringify({ type: "assistant", timestamp: new Date().toISOString(), uuid: `u-new-${n}`, cwd: "/work/claude-demo", message: { id: `new-${n}`, role: "assistant", model: "claude-demo-1", content: [{ type: "text", text }] } }) + "\n";

  it("a live session opens scrolled to the newest message; an idle one opens at the top", async () => {
    const live = await open(`/#claude/${LONG_LIVE_SID}`);
    await waitText(live, "Step 60 of 60");
    await sleep(300);
    assert.ok(await atBottom(live), "live thread should be at the bottom");
    assert.equal(await live.$eval("[data-testid=live-toggle]", (e) => e.checked), true, "live refresh is on for a live session");
    await live.close();
    const idle = await open(`/#claude/${LONG_IDLE_SID}`);
    await waitText(idle, "Step 60 of 60");
    await sleep(300);
    assert.equal(await idle.$eval("[data-testid=thread-main]", (e) => e.scrollTop), 0);
    assert.equal(await idle.$eval("[data-testid=live-toggle]", (e) => e.checked), false);
    await idle.close();
  });

  it("new output arrives on its own and the page jumps to it, even if you had scrolled up", async () => {
    const page = await open(`/#claude/${LONG_LIVE_SID}`);
    await waitText(page, "Step 60 of 60");
    await page.$eval("[data-testid=thread-main]", (e) => { e.scrollTop = 0; });
    assert.equal(await atBottom(page), false);
    appendFileSync(longLivePath, message(1, "LATEST MARKER ONE"));
    await waitText(page, "LATEST MARKER ONE", 20000);
    await page.waitForFunction(() => { const e = document.querySelector("[data-testid=thread-main]"); return e.scrollHeight - e.scrollTop - e.clientHeight <= 4; }, { timeout: 5000 });
    await page.close();
  });
});

describe("session details and statistics", () => {
  it("totals include subagent work: header line, rollup note, per-model table", async () => {
    const page = await open(`/#claude/${CLAUDE_SID}`);
    await page.waitForSelector("[data-testid=header-stats]");
    assert.match(await page.$eval("[data-testid=header-stats]", (e) => e.textContent), /24 in \/ 16 out/);
    await click(page, "[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=details-panel]");
    assert.equal(await page.$eval("[data-testid=details-btn]", (e) => e.textContent), "Hide details");
    const note = await page.$eval("[data-testid=rollup-note]", (e) => e.textContent);
    assert.ok(/1 message/.test(note) && /from 1 subagent/.test(note), note);
    const stats = await page.$eval("[data-testid=stats-grid]", (e) => e.innerText);
    for (const t of ["24", "16"]) assert.ok(stats.includes(t), stats);
    const table = await page.$eval("[data-testid=model-table]", (e) => e.innerText);
    assert.ok(table.includes("claude-demo-1") && /Calls/.test(table), table);
    const box = await style(page, "[data-testid=details-panel]", ["max-height", "overflow-y", "font-size", "background-color"]);
    assert.deepEqual(box, { "max-height": "300px", "overflow-y": "auto", "font-size": "12px", "background-color": rgb2("#16191e") });
    await click(page, "[data-testid=details-btn]");
    await page.waitForFunction(() => !document.querySelector("[data-testid=details-panel]"));
    await page.close();
  });

  it("lists files created or modified, and writes to outside systems (Jira-style, git push)", async () => {
    const page = await open(`/#claude/${WRITES_SID}`);
    await page.waitForSelector("[data-testid=header-stats]");
    const actions = await page.$eval(".row-actions", (e) => e.innerText);
    assert.ok(/2 files changed/.test(actions) && /external write/.test(actions), actions);
    await click(page, "[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=changes-files]");
    const files = await page.$$eval("[data-testid=file-row]", (rows) => rows.map((r) => ({ cls: r.className, text: r.innerText })));
    assert.ok(files.some((f) => f.cls.includes("created") && f.text.includes("new_module.py")), JSON.stringify(files));
    assert.ok(files.some((f) => f.cls.includes("modified") && f.text.includes("main.py")), JSON.stringify(files));
    const external = await page.$eval("[data-testid=changes-external]", (e) => e.innerText);
    assert.ok(external.includes("tracker") && external.includes("createIssue") && external.includes("summary: Fix login"), external);
    assert.ok(external.includes("git push") && external.includes("git push origin main"), external);
    assert.ok(/1 read-only call/.test(external), external);
    assert.ok(!external.includes("getIssue"), "reads are counted, not listed");
    const shell = await page.$eval("[data-testid=changes-shell]", (e) => e.innerText);
    assert.ok(shell.includes("echo x > notes.txt"), shell);
    await page.close();
  });

  it("a session that changed nothing says so", async () => {
    const page = await open(`/#claude/22222222-2222-4222-8222-222222222222`);
    await click(page, "[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=changes-files]");
    assert.ok((await bodyText(page)).includes("No files were written or edited."));
    assert.ok((await bodyText(page)).includes("Nothing was written to an outside system."));
    await page.close();
  });
});

describe("copy buttons", () => {
  const copyFrom = async (page, card) => {
    await page.hover(card);
    await page.click(`${card} [data-testid=copy]`);
    await page.waitForFunction((sel) => /Copied/.test(document.querySelector(`${sel} [data-testid=copy]`).textContent), {}, card);
  };

  it("copies your message, an agent reply and a tool call (without expanding it)", async () => {
    const page = await open(`/#claude/${CLAUDE_SID}`);
    await page.waitForSelector("[data-testid=user-node]");
    await copyFrom(page, "[data-testid=user-node]");
    assert.equal(await clipboard(page), "Find the demo files please");
    await copyFrom(page, "[data-testid=assistant-node]");
    assert.equal(await clipboard(page), "Looking now.");
    await copyFrom(page, "[data-testid=tool-node]");
    const tool = await clipboard(page);
    assert.ok(tool.includes("Bash: List the folder") && tool.includes('"command": "ls"') && tool.includes("Result:"), tool);
    assert.equal(await page.$(".node.tool .body"), null, "copying must not expand the tool node");
    await page.close();
  });

  it("copies the command on a permission card", async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=prompt]");
    await page.type("[data-testid=prompt]", "push it");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=permission-card]");
    await copyFrom(page, "[data-testid=permission-card]");
    assert.equal(await clipboard(page), "git push origin main");
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Deny").click());
    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    await page.close();
  });
});

describe("messages during a running turn", () => {
  // The scripted turn stays "working" while its permission card waits.
  const running = async ({ steer, sendStatus = 200 }) => {
    const page = await open(`/#fake/${FAKE_SID}`);
    const sent = [];
    let first = true;
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (path === "/api/providers") return req.respond({ status: 200, contentType: "application/json", body: JSON.stringify({ providers: [{ id: "fake", capabilities: { steer } }] }) });
      if (path.endsWith("/send") && !first) {
        sent.push(JSON.parse(req.postData()));
        return req.respond({ status: sendStatus, contentType: "application/json", body: JSON.stringify(sendStatus === 200 ? { ok: true } : { detail: "not now" }) });
      }
      if (path.endsWith("/send")) first = false;
      return req.continue();
    });
    await page.reload();
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=prompt]");
    await page.type("[data-testid=prompt]", "push it");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=working]");
    await page.type("[data-testid=prompt]", "also run the tests");
    return { page, sent };
  };
  const box = (page) => page.$eval("[data-testid=prompt]", (e) => e.value);
  const finish = async (page) => {
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Deny").click());
    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    await page.close();
  };

  it("steers, and says the message is on its way", async () => {
    const { page, sent } = await running({ steer: true });
    await page.waitForFunction(() => document.querySelector("[data-testid=send]").textContent === "Steer");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=steer-waiting]");
    assert.equal(sent[0].steer, true);
    assert.equal(sent[0].prompt, "also run the tests");
    assert.equal(await box(page), "");
    await finish(page);
  });

  it("keeps the message in the box when it is refused", async () => {
    const { page } = await running({ steer: true, sendStatus: 409 });
    await click(page, "[data-testid=send]");
    await page.waitForFunction(() => document.body.innerText.includes("not now"));
    assert.equal(await box(page), "also run the tests");
    await finish(page);
  });

  it("an agent that cannot steer: Send waits, and nothing is lost", async () => {
    const { page, sent } = await running({ steer: false });
    assert.equal(await page.$eval("[data-testid=send]", (e) => e.disabled), true);
    await page.focus("[data-testid=prompt]");
    await page.keyboard.down("Control");
    await page.keyboard.press("Enter");
    await page.keyboard.up("Control");
    await sleep(300);
    assert.equal(sent.length, 0);
    assert.equal(await box(page), "also run the tests");
    await finish(page);
  });
});

describe("permission cards follow the design", () => {
  it("amber border normally, red for protected operations with a red explanation; buttons coloured", async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=prompt]");
    await page.type("[data-testid=prompt]", "push it");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=permission-card]");
    const perm = await style(page, "[data-testid=permission-card]", ["border-top-color", "border-top-width", "border-radius", "padding", "background-color"]);
    assert.equal(perm["border-top-color"], rgb2("#f85149"), "git push is protected, so the border is red");
    assert.deepEqual({ w: perm["border-top-width"], r: perm["border-radius"], p: perm.padding, bg: perm["background-color"] }, { w: "1px", r: "4px", p: "8px 12px", bg: rgb2("#0e1013") });
    const text = await page.$eval("[data-testid=permission-card]", (e) => e.innerText);
    assert.ok(text.includes("⚠ Permission requested") && text.includes("Protected operation") && text.includes("Allow once") && text.includes("Deny") && text.includes("Details"), text);
    assert.ok(!text.includes("for this session"));
    const buttons = await page.$$eval(".perm .actions button", (bs) => bs.map((b) => [b.textContent, getComputedStyle(b).color]));
    assert.deepEqual(buttons.slice(0, 2).map((b) => b[1]), [rgb2("#3fb950"), rgb2("#f85149")]);
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Details").click());
    await page.waitForFunction(() => document.querySelector(".perm").innerText.includes('"protected": true'));
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Deny").click());
    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    await page.close();
  });
});

describe("new session dialog", () => {
  const openDialog = async () => {
    const page = await open();
    await click(page, "[data-testid=new-session-btn]");
    await page.waitForSelector("[data-testid=ns-provider]");
    await page.select("[data-testid=ns-provider]", "fake");
    return page;
  };
  const status = (page) => page.$eval("[data-testid=ns-folder-status]", (e) => e.innerText);
  const typeFolder = async (page, text) => {
    await page.focus("[data-testid=ns-cwd]");
    await page.$eval("[data-testid=ns-cwd]", (el) => el.select());
    await page.keyboard.press("Backspace");
    await page.type("[data-testid=ns-cwd]", text);
  };

  it("explains why a folder is not usable, in words (not just '400')", async () => {
    const page = await openDialog();
    await typeFolder(page, "/definitely/not/here");
    await page.waitForFunction(() => /does not exist/.test(document.querySelector("[data-testid=ns-folder-status]").innerText));
    assert.equal(await page.$eval("[data-testid=ns-create]", (b) => b.disabled), true, "Create must wait for a valid folder");
    await typeFolder(page, "relative/dir");
    await page.waitForFunction(() => /full path/.test(document.querySelector("[data-testid=ns-folder-status]").innerText));
    await page.close();
  });

  it("accepts ~ and a pasted quoted path, and shows the resolved folder", async () => {
    const page = await openDialog();
    await typeFolder(page, "~");
    await page.waitForFunction(() => /^✓ \//.test(document.querySelector("[data-testid=ns-folder-status]").innerText));
    assert.ok(!(await status(page)).includes("~"), "the ~ should be shown expanded");
    await typeFolder(page, `"${tmpdir()}"`);
    await page.waitForFunction(() => document.querySelector("[data-testid=ns-folder-status]").innerText.startsWith("✓"));
    await page.waitForFunction(() => !document.querySelector("[data-testid=ns-create]").disabled); // the tick may still be the previous folder's
    await page.close();
  });

  it("Browse… fills the folder from the Finder choice", async () => {
    const page = await openDialog();
    await click(page, "[data-testid=ns-browse]");
    await page.waitForFunction(() => document.querySelector("[data-testid=ns-cwd]").value.length > 0);
    await page.waitForFunction(() => document.querySelector("[data-testid=ns-folder-status]").innerText.startsWith("✓"));
    await page.close();
  });

  it("models come from a dropdown, with Effort offered only for models that support it", async () => {
    const page = await openDialog();
    await page.waitForSelector("[data-testid=ns-model]");
    const options = await page.$$eval("[data-testid=ns-model] option", (os) => os.map((o) => o.textContent));
    assert.deepEqual(options, ["Default model", "Small and fast", "Large and careful"]);
    assert.equal(await page.$("[data-testid=ns-effort]"), null);
    await page.select("[data-testid=ns-model]", "m-small");
    await page.waitForSelector("[data-testid=ns-effort]");
    await page.select("[data-testid=ns-model]", "m-large");
    await page.waitForFunction(() => !document.querySelector("[data-testid=ns-effort]"));
    await page.close();
  });
});

describe("terminal-held sessions name the holder", () => {
  it("the read-only banner says which terminal holds the session", async () => {
    const page = await open(`/#copilot/${COPILOT_SID}`);
    await page.waitForSelector("[data-testid=holder]");
    assert.match(await page.$eval("[data-testid=holder]", (e) => e.textContent), /pid 1\b/);
    await page.close();
  });
});

describe("frozen header control row", () => {
  const LONG_TITLE_SID = "88888888-8888-4888-8888-888888888888"; // its title wraps past two lines
  const scrollFar = (page) => page.$eval("[data-testid=thread-main]", (e) => { e.scrollTop = e.scrollHeight / 2; });
  // Geometry of the frozen header, its action row and the details button, relative to the viewport.
  const geometry = (page) => page.evaluate(() => {
    const box = (sel) => document.querySelector(sel).getBoundingClientRect();
    const main = document.querySelector("[data-testid=thread-main]").getBoundingClientRect();
    const title = box(".sticky-title"), h2 = box(".sticky-title h2"), actions = box(".sticky-title .row-actions"), btn = box("[data-testid=details-btn]");
    return { mainTop: main.top, titleTop: title.top, titleBottom: title.bottom, h2Height: h2.height, actionsTop: actions.top, actionsBottom: actions.bottom, btnTop: btn.top, btnBottom: btn.bottom, viewport: window.innerHeight };
  });

  async function checkFrozen(sid) {
    const page = await open(`/#claude/${sid}`);
    await waitText(page, "Step 60 of 60");
    const before = await geometry(page);
    await scrollFar(page);
    await sleep(100);
    assert.ok((await page.$eval("[data-testid=thread-main]", (e) => e.scrollTop)) > 500, "the conversation scrolled far");
    const g = await geometry(page);
    // Pinned to the top of the scroller, and the action row ends the same sticky block (no gap, no overlap).
    assert.ok(Math.abs(g.titleTop - g.mainTop) <= 1, `title sticks at the top: ${g.titleTop} vs ${g.mainTop}`);
    assert.ok(g.actionsTop >= g.titleTop && g.actionsBottom <= g.titleBottom, "action row is inside the frozen block");
    assert.ok(g.btnTop >= g.mainTop && g.btnBottom <= g.viewport, "buttons are inside the viewport");
    assert.ok(g.titleBottom - g.actionsBottom < 16, `row is directly above the title's bottom edge: ${g.titleBottom - g.actionsBottom}`);
    // The frozen block has the same height before and after scrolling: content never sits behind a gap.
    assert.ok(Math.abs(g.titleBottom - g.titleTop - (before.titleBottom - before.titleTop)) <= 1, "height unchanged");
    // The first conversation node under the header is covered by nothing but the header itself.
    const covered = await page.evaluate(() => {
      const { bottom, left, width } = document.querySelector(".sticky-title").getBoundingClientRect();
      const el = document.elementFromPoint(left + width / 2, bottom + 2);
      return !!el?.closest(".sticky-title");
    });
    assert.equal(covered, false, "content directly under the header is visible");
    const above = await page.evaluate(() => {
      const { bottom, left, width } = document.querySelector(".sticky-title").getBoundingClientRect();
      return !!document.elementFromPoint(left + width / 2, bottom - 2)?.closest(".sticky-title");
    });
    assert.equal(above, true, "the header covers what scrolls beneath it");
    // Details: clickable at this scroll position, and the panel scrolls with the conversation.
    await page.click("[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=details-panel]");
    const panel = await page.$eval("[data-testid=details-panel]", (e) => ({ maxHeight: getComputedStyle(e).maxHeight, inHeader: !!e.closest(".sticky-title") }));
    assert.deepEqual(panel, { maxHeight: "300px", inHeader: true }, "the panel hangs off the frozen header");
    // It is visible right now, without scrolling up: its top edge is the header's bottom edge, inside the window.
    const seen = await page.evaluate(() => { const c = document.querySelector(".details-card").getBoundingClientRect(); const h = document.querySelector(".sticky-title").getBoundingClientRect(); return { gap: c.top - h.bottom, inView: c.top >= 0 && c.top < window.innerHeight, over: document.elementFromPoint(c.left + c.width / 2, c.top + 30)?.closest(".details-card") !== null }; });
    assert.ok(seen.gap >= 0 && seen.gap <= 10 && seen.inView && seen.over, JSON.stringify(seen));
    // It reads as its own card: a clear border, a shadow and a title bar, distinct from the thread behind it.
    const card = await page.$eval(".details-card", (e) => { const cs = getComputedStyle(e); return { border: cs.borderTopWidth, color: cs.borderTopColor, shadow: cs.boxShadow !== "none", bar: e.querySelector(".details-bar").innerText }; });
    assert.equal(card.border, "2px"); assert.equal(card.color, "rgb(255, 106, 61)"); assert.ok(card.shadow);
    assert.ok(card.bar.includes("Session details") && card.bar.includes("Esc to close"), card.bar);
    await page.keyboard.press("Escape");
    await page.waitForSelector("[data-testid=details-panel]", { hidden: true });
    await page.click("[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=details-panel]");
    assert.equal(await page.$eval("[data-testid=details-btn]", (e) => e.textContent), "Hide details");
    await page.$eval("[data-testid=thread-main]", (e) => { e.scrollTop = 0; });
    await sleep(100);
    const open0 = await page.evaluate(() => ({ title: document.querySelector(".sticky-title").getBoundingClientRect().bottom, panel: document.querySelector("[data-testid=details-panel]").getBoundingClientRect().top }));
    assert.ok(open0.panel - open0.title >= 0 && open0.panel - open0.title <= 60, "the card stays right under the header at the top of the page too");
    await page.click("[data-testid=details-close]"); // the title bar's close button works too
    await page.waitForSelector("[data-testid=details-panel]", { hidden: true });
    await page.click("[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=details-panel]");
    await page.click("[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=details-panel]", { hidden: true });
    await page.close();
    return g;
  }

  it("action buttons stay in view right under the title while the conversation scrolls", async () => {
    await checkFrozen(LONG_IDLE_SID);
  });

  it("a title clamped to two lines keeps the row flush under it", async () => {
    const g = await checkFrozen(LONG_TITLE_SID);
    assert.ok(g.h2Height > 30 && g.h2Height < 50, `two lines of title: ${g.h2Height}`);
  });

  it("light theme: the frozen header has an opaque background and a divider", async () => {
    const page = await open(`/#claude/${LONG_IDLE_SID}`);
    await waitText(page, "Step 60 of 60");
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
    const t = await style(page, ".sticky-title", ["background-color", "border-bottom-width"]);
    assert.equal(t["border-bottom-width"], "1px");
    assert.notEqual(t["background-color"], "rgba(0, 0, 0, 0)");
    await page.close();
  });
});

describe("settings bar next to the composer", () => {
  const openControlled = async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("session-settings:")).forEach((k) => localStorage.removeItem(k)));
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=settings-bar]");
    return page;
  };
  // The scripted session is shared by the whole run: hand it back so the next test can take it over.
  const finish = async (page) => {
    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    await page.close();
  };
  const options = (page, key) => page.$$eval(`[data-testid=setting-${key}] option`, (os) => os.map((o) => o.textContent));
  const denyCard = async (page) => {
    await page.waitForSelector("[data-testid=permission-card]");
    const text = await page.$eval("[data-testid=permission-card]", (e) => e.innerText);
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Deny").click());
    await page.waitForFunction(() => !document.querySelector("[data-testid=permission-card]"));
    return text;
  };

  it("offers Model, Thinking level and Context size from the catalog, all on Default", async () => {
    const page = await openControlled();
    assert.deepEqual(await options(page, "model"), ["Default", "Small and fast", "Large and careful"]);
    assert.deepEqual(await options(page, "effort"), ["Default", "Low", "High"]);
    assert.deepEqual(await options(page, "tier"), ["Default", "Long context"]);
    const labels = await page.$$eval(".settings-label", (es) => es.map((e) => e.textContent));
    assert.deepEqual(labels, ["Model", "Thinking level", "Context size"]);
    for (const key of ["model", "effort", "tier"]) assert.equal(await page.$eval(`[data-testid=setting-${key}]`, (e) => e.value), "");
    assert.equal(await page.$eval("[data-testid=setting-effort]", (e) => getComputedStyle(e).fontSize), "12px");
    assert.equal(await page.$eval(".settings-label", (e) => getComputedStyle(e).fontSize), "11px");
    await finish(page);
  });

  it("sends the choices with the message and remembers them per session", async () => {
    const page = await openControlled();
    await page.select("[data-testid=setting-model]", "m-large");
    await page.select("[data-testid=setting-tier]", "long_context");
    await page.type("[data-testid=prompt]", "with options");
    await click(page, "[data-testid=send]");
    const card = await denyCard(page);
    assert.ok(card.includes("model=m-large tier=long_context"), card);
    await page.reload();
    await page.waitForSelector("[data-testid=settings-bar]");
    await page.waitForFunction(() => document.querySelector("[data-testid=setting-model]").value === "m-large");
    assert.equal(await page.$eval("[data-testid=setting-tier]", (e) => e.value), "long_context");
    await page.select("[data-testid=setting-model]", "");
    await page.select("[data-testid=setting-tier]", "");
    await page.type("[data-testid=prompt]", "plain");
    await click(page, "[data-testid=send]");
    assert.ok(/publish \[\]/.test(await denyCard(page)), "Default sends nothing");
    await finish(page);
  });

  it("disables a setting the chosen model does not offer, and says why", async () => {
    const page = await openControlled();
    await page.select("[data-testid=setting-tier]", "long_context");
    await page.select("[data-testid=setting-model]", "m-small");
    const tier = await page.$eval("[data-testid=setting-tier]", (e) => ({ disabled: e.disabled, title: e.title, value: e.value }));
    assert.equal(tier.disabled, true);
    assert.equal(tier.value, "", "a choice the model cannot take is dropped, not sent");
    assert.ok(/this model offers no choice of context sizes/i.test(tier.title), tier.title);
    assert.equal(await page.$eval("[data-testid=setting-effort]", (e) => e.disabled), false);
    await finish(page);
  });
});

describe("subagent live state (green glowing dot, not orange)", () => {
  const agentFile = (id) => `${E2E_ROOT}/claude/projects/-work-claude-demo/${LONG_LIVE_SID}/subagents/agent-${id}.jsonl`;
  const touch = (id, secondsAgo) => { const t = new Date(Date.now() - secondsAgo * 1000); utimesSync(agentFile(id), t, t); };
  const badge = (page, scope) => page.$eval(scope, (e) => { const b = e.querySelector("[data-testid=live-badge]"); const dot = b.querySelector(".dot"); const d = getComputedStyle(dot); return { state: b.dataset.state, color: getComputedStyle(b).color, fill: d.backgroundColor, ring: d.borderTopWidth, anim: d.animationName }; });
  const openPanel = async () => { const page = await open(`/#claude/${LONG_LIVE_SID}`); await click(page, "[data-testid=side-rail]"); await page.waitForSelector("[data-testid=side-entry]"); return page; };

  it("a running background agent shows the green, pulsing dot (its call only said 'launched')", async () => {
    touch("agentrun", 5);
    const page = await openPanel();
    const entries = await page.$$("[data-testid=side-entry]");
    assert.equal(entries.length, 2);
    const run = await entries[0].evaluate((e) => ({ name: e.querySelector("b").textContent, state: e.querySelector("[data-testid=live-badge]").dataset.state }));
    assert.deepEqual(run, { name: "builder", state: "working" });
    const dot = await page.$eval("[data-testid=side-entry] [data-testid=live-badge]", (b) => { const d = getComputedStyle(b.querySelector(".dot")); return { fill: d.backgroundColor, anim: d.animationName, dur: d.animationDuration }; });
    assert.deepEqual(dot, { fill: "rgb(63, 185, 80)", anim: "pulse", dur: "1.2s" });
    assert.notEqual(dot.fill, "rgb(240, 195, 109)", "never the idle amber dot");
    await page.close();
  });

  it("a finished agent is idle (amber), and the ref in the thread matches the entry", async () => {
    touch("agentrun", 5);
    const page = await openPanel();
    const done = await page.$$eval("[data-testid=side-entry]", (es) => { const e = es[1]; const b = e.querySelector("[data-testid=live-badge]"); return { name: e.querySelector("b").textContent, state: b.dataset.state, fill: getComputedStyle(b.querySelector(".dot")).backgroundColor }; });
    assert.deepEqual(done, { name: "writer", state: "idle", fill: "rgb(240, 195, 109)" });
    const refs = await page.$$eval("[data-testid=subagent-ref]", (rs) => rs.map((r) => [r.querySelector("b").textContent.replace("🤖", "").trim(), r.querySelector("[data-testid=live-badge]").dataset.state]));
    assert.deepEqual(refs, [["builder", "working"], ["writer", "idle"]]);
    await page.close();
  });

  it("a running agent that has gone quiet is a hollow green ring (live), still not orange", async () => {
    touch("agentrun", 600);
    const page = await openPanel();
    const quiet = await badge(page, "[data-testid=side-entry]");
    assert.equal(quiet.state, "live");
    assert.equal(quiet.ring, "2px");
    assert.equal(quiet.fill, "rgba(0, 0, 0, 0)");
    assert.equal(quiet.color, "rgb(63, 185, 80)");
    await page.close();
    touch("agentrun", 5); // leave it as the first test expects
  });
});

describe("starting a session from + New", () => {
  // The fake provider's start-up depends on the Name (see backend/tests/e2e_server.py).
  const FAIL = "fail-to-start";
  const SLOW = "slow-to-start";
  const startSession = async (name, prompt = "") => {
    const page = await open();
    await click(page, "[data-testid=new-session-btn]");
    await page.waitForSelector("[data-testid=ns-provider]");
    await page.select("[data-testid=ns-provider]", "fake");
    await page.type("[data-testid=ns-cwd]", tmpdir());
    await page.waitForFunction(() => document.querySelector("[data-testid=ns-folder-status]").innerText.startsWith("✓"));
    await page.type(".dialog label.field input:not([data-testid])", name); // the Name field
    if (prompt) await page.type("[data-testid=ns-prompt]", prompt);
    await click(page, "[data-testid=ns-create]");
    return page;
  };

  it("the dialog says what an empty First message means", async () => {
    const page = await open();
    await click(page, "[data-testid=new-session-btn]");
    await page.waitForSelector("[data-testid=ns-prompt-hint]");
    assert.match(await page.$eval("[data-testid=ns-prompt-hint]", (e) => e.innerText), /Left empty.*first message/i);
    await page.type("[data-testid=ns-prompt]", "hello");
    assert.match(await page.$eval("[data-testid=ns-prompt-hint]", (e) => e.innerText), /as soon as the session is up/i);
    await page.close();
  });

  it("a session with no first message is named, listed, and says to type a message", async () => {
    const page = await startSession("Atlas rename");
    await page.waitForSelector("[data-testid=sticky-title]");
    assert.ok((await page.$eval("[data-testid=sticky-title] h2", (e) => e.innerText)).includes("Atlas rename"), "the title is the Name, not the GUID");
    await page.waitForSelector("[data-testid=no-messages]");
    assert.match(await page.$eval("[data-testid=no-messages]", (e) => e.innerText), /Type a message below to start it/);
    await page.waitForSelector("[data-testid=prompt]"); // the composer
    await page.waitForSelector("[data-testid=owner-bar]");
    await page.waitForFunction(() => [...document.querySelectorAll("li.row .title")].some((e) => e.textContent === "Atlas rename"));
    // Leave and come back: the session is still reachable from the list.
    const hash = await page.evaluate(() => location.hash);
    await page.evaluate(() => { location.hash = ""; });
    await click(page, "li.row .title");
    await page.evaluate((h) => { location.hash = h; }, hash);
    await page.waitForSelector("[data-testid=no-messages]");
    await page.close();
  });

  it("a slow start shows 'Starting… N s' instead of 'Not running', then the composer", async () => {
    const page = await startSession(SLOW);
    await page.waitForSelector("[data-testid=starting]");
    const text = await page.$eval("[data-testid=starting]", (e) => e.innerText);
    assert.match(text, /Starting… \d+ s/);
    assert.ok(!(await bodyText(page)).includes("Not running"));
    await page.waitForSelector("[data-testid=prompt]", { timeout: 15000 });
    await page.close();
  });

  it("a failed start shows the reason (secrets hidden) with Retry and Dismiss, and the list says so", async () => {
    const page = await startSession(FAIL);
    await page.waitForSelector("[data-testid=start-failed]");
    const reason = await page.$eval("[data-testid=start-reason]", (e) => e.innerText);
    assert.match(reason, /Claude Code not found at: \/synthetic\/bin\/claude/);
    assert.ok(!reason.includes("sk-leak"), "a key in the error text must be hidden");
    assert.ok(!(await bodyText(page)).includes("Not running"), "a failure is not 'Not running'");
    await page.waitForSelector("[data-testid=row-failed]");
    const before = await page.evaluate(() => location.hash);
    await click(page, "[data-testid=start-retry]"); // fails again, as a new session
    await page.waitForFunction((h) => location.hash !== h, {}, before);
    await page.waitForSelector("[data-testid=start-failed]");
    await click(page, "[data-testid=start-dismiss]");
    await page.waitForFunction(() => location.hash === "" || location.hash === "#");
    await page.waitForFunction(() => document.querySelectorAll("[data-testid=row-failed]").length === 0); // retried-away and dismissed: both gone
    await page.close();
  });
});

describe("a terminal opening a web session is explained, not silent", () => {
  const flag = `${E2E_ROOT}/terminal-grabs-${FAKE_SID}`;

  it("a working session that a terminal grabs shows what was cancelled and who holds it", async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=prompt]");
    await page.type("[data-testid=prompt]", "push it");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=permission-card]"); // the turn is running, waiting on approval
    writeFileSync(flag, ""); // a terminal opens the session
    try {
      await page.waitForSelector("[data-testid=release-notice]", { timeout: 20000 });
      const text = await page.$eval("[data-testid=release-notice]", (e) => e.innerText);
      assert.ok(text.includes("A terminal opened this session") && text.includes("terminal ttys042"), text);
      assert.ok(text.includes("was cancelled"), text);
      assert.ok(await page.$("[data-testid=readonly-note]"), "and the page is read-only");
      assert.equal(await page.$("[data-testid=permission-card]"), null, "approval cards are gone with it");
    } finally {
      unlinkSync(flag);
    }
    // Once the terminal is gone, taking over again clears the explanation.
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=owner-bar]", { timeout: 20000 });
    assert.equal(await page.$("[data-testid=release-notice]"), null);
    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    await page.close();
  });

  it("an idle session that a terminal grabs says nothing was cancelled", async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=owner-bar]");
    writeFileSync(flag, "");
    try {
      await page.waitForSelector("[data-testid=release-notice]", { timeout: 20000 });
      assert.ok((await page.$eval("[data-testid=release-notice]", (e) => e.innerText)).includes("nothing was cancelled"));
    } finally {
      unlinkSync(flag);
    }
    await page.close();
  });
});

describe("prompts, skills and agents", () => {
  const openPicker = async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=open-picker]");
    await click(page, "[data-testid=open-picker]");
    await page.waitForSelector("[data-testid=pick-row]");
    return page;
  };
  const value = (page) => page.$eval("[data-testid=prompt]", (e) => e.value);
  const release = async (page) => { await click(page, "[data-testid=release]"); await page.waitForSelector("[data-testid=released]"); await page.close(); };

  it("the picker lists prompts, skills and agents with counts, and filters", async () => {
    const page = await openPicker();
    const tabs = await page.$$eval("[role=tab]", (t) => t.map((x) => x.textContent));
    assert.deepEqual(tabs, ["Prompts (2)", "Skills (1)", "Agents (1)"]);
    assert.equal(await page.$$eval("[data-testid=pick-row]", (r) => r.length), 2);
    await page.type("[data-testid=picker-search]", "docs");
    await page.waitForFunction(() => document.querySelectorAll("[data-testid=pick-row]").length === 1);
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector("[data-testid=picker]"));
    await release(page);
  });

  it("picking a prompt inserts its text; a skill inserts its command; an agent a request; text is kept", async () => {
    const page = await openPicker();
    await page.evaluate(() => [...document.querySelectorAll("[data-testid=pick-row]")].find((r) => r.textContent.includes("fix-bug")).click());
    assert.equal(await value(page), "Please find and fix the bug.");
    await click(page, "[data-testid=open-picker]"); await page.waitForSelector("[data-testid=pick-row]");
    await click(page, "[data-testid=tab-skills]");
    await page.evaluate(() => document.querySelector("[data-testid=pick-row]").click());
    assert.equal(await value(page), "Please find and fix the bug.\n/pdf ");
    await click(page, "[data-testid=open-picker]"); await page.waitForSelector("[data-testid=pick-row]");
    await click(page, "[data-testid=tab-agents]");
    await page.evaluate(() => document.querySelector("[data-testid=pick-row]").click());
    assert.ok((await value(page)).endsWith("\nUse the reviewer agent: "));
    await release(page);
  });

  it("the New session dialog has the same picker, and a pick lands in the first message", async () => {
    const page = await open();
    await click(page, "[data-testid=new-session-btn]");
    await page.waitForSelector("[data-testid=ns-provider]");
    await page.select("[data-testid=ns-provider]", "fake");
    await page.type("[data-testid=ns-cwd]", tmpdir());
    await page.waitForFunction(() => document.querySelector("[data-testid=ns-folder-status]").innerText.startsWith("✓"));
    await click(page, "[data-testid=ns-open-picker]");
    await page.waitForSelector("[data-testid=pick-row]");
    assert.equal(await page.$$eval("[data-testid=pick-row]", (r) => r.length), 2, "the fake provider's prompts");
    await page.evaluate(() => [...document.querySelectorAll("[data-testid=pick-row]")].find((r) => r.textContent.includes("fix-bug")).click());
    await page.waitForFunction(() => !document.querySelector("[data-testid=picker]"));
    assert.equal(await page.$eval("[data-testid=ns-prompt]", (e) => e.value), "Please find and fix the bug.");
    assert.match(await page.$eval("[data-testid=ns-prompt-hint]", (e) => e.textContent), /Sent as soon as the session is up/);
    await click(page, "[data-testid=ns-open-picker]");
    await page.waitForSelector("[data-testid=pick-row]");
    await click(page, "[data-testid=tab-skills]");
    await page.evaluate(() => document.querySelector("[data-testid=pick-row]").click());
    assert.equal(await page.$eval("[data-testid=ns-prompt]", (e) => e.value), "Please find and fix the bug.\n/pdf ");
    await page.close();
  });

  it("Settings: choose a global folder, see what is found, save; a bad path is explained and blocks Save", async () => {
    const page = await open();
    await click(page, "[data-testid=settings-btn]");
    await page.waitForSelector("[data-testid=home-claude]");
    assert.ok(await page.$("[data-testid=home-copilot]"));
    assert.match(await page.$eval("[data-testid=found-claude]", (e) => e.textContent), /0 prompts, 0 skills, 0 agents/);
    const input = "[data-testid=home-claude] [data-testid=ns-cwd]";
    await page.type(input, "/definitely/not/here");
    await page.waitForFunction(() => /does not exist/.test(document.querySelector("[data-testid=home-claude] [data-testid=ns-folder-status]").innerText));
    assert.equal(await page.$eval("[data-testid=settings-save]", (b) => b.disabled), true);
    await page.$eval(input, (el) => el.select());
    await page.keyboard.press("Backspace");
    await page.type(input, `${E2E_ROOT}/my-claude`);
    await page.waitForFunction(() => document.querySelector("[data-testid=home-claude] [data-testid=ns-folder-status]").innerText.startsWith("✓"));
    await click(page, "[data-testid=settings-save]");
    await page.waitForSelector("[data-testid=settings-saved]");
    assert.match(await page.$eval("[data-testid=found-claude]", (e) => e.textContent), /1 prompts, 1 skills, 1 agents/);
    // Put it back so later tests see the defaults.
    await page.$eval(input, (el) => el.select());
    await page.keyboard.press("Backspace");
    await click(page, "[data-testid=settings-save]");
    await page.waitForFunction(() => /0 prompts, 0 skills, 0 agents/.test(document.querySelector("[data-testid=found-claude]").textContent));
    await page.close();
  });
});

describe("long text never squeezes a button's label", () => {
  // A button whose label wraps is taller than one line. Measure every visible button on the page.
  const wrapped = (page) => page.$$eval("button, .btn", (els) => els.filter((b) => b.offsetParent !== null && !b.classList.contains("side-rail")).map((b) => { // the rail is vertical text on purpose
    const cs = getComputedStyle(b);
    const line = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.5;
    const h = b.getBoundingClientRect().height - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - parseFloat(cs.borderTopWidth) * 2;
    return { text: b.textContent.trim().slice(0, 20), lines: Math.round(h / line), ws: cs.whiteSpace };
  }).filter((x) => x.lines > 1 || x.ws !== "nowrap"));

  it("a tool call with a very long description keeps a one-line Copy button, and the text wraps instead", async () => {
    const page = await open(`/#claude/${WRITES_SID}`);
    await page.waitForSelector("[data-testid=tool-node]");
    const head = await page.$eval("[data-testid=tool-head]", (e) => {
      const box = (el) => { const r = el.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height) }; };
      return { copy: box(e.querySelector("[data-testid=copy]")), text: box(e.querySelector(".why")), long: e.querySelector(".why").textContent.length };
    });
    assert.ok(head.long > 200, "the fixture's description is long");
    assert.ok(head.copy.h < 30 && head.copy.w >= 40, JSON.stringify(head.copy));
    assert.ok(head.text.h > 40, `and the long text itself wrapped onto several lines: ${JSON.stringify(head.text)}`);
    assert.deepEqual(await wrapped(page), []);
    await page.close();
  });

  it("no button wraps its label anywhere on the page, with the details and picker open", async () => {
    const page = await open(`/#claude/${WRITES_SID}`);
    await page.waitForSelector("[data-testid=details-btn]");
    await click(page, "[data-testid=details-btn]");
    await page.waitForSelector("[data-testid=file-row]");
    assert.deepEqual(await wrapped(page), []);
    await page.close();
    const fake = await open(`/#fake/${FAKE_SID}`);
    await click(fake, "[data-testid=take-over]");
    await fake.waitForSelector("[data-testid=owner-bar]");
    assert.deepEqual(await wrapped(fake), []);
    await click(fake, "[data-testid=release]");
    await fake.waitForSelector("[data-testid=released]");
    await fake.close();
  });
});

describe("search within a session", () => {
  const count = (page) => page.$eval("[data-testid=find-count]", (e) => e.textContent);
  const waitCount = (page, text) => page.waitForFunction((t) => document.querySelector("[data-testid=find-count]")?.textContent === t, {}, text);
  const painted = (page) => page.evaluate(() => CSS.highlights.get("find")?.size ?? 0);
  // Highlighting follows the scroll by a frame or two; this fails (times out) if it never comes.
  const waitPainted = (page) => page.waitForFunction(() => (CSS.highlights.get("find")?.size ?? 0) > 0, { timeout: 5000 });
  // The current match must be on screen, not merely somewhere in the page.
  const onScreen = (page, scope) => page.waitForFunction((s) => {
    const hit = document.querySelector(`${s} [data-find="current"]`);
    if (!hit) return false;
    const r = hit.getBoundingClientRect();
    return r.bottom > 0 && r.top < window.innerHeight;
  }, {}, scope);
  const openFind = async (sid) => {
    const page = await open(`/#claude/${sid}`);
    await click(page, "[data-testid=find-btn]");
    await page.waitForSelector("[data-testid=find-input]");
    return page;
  };

  it("a live update does not pull the page back to the current match", async () => {
    const page = await openFind(LONG_LIVE_SID);
    await page.type("[data-testid=find-input]", "Step 30 of 60");
    await waitCount(page, "1 of 1");
    await onScreen(page, "[data-testid=thread-main]");
    await sleep(300);
    await page.$eval("[data-testid=thread-main]", (e) => { e.scrollTop = 0; }); // the person reads elsewhere
    appendFileSync(`${E2E_ROOT}/claude/projects/-work-claude-demo/${LONG_LIVE_SID}.jsonl`, JSON.stringify({ type: "assistant", timestamp: new Date().toISOString(), uuid: "u-new-2", cwd: "/work/claude-demo", message: { id: "new-2", role: "assistant", model: "claude-demo-1", content: [{ type: "text", text: "LATEST MARKER TWO" }] } }) + "\n");
    await waitText(page, "LATEST MARKER TWO", 20000);
    await sleep(500);
    assert.equal(await page.$eval("[data-testid=thread-main]", (e) => e.scrollTop), 0);
    await page.close();
  });

  it("finds text hidden in a collapsed tool call, opens it and highlights it", async () => {
    const page = await openFind(CLAUDE_SID);
    assert.ok(!(await bodyText(page)).includes("a.txt"), "the result starts collapsed");
    await page.type("[data-testid=find-input]", "a.tx");
    await waitCount(page, "1 of 1");
    await waitText(page, "a.txt");
    await onScreen(page, "[data-testid=thread-layout]");
    await waitPainted(page); // the text is highlighted
    assert.match(await page.$eval("[data-testid=find-where]", (e) => e.textContent), /Turn 1 · Bash/);
    await click(page, "[data-testid=find-close]");
    assert.equal(await painted(page), 0, "closing removes the highlight");
    await page.close();
  });

  it("closes what it opened when the search moves on, but not what you opened", async () => {
    const page = await openFind(CLAUDE_SID);
    const toolOpen = () => page.$eval("[data-testid=tool-head]", (e) => e.getAttribute("aria-expanded"));
    await page.type("[data-testid=find-input]", "folder"); // only in the Bash tool call
    await page.waitForFunction(() => document.querySelector("[data-testid=tool-head]").getAttribute("aria-expanded") === "true");
    await page.$eval("[data-testid=find-input]", (e) => e.select());
    await page.type("[data-testid=find-input]", "all done");
    await waitCount(page, "1 of 1");
    await page.waitForFunction(() => document.querySelector("[data-testid=tool-head]").getAttribute("aria-expanded") === "false");
    await click(page, "[data-testid=tool-head]"); // the person opens it
    await page.$eval("[data-testid=find-input]", (e) => e.select());
    await page.type("[data-testid=find-input]", "looking now");
    await waitCount(page, "1 of 1");
    await sleep(300);
    assert.equal(await toolOpen(), "true", "opened by hand, so it stays open");
    await page.close();
  });

  it("covers subagents: opens the side panel on the subagent's reply", async () => {
    const page = await openFind(CLAUDE_SID);
    assert.equal(await page.$("[data-testid=side-panel]"), null);
    await page.type("[data-testid=find-input]", "found it in the sub");
    await waitCount(page, "1 of 1");
    await page.waitForSelector("[data-testid=side-panel]");
    await onScreen(page, "[data-testid=side-panel]");
    assert.match(await page.$eval("[data-testid=find-where]", (e) => e.textContent), /Subagent explorer/);
    await waitPainted(page);
    await page.close();
  });

  it("Enter and the arrows move through many matches, wrapping, and scroll to each", async () => {
    const page = await openFind(LONG_IDLE_SID);
    await page.type("[data-testid=find-input]", "of 60 is done");
    await waitCount(page, "1 of 60");
    await onScreen(page, "[data-testid=thread-main]");
    await page.click("[data-testid=find-prev]");
    await waitCount(page, "60 of 60");
    await onScreen(page, "[data-testid=thread-main]");
    await page.focus("[data-testid=find-input]");
    await page.keyboard.press("Enter");
    await waitCount(page, "1 of 60");
    await page.$eval("[data-testid=find-input]", (e) => e.select());
    await page.type("[data-testid=find-input]", "no such words");
    await waitCount(page, "No matches");
    assert.equal(await painted(page), 0);
    await page.close();
  });

  it("Cmd/Ctrl+F opens it and Escape closes only the search", async () => {
    const page = await open(`/#claude/${CLAUDE_SID}`);
    await page.waitForSelector("[data-testid=find-btn]");
    await click(page, "[data-testid=side-rail]");
    await page.keyboard.down("Meta");
    await page.keyboard.press("f");
    await page.keyboard.up("Meta");
    await page.waitForSelector("[data-testid=find-input]");
    await page.focus("[data-testid=find-input]");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector("[data-testid=find-bar]"));
    assert.ok(await page.$("[data-testid=side-panel]"), "the side panel stays open");
    await page.close();
  });
});

describe("control and permission cards", () => {
  it("take over, protected card on every send even in Allow all, deny/allow, release", async () => {
    const page = await open(`/#fake/${FAKE_SID}`);
    await click(page, "[data-testid=take-over]");
    await page.waitForSelector("[data-testid=owner-bar]");

    await page.type("[data-testid=prompt]", "push it");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=permission-card]");
    let card = await page.$eval("[data-testid=permission-card]", (e) => e.innerText);
    assert.ok(card.includes("git push origin main") && /protected/i.test(card), card);
    assert.ok(!card.includes("for this session"), "protected card must not offer allow-for-session");
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Deny").click());
    await page.waitForFunction(() => !document.querySelector("[data-testid=permission-card]"));

    // Allow all: the confirm dialog is auto-accepted. The protected card must STILL appear.
    await click(page, "[data-testid=mode-allow-all]");
    await page.waitForFunction(() => document.querySelector("[data-testid=mode-allow-all]").getAttribute("aria-pressed") === "true");
    await page.type("[data-testid=prompt]", "again");
    await click(page, "[data-testid=send]");
    await page.waitForSelector("[data-testid=permission-card]");
    await page.evaluate(() => [...document.querySelectorAll(".perm button")].find((b) => b.textContent === "Allow once").click());
    await page.waitForFunction(() => !document.querySelector("[data-testid=permission-card]"));

    await click(page, "[data-testid=release]");
    await page.waitForSelector("[data-testid=released]");
    assert.ok((await bodyText(page)).includes(`fake --resume ${FAKE_SID}`));
    await page.close();
  });

  it("the new-session dialog creates a controlled session", async () => {
    const page = await open();
    await click(page, "[data-testid=new-session-btn]");
    await page.waitForSelector("[data-testid=ns-provider]");
    await page.select("[data-testid=ns-provider]", "fake");
    await page.type("[data-testid=ns-cwd]", tmpdir());
    await page.waitForFunction(() => !document.querySelector("[data-testid=ns-create]").disabled); // folder checked
    await click(page, "[data-testid=ns-create]");
    await page.waitForFunction(() => /#fake\/[0-9a-f-]{36}/.test(window.location.hash));
    await page.waitForSelector("[data-testid=owner-bar]", { timeout: 15000 });
    await page.close();
  });
});

describe("Stories without a usable job explains itself", () => {
  const withJobList = async (jobs) => {
    const page = await open();
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      if (new URL(req.url()).pathname === "/api/control/jobs") req.respond({ status: 200, contentType: "application/json", body: JSON.stringify({ jobs, config_dir: "config/jobs" }) });
      else req.continue();
    });
    await page.goto(`${BASE}/#stories`);
    await page.reload();
    return page;
  };

  const respond = (req, body, status = 200) => req.respond({ status, contentType: "application/json", body: JSON.stringify(body) });
  const withSetup = async ({ servers, onCreate, toolsFail = false }) => {
    const page = await open();
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (path === "/api/control/jobs" && req.method() === "GET") respond(req, { jobs: [], config_dir: "config/jobs" });
      else if (path === "/api/control/jobs/setup" && req.method() === "GET") respond(req, { servers, has_job: false, suggested: servers.find((x) => x.atlassian) ?? null });
      else if (path === "/api/control/jobs/setup" && req.method() === "POST") { onCreate?.(JSON.parse(req.postData())); respond(req, { name: "work-items" }); }
      else if (path === "/api/control/jobs/work-items/refresh") respond(req, { started: true });
      else if (path === "/api/control/jobs/tools") {
        if (toolsFail) respond(req, { detail: "atlassian needs sign-in" }, 502);
        else respond(req, { server: "atlassian", tools: TOOLS });
      }
      else req.continue();
    });
    await page.goto(`${BASE}/#stories`);
    await page.reload();
    return page;
  };
  const tool = (name, read_only, allowed = false) => ({ name, description: "", read_only, allowed });
  const TOOLS = [tool("getIssue", true, true), tool("searchIssues", true), tool("createIssue", false, true)];
  const SERVERS = [
    { provider: "claude", name: "atlassian", kind: "url", atlassian: true },
    { provider: "claude", name: "db", kind: "command", atlassian: false },
  ];

  it("no jobs: offers one-form setup with the detected Atlassian server preselected, never 'Unknown job'", async () => {
    const page = await withSetup({ servers: SERVERS });
    await page.waitForSelector("[data-testid=job-setup]");
    const text = await page.$eval("[data-testid=job-setup]", (e) => e.innerText);
    assert.ok(text.includes("In flight") && text.includes("Yet to work") && text.includes("Done"), "describes the grouping");
    assert.ok(/read-only/i.test(text), "says it only reads");
    assert.equal(await page.$eval("[data-testid=job-server]", (e) => e.value), "claude:atlassian");
    const options = await page.$$eval("[data-testid=job-server] option", (os) => os.map((o) => o.textContent));
    assert.deepEqual(options, ["atlassian (claude, Atlassian)", "db (claude)"]);
    await page.waitForSelector("[data-testid=job-model]");
    assert.equal(await page.$eval("[data-testid=job-model]", (e) => e.value), "haiku", "a small model is suggested");
    assert.ok(!(await bodyText(page)).includes("Unknown job"));
    await page.close();
  });

  it("checks the site as you type, and Create sends exactly what was chosen", async () => {
    let sent = null;
    const page = await withSetup({ servers: SERVERS, onCreate: (b) => { sent = b; } });
    await page.waitForSelector("[data-testid=job-create]");
    await page.type("[data-testid=job-site]", "not a host!!");
    await page.waitForFunction(() => document.querySelector("[data-testid=job-create]").disabled);
    assert.ok((await bodyText(page)).includes("yourcompany.atlassian.net"));
    await page.$eval("[data-testid=job-site]", (e) => e.select());
    await page.keyboard.press("Backspace");
    await page.type("[data-testid=job-site]", "acme.atlassian.net");
    await page.waitForFunction(() => !document.querySelector("[data-testid=job-create]").disabled);
    await click(page, "[data-testid=job-create]");
    await page.waitForFunction(() => true);
    for (let i = 0; i < 50 && !sent; i++) await sleep(100);
    assert.deepEqual(sent, { provider: "claude", server: "atlassian", model: "haiku", site: "acme.atlassian.net", tools: ["getIssue", "searchIssues"] });
    await page.close();
  });

  it("warns when a tool that can change things is ticked, and needs at least one", async () => {
    const page = await withSetup({ servers: SERVERS });
    await page.waitForSelector("[data-testid=tool-picker]");
    assert.equal(await page.$("[data-testid=writing-warning]"), null);
    await click(page, "[data-testid=tool-createIssue]");
    await page.waitForSelector("[data-testid=writing-warning]");
    for (const t of ["createIssue", "getIssue", "searchIssues"]) await click(page, `[data-testid=tool-${t}]`);
    await page.waitForFunction(() => document.querySelector("[data-testid=job-create]").disabled);
    await page.close();
  });

  it("when tools cannot be listed it says why, and can still create with the name patterns", async () => {
    let sent = null;
    const page = await withSetup({ servers: SERVERS, toolsFail: true, onCreate: (b) => { sent = b; } });
    await page.waitForSelector("[data-testid=tools-error]");
    assert.ok((await bodyText(page)).includes("needs sign-in"));
    await page.waitForFunction(() => !document.querySelector("[data-testid=job-create]").disabled);
    await click(page, "[data-testid=job-create]");
    for (let i = 0; i < 50 && !sent; i++) await sleep(100);
    assert.equal(sent.tools, undefined);
    await page.close();
  });

  it("Re-check tools keeps allowed read-only tools ticked, never a writing one, and saves the choice", async () => {
    let saved = null;
    const page = await open();
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (path === "/api/control/jobs/work-items/tools") respond(req, { server: "atlassian", tools: TOOLS });
      else if (path === "/api/control/jobs/work-items/allow") { saved = JSON.parse(req.postData()); respond(req, { name: "work-items" }); }
      else req.continue();
    });
    await page.goto(`${BASE}/#stories`);
    await page.reload();
    await click(page, "[data-testid=recheck-tools]");
    await page.waitForSelector("[data-testid=tool-picker]");
    await click(page, "[data-testid=tool-searchIssues]");
    await click(page, "[data-testid=tools-save]");
    await page.waitForFunction(() => !document.querySelector("[data-testid=tools-recheck]"));
    assert.deepEqual(saved, { tools: ["getIssue", "searchIssues"] });
    await page.close();
  });

  it("no MCP servers found: says where it looked and what to do, and offers no Create", async () => {
    const page = await withSetup({ servers: [] });
    await page.waitForSelector("[data-testid=no-servers]");
    const text = await page.$eval("[data-testid=no-servers]", (e) => e.innerText);
    assert.ok(text.includes("No MCP servers found") && text.includes(".claude.json") && text.includes("mcp-config.json"), text);
    assert.equal(await page.$("[data-testid=job-create]"), null);
    await page.close();
  });

  it("Reset job asks first; cancel keeps the job, OK removes it and shows setup again", async () => {
    let deleted = 0;
    const page = await open();
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (path === "/api/control/jobs/work-items" && req.method() === "DELETE") { deleted++; respond(req, { name: "work-items" }); }
      else if (path === "/api/control/jobs" && deleted) respond(req, { jobs: [], config_dir: "config/jobs" });
      else if (path === "/api/control/jobs/setup") respond(req, { servers: SERVERS, has_job: false, suggested: SERVERS[0] });
      else req.continue();
    });
    await page.goto(`${BASE}/#stories`);
    await page.reload();
    await page.waitForSelector("[data-testid=reset-job]");
    page.removeAllListeners("dialog"); // the shared page accepts every confirmation; this test answers itself
    page.once("dialog", (d) => d.dismiss());
    await click(page, "[data-testid=reset-job]");
    await sleep(300);
    assert.equal(deleted, 0, "cancel changes nothing");
    page.once("dialog", (d) => d.accept());
    await click(page, "[data-testid=reset-job]");
    await page.waitForSelector("[data-testid=job-setup]");
    assert.equal(deleted, 1);
    await page.close();
  });

  it("shows the tools a refresh was refused", async () => {
    const page = await open();
    await page.setRequestInterception(true);
    page.on("request", async (req) => {
      if (new URL(req.url()).pathname !== "/api/control/jobs/work-items") return req.continue();
      const view = await (await fetch(req.url(), { headers: { "X-Requested-With": "agent-ui" } })).json();
      respond(req, { ...view, refused: ["tracker-prod/getIssue"] });
    });
    await page.goto(`${BASE}/#stories`);
    await page.reload();
    await page.waitForSelector("[data-testid=job-refused]");
    assert.ok((await bodyText(page)).includes("tracker-prod/getIssue"));
    await page.close();
  });

  it("a broken job config is reported, not mistaken for a missing job", async () => {
    const page = await withJobList([{ name: "work-items", title: "work-items", problem: "invalid JSON" }]);
    await page.waitForSelector("[data-testid=broken-job]");
    assert.ok((await page.$eval("[data-testid=broken-job]", (e) => e.innerText)).includes("invalid JSON"));
    await page.close();
  });
});

describe("job results screen", () => {
  const openStories = async () => {
    const page = await open("/#stories");
    await click(page, "[data-testid=refresh]");
    await page.waitForFunction(() => document.querySelectorAll("[data-testid=group]").length === 3, { timeout: 15000 });
    await page.evaluate(() => [...document.querySelectorAll("button")].find((b) => b.textContent === "Expand all").click());
    return page;
  };

  it("refresh fills the groups; epics are hidden; rows link out safely", async () => {
    const page = await openStories();
    const text = await bodyText(page);
    for (const t of ["In flight (1)", "Yet to work (1)", "Done (1)", "Fix login", "Add export", "Write docs", "Auth epic"]) {
      assert.ok(text.toLowerCase().includes(t.toLowerCase()), `missing "${t}"`);
    }
    assert.ok(!text.includes("WI-9"), "the epic itself must not be listed as a row (hide_self)");
    const link = await page.$eval("a[href*='WI-1']", (a) => ({ href: a.href, target: a.target, rel: a.rel }));
    assert.deepEqual(link, { href: "https://tracker.example.com/browse/WI-1", target: "_blank", rel: "noopener noreferrer" });
    await page.close();
  });

  it("search narrows the rows and filter chips toggle", async () => {
    const page = await openStories();
    await page.type("[data-testid=story-search]", "export");
    await page.waitForFunction(() => document.body.innerText.includes("Add export") && !document.body.innerText.includes("Fix login"));
    await page.$eval("[data-testid=story-search]", (el) => el.select());
    await page.keyboard.press("Backspace");
    await page.waitForFunction(() => document.body.innerText.includes("Fix login"));
    await page.evaluate(() => [...document.querySelectorAll("[data-testid=filter-chip]")].find((b) => b.textContent.startsWith("High")).click());
    await page.waitForFunction(() => !document.body.innerText.includes("Add export") && document.body.innerText.includes("Fix login"));
    await page.close();
  });

  it("selected rows start a session with the templated first message", async () => {
    const page = await openStories();
    const boxes = await page.$$("[data-testid=pick]");
    await boxes[0].click();
    await boxes[1].click();
    await page.type("[data-testid=instruction]", "Please review");
    await click(page, "[data-testid=start-session]");
    await page.waitForSelector("[data-testid=ns-prompt]");
    const prompt = await page.$eval("[data-testid=ns-prompt]", (el) => el.value);
    assert.ok(prompt.startsWith("Please review\n\nItems:\n- WI-"), prompt);
    assert.ok(prompt.includes("https://tracker.example.com/browse/WI-"));
    assert.equal(await page.$eval("[data-testid=ns-cwd]", (el) => el.value), "/tmp");
    await page.select("[data-testid=ns-provider]", "fake");
    await page.waitForFunction(() => !document.querySelector("[data-testid=ns-create]").disabled); // folder checked
    await click(page, "[data-testid=ns-create]");
    await page.waitForSelector("[data-testid=owner-bar]", { timeout: 15000 });
    await page.close();
  });
});
