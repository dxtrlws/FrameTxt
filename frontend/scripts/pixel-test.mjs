// Preview-vs-render pixel test (the Phase 3 gate): the browser renderer in src/card must draw
// the same card as the server's Pillow renderer.
//
//   npm run test:pixels            (first time: npx playwright install chromium)
//
// 1. backend/tests/pixel_fixtures.py renders a set of cards with Pillow.
// 2. The same layer documents are drawn by src/card/render.ts in headless Chromium.
// 3. Each pair is compared; the test fails if they differ more than anti-aliasing explains.
//
// Set FRAMETXT_PYTHON to the Python with the backend's requirements (default: backend/.venv,
// then python3/python). Diff pictures for failing cases go to frontend/pixel-diffs/.

import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";
import { chromium } from "playwright";

// Limits per case, against the lossless server render: mean difference per channel (0-255),
// and the share of pixels off by more than 16 / 64 levels. Letters are supersampled on both
// sides, so only a few edge pixels may differ. Against the JPG sent to Plex, the browser may be
// at most 0.1 level further away than the server's own lossless render is (JPEG's own loss).
const LIMITS = { mean: 0.25, over16: 0.004, over64: 0.0006, jpgExtra: 0.1 };

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const backend = path.resolve(frontend, "..", "backend");
const keepImages = process.argv.includes("--images");

function python() {
  if (process.env.FRAMETXT_PYTHON) return process.env.FRAMETXT_PYTHON;
  for (const p of [path.join(backend, ".venv", "Scripts", "python.exe"), path.join(backend, ".venv", "bin", "python")]) {
    if (existsSync(p)) return p;
  }
  return process.platform === "win32" ? "python" : "python3";
}

const out = mkdtempSync(path.join(tmpdir(), "frametxt-pixels-"));
try {
  const py = spawnSync(python(), [path.join(backend, "tests", "pixel_fixtures.py"), out], { cwd: backend, stdio: "inherit" });
  if (py.status !== 0) throw new Error("Couldn't make the Pillow reference renders (set FRAMETXT_PYTHON?)");

  const bundle = await build({
    entryPoints: [path.join(frontend, "src", "card", "pixelHarness.ts")],
    bundle: true,
    write: false,
    format: "iife",
    target: "es2022",
  });
  const script = bundle.outputFiles[0].text;
  const fontPaths = new Set(JSON.parse(readFileSync(path.join(out, "cases.json"), "utf8")).faces.map((f) => f.path));

  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 800, height: 600 }, deviceScaleFactor: 1 });
  const base = "http://pixels.test";
  await page.route(`${base}/**`, (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: `<!doctype html><html><body><script>${script}</script></body></html>` });
    if (url.pathname === "/font") {
      const p = url.searchParams.get("path");
      if (!fontPaths.has(p)) return route.fulfill({ status: 404 });
      return route.fulfill({ contentType: "font/ttf", body: readFileSync(p) });
    }
    const file = path.join(out, path.basename(url.pathname));
    if (!existsSync(file)) return route.fulfill({ status: 404 });
    const type = file.endsWith(".json") ? "application/json" : file.endsWith(".jpg") ? "image/jpeg" : "image/png";
    return route.fulfill({ contentType: type, body: readFileSync(file) });
  });
  await page.goto(`${base}/`);
  const results = await page.evaluate(([b, img]) => window.runPixelTest(b, img), [base, true]);
  await browser.close();

  let failed = 0;
  const diffDir = path.join(frontend, "pixel-diffs");
  console.log("\ncase                                   mean   >16      >64      max  vs JPG (JPEG loss)");
  for (const r of results) {
    const bad = r.mean > LIMITS.mean || r.over16 > LIMITS.over16 || r.over64 > LIMITS.over64 || r.jpgMean > r.jpegLoss + LIMITS.jpgExtra;
    if (bad) failed++;
    console.log(
      `${bad ? "FAIL" : " ok "} ${r.name.padEnd(34)} ${r.mean.toFixed(3)}  ${(r.over16 * 100).toFixed(3)}%  ${(r.over64 * 100).toFixed(3)}%  ${String(r.max).padStart(3)}  ${r.jpgMean.toFixed(2)} (${r.jpegLoss.toFixed(2)})`,
    );
    if (bad || keepImages) {
      mkdirSync(diffDir, { recursive: true });
      writeFileSync(path.join(diffDir, `${r.name}_diff.png`), Buffer.from(r.diffPng.split(",")[1], "base64"));
      writeFileSync(path.join(diffDir, `${r.name}_browser.png`), Buffer.from(r.browserPng.split(",")[1], "base64"));
      writeFileSync(path.join(diffDir, `${r.name}_server.png`), readFileSync(path.join(out, `${r.name}.png`)));
    }
  }
  console.log(failed ? `\n${failed} of ${results.length} cases don't match (pictures in frontend/pixel-diffs/)` : `\nAll ${results.length} cases match.`);
  process.exitCode = failed ? 1 : 0;
} finally {
  rmSync(out, { recursive: true, force: true });
}
