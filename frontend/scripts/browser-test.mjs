// Browser tests: the built web UI on the real backend, used in headless Chromium the way a person would.
//
//   npm run test:browser                         (first time: npx playwright install chromium)
//   npm run test:browser -- saved-keys sign-in   just these
//
// Each .mjs file in journeys/ is one journey: a function that gets { page, base, provider, servers, expect } and throws when something isn't right.
// Every journey has its own FrameTxt (backend/tests/browser_server.py) with an empty data folder and no account yet, and
// its own fake sign-in provider, Plex and Tofa (`servers`: their addresses). Steps that journeys share are in journeys/steps/.
// Nothing outside this machine is contacted. A failed journey leaves a screenshot in frontend/journey-failures/.
//
// Python: as for the pixel test (python.mjs).

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright";
import { expect } from "playwright/test";
import { build } from "vite";
import { backend, frontend, python } from "./python.mjs";

const HERE = ["127.0.0.1", "localhost"];
const START_TIMEOUT = 60_000;
const STOP_TIMEOUT = 10_000;
const WAIT = 10_000; // for a click, or for the page to show something
const failures = path.join(frontend, "journey-failures");
let running = null; // the FrameTxt of the journey under way, for an interrupt

/** Starts FrameTxt; resolves to its address, the fake provider's and media servers', its log, and how to stop it. */
async function startServer(data, web) {
  const child = spawn(python(), [path.join(backend, "tests", "browser_server.py"), data, web], { cwd: backend });
  let log = "";
  const exited = new Promise((resolve) => child.once("close", resolve));
  running = { child, exited };
  const stop = async () => {
    child.stdin.end(); // it stops by itself then
    const timer = setTimeout(() => child.kill("SIGKILL"), STOP_TIMEOUT);
    await exited;
    clearTimeout(timer);
  };
  child.stdin.on("error", () => {}); // it stopped already
  child.stderr.on("data", (d) => (log += d));
  let timer;
  try {
    const addresses = await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(new Error("FrameTxt didn't start in time")), START_TIMEOUT);
      child.once("error", reject);
      child.once("close", () => reject(new Error("FrameTxt stopped while starting; its log is above (a missing module: set FRAMETXT_PYTHON)")));
      let out = "";
      child.stdout.on("data", (d) => {
        out += d;
        const ready = out.match(/^READY (\S+) (\S+) (\S+) (\S+)\s/m);
        if (ready) resolve({ base: ready[1], provider: ready[2], servers: { plex: ready[3], tofa: ready[4] } });
      });
    });
    return { ...addresses, stop, log: () => log };
  } catch (e) {
    console.log(log);
    if (child.pid) await stop();
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

async function run(name, journey, browser, tmp, web) {
  const server = await startServer(mkdtempSync(path.join(tmp, `${name}-`)), web);
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await context.route((url) => !HERE.includes(url.hostname), (route) => route.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(WAIT);
    const crashes = [];
    page.on("pageerror", (e) => crashes.push(e));
    try {
      await journey({ page, base: server.base, provider: server.provider, servers: server.servers, expect: expect.configure({ timeout: WAIT }) });
      if (crashes.length) throw crashes[0];
    } catch (e) {
      mkdirSync(failures, { recursive: true });
      const picture = path.join(failures, `${name}.png`);
      await page.screenshot({ path: picture, fullPage: true }).then(
        () => console.log(`Screenshot: ${picture}`),
        (why) => console.log(`No screenshot: ${why.message}`),
      );
      for (const crash of crashes) if (crash !== e) console.log(`The page crashed: ${crash.stack}`);
      console.log(`FrameTxt's log:\n${server.log()}`);
      throw e;
    } finally {
      await context.close();
    }
  } finally {
    await server.stop();
  }
}

const every = readdirSync(path.join(frontend, "journeys")).filter((f) => f.endsWith(".mjs")).map((f) => path.basename(f, ".mjs")).sort();
const asked = process.argv.slice(2);
const unknown = asked.filter((name) => !every.includes(name));
if (unknown.length) {
  console.error(`No such journey: ${unknown.join(", ")}. Journeys: ${every.join(", ")}`);
  process.exit(2);
}

const tmp = mkdtempSync(path.join(tmpdir(), "frametxt-browser-"));
const clean = () => rmSync(tmp, { recursive: true, force: true, maxRetries: 5 });
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.once(signal, async () => {
    running?.child.kill("SIGKILL");
    await running?.exited; // or it makes its folder again
    clean();
    process.exit(1); // Chromium stops with this process
  });
}

let browser;
let failed = 0;
try {
  rmSync(failures, { recursive: true, force: true });
  const web = path.join(tmp, "web");
  await build({ root: frontend, logLevel: "error", build: { outDir: web } });
  // Chromium's own lookups too, like the page's preconnect to Google Fonts.
  browser = await chromium.launch({
    handleSIGINT: false, // or Playwright ends this process before it has cleaned up
    handleSIGTERM: false,
    handleSIGHUP: false,
    args: ["--no-proxy-server", `--host-resolver-rules=MAP * ~NOTFOUND, ${HERE.map((h) => `EXCLUDE ${h}`).join(", ")}`],
  });
  for (const name of asked.length ? asked : every) {
    try {
      const { default: journey } = await import(pathToFileURL(path.join(frontend, "journeys", `${name}.mjs`)).href);
      await run(name, journey, browser, tmp, web);
      console.log(` ok  ${name}`);
    } catch (e) {
      failed++;
      console.log(`FAIL ${name}\n${e.stack}`);
    }
  }
  console.log(failed ? `\n${failed} failed.` : asked.length ? "\nWorks." : "\nEvery journey works.");
} finally {
  await browser?.close();
  clean();
}
process.exitCode = failed ? 1 : 0;
