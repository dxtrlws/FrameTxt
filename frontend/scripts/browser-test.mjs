// Browser tests: the built web UI on the real backend, used in headless Chromium the way a person would.
//
//   npm run test:browser           (first time: npx playwright install chromium)
//
// Each file in journeys/ is one journey: a function that gets { page, base } and throws when something isn't right.
// Every journey has its own FrameTxt (backend/tests/browser_server.py) with an empty data folder and no account yet.
// Nothing outside this machine is contacted. A failed journey leaves a screenshot in frontend/journey-failures/.
//
// Python: as for the pixel test (python.mjs).

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright";
import { build } from "vite";
import { backend, frontend, python } from "./python.mjs";

const HERE = ["127.0.0.1", "localhost"];
const START_TIMEOUT = 60_000;
const STOP_TIMEOUT = 10_000;
const failures = path.join(frontend, "journey-failures");

/** Starts FrameTxt; resolves to its address, its log, and how to stop it. */
async function startServer(data, web) {
  const child = spawn(python(), [path.join(backend, "tests", "browser_server.py"), data, web], { cwd: backend });
  let log = "";
  const exited = new Promise((resolve) => child.once("close", resolve));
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
    const base = await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(new Error("FrameTxt didn't start in time")), START_TIMEOUT);
      child.once("error", reject);
      child.once("close", () => reject(new Error("FrameTxt stopped while starting (set FRAMETXT_PYTHON?)")));
      let out = "";
      child.stdout.on("data", (d) => {
        out += d;
        const ready = out.match(/^READY (\S+)\s/m);
        if (ready) resolve(ready[1]);
      });
    });
    return { base, stop, log: () => log };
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
    page.setDefaultTimeout(10_000);
    const crashes = [];
    page.on("pageerror", (e) => crashes.push(e));
    try {
      await journey({ page, base: server.base });
      if (crashes.length) throw crashes[0];
    } catch (e) {
      mkdirSync(failures, { recursive: true });
      await page.screenshot({ path: path.join(failures, `${name}.png`), fullPage: true }).catch(() => {});
      console.log(`FrameTxt's log:\n${server.log()}`);
      throw e;
    } finally {
      await context.close();
    }
  } finally {
    await server.stop();
  }
}

const tmp = mkdtempSync(path.join(tmpdir(), "frametxt-browser-"));
const clean = () => rmSync(tmp, { recursive: true, force: true, maxRetries: 5 });
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.once(signal, () => {
    clean(); // the server and Chromium stop with this process
    process.exit(1);
  });
}

let browser;
let failed = 0;
try {
  rmSync(failures, { recursive: true, force: true });
  const web = path.join(tmp, "web");
  await build({ root: frontend, logLevel: "error", build: { outDir: web } });
  // Chromium's own lookups too, like the page's preconnect to Google Fonts.
  browser = await chromium.launch({ args: ["--no-proxy-server", `--host-resolver-rules=MAP * ~NOTFOUND, ${HERE.map((h) => `EXCLUDE ${h}`).join(", ")}`] });
  for (const file of readdirSync(path.join(frontend, "journeys")).sort()) {
    const name = path.basename(file, ".mjs");
    const { default: journey } = await import(pathToFileURL(path.join(frontend, "journeys", file)).href);
    try {
      await run(name, journey, browser, tmp, web);
      console.log(` ok  ${name}`);
    } catch (e) {
      failed++;
      console.log(`FAIL ${name}\n${e.stack}`);
    }
  }
  console.log(failed ? `\n${failed} failed (screenshots in frontend/journey-failures/)` : "\nEvery journey works.");
} finally {
  await browser?.close();
  clean();
}
process.exitCode = failed ? 1 : 0;
