import { PASSWORD } from "./steps/account.mjs";
import { PLEX_TOKEN, send, TOFA_KEY } from "./steps/servers.mjs";

/** First-time setup, step by step: the white button saves what's typed and goes on, Skip for now goes on without. */
export default async function setup(t) {
  const { page, base, servers, expect } = t;
  const button = (name) => page.getByRole("button", { name, exact: true });
  const heading = (name) => expect(page.getByRole("heading", { name })).toBeVisible();
  const now = (label) => expect(page.locator("[aria-current=step]")).toHaveText(new RegExp(`${label}$`));

  // The account. The test server is connected already, with its library on, so setup is opened again by its address.
  await page.goto(base);
  await now("Your account");
  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill("short");
  await expect(page.getByText("Too short · 5 of 10 characters")).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Password again").fill("something else");
  await expect(page.getByText("Doesn't match yet")).toBeVisible();
  await expect(button("Make account and continue")).toBeDisabled();
  await page.getByLabel("Password again").fill(PASSWORD);
  await expect(page.getByText("Matches", { exact: true })).toBeVisible();
  await button("Make account and continue").click();
  await expect(page.getByRole("button", { name: "Sign out" }).last()).toBeVisible();
  const before = await send(t, "GET", "/api/libraries");
  await send(t, "PUT", "/api/libraries", { libraries: before.libraries.map((l) => ({ id: l.id, enabled: false })) });

  // The server: picked and connected on one page. Changing the kind drops the other one's problem.
  await page.goto(`${base}/setup?step=server`);
  await heading("Connect your media server");
  await now("Media server");
  await button("Tofa").click();
  await page.getByLabel("Tofa address").fill(servers.tofa);
  await button("Check").click();
  await page.getByLabel("API key").fill(`${TOFA_KEY}-wrong`);
  await button("Connect").click();
  await expect(page.getByRole("alert")).toHaveText("Tofa refused that API key.");
  let answerCheck;
  await page.route("**/api/servers/jellyfin/check", async (route) => {
    await new Promise((resolve) => (answerCheck = resolve));
    await route.fulfill({ status: 502, json: { detail: "Too late to matter." } });
  });
  await button("Jellyfin").click();
  await page.getByLabel("Jellyfin address").fill("http://127.0.0.1:9");
  await button("Check").click();
  await expect.poll(() => !!answerCheck).toBe(true);
  await button("Plex").click();
  const late = page.waitForResponse("**/api/servers/jellyfin/check");
  answerCheck();
  await late;
  await page.waitForTimeout(100);
  await expect(page.getByRole("alert")).toHaveCount(0); // not said under another server's form
  await expect(button("Sign in with Plex")).toBeVisible();
  await button("Use an address and token").click();
  await expect(page.getByLabel("Plex address")).toBeFocused();
  await page.getByLabel("Plex address").fill(servers.plex);
  await page.getByLabel("Plex token").fill("wrong-token");
  await button("Connect").click();
  await expect(page.getByRole("alert")).toContainText("refused that token");
  await page.getByLabel("Plex token").fill(PLEX_TOKEN);
  await button("Connect").click();

  // Libraries: at least one, and coming back shows what was picked.
  await heading("Pick your TV libraries");
  expect(await page.evaluate(() => document.activeElement.contains(document.querySelector("h1")) && document.activeElement !== document.body)).toBe(true);
  const library = page.getByRole("switch", { name: "Include TV Shows", exact: true });
  if (await library.isChecked()) await library.click();
  await expect(button("Start the sync and continue")).toBeDisabled();
  await library.click();
  await button("Start the sync and continue").click();
  await heading("Add a TMDB key");
  await button("Back").click();
  await expect(library).toBeChecked();
  await button("Start the sync and continue").click();

  // TMDB: a key that's skipped isn't saved; the white button saves it (the test has no TMDB, so the answer is made up).
  const key = page.getByLabel("Key", { exact: true });
  await expect(button("Save and continue")).toBeDisabled();
  await key.fill("0123456789abcdef");
  await button("Skip for now").click();
  await heading("Bring your own AI model");
  expect((await send(t, "GET", "/api/settings/tmdb")).configured).toBe(false);
  await button("Back").click();
  await expect(key).toHaveValue("");
  const saved = [];
  let answer = { status: 400, json: { detail: "TMDB refused that key." } };
  await page.route("**/api/settings/tmdb", (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    saved.push(route.request().postDataJSON().key);
    return route.fulfill(answer);
  });
  await key.fill("0123456789abcdef");
  await button("Save and continue").click();
  await expect(page.getByRole("alert")).toHaveText("TMDB refused that key."); // still here, with the reason
  await heading("Add a TMDB key");
  answer = { json: { configured: true, key: "••••cdef" } };
  await key.press("Enter"); // the same as the button
  await heading("Bring your own AI model");
  expect(saved).toEqual(["0123456789abcdef", "0123456789abcdef"]);
  await page.unroute("**/api/settings/tmdb");

  // The model: one that can't read images is saved but keeps you here, and trying again changes that one.
  const calls = [];
  let hold = null;
  const model = (vision) => ({ model: { id: 7, name: "small", model: "small", provider: "openai_compatible", supports_vision: vision, is_default: true }, test: { ok: vision, reads_images: vision, valid_json: true } });
  await page.route(/\/api\/ai-models(\/7)?$/, async (route) => {
    const method = route.request().method();
    if (method === "GET") return route.continue();
    calls.push(method);
    if (method === "PUT") await new Promise((resolve) => (hold = resolve));
    return route.fulfill({ json: model(method === "PUT") });
  });
  await page.route("**/api/ai-models/available", (route) => route.fulfill({ json: { models: [] } }));
  await page.getByLabel("Server address").fill("http://127.0.0.1:9");
  await expect(button("Save and continue")).toBeDisabled();
  await page.getByRole("textbox", { name: "Model" }).fill("small");
  await button("Save and continue").click();
  await expect(page.getByRole("alert")).toContainText("couldn't read the test image");
  await page.getByRole("textbox", { name: "Model" }).press("Enter"); // the same as the button
  await expect.poll(() => !!hold).toBe(true);
  await expect(button("Back")).toBeDisabled(); // or it would jump ahead from there once it's saved
  hold();
  await heading("Your media folder");
  expect(calls).toEqual(["POST", "PUT"]);

  // The folder: nothing typed, so there's nothing to skip. A typed one is saved on the way out.
  await now("Media folder");
  await expect(button("Finish")).toBeVisible();
  await expect(button("Skip for now")).toHaveCount(0);
  const media = async () => (await send(t, "GET", "/api/settings/media")).plex_prefix;
  const was = await media();
  await page.getByLabel("Folder in Plex").fill("/data/tv");
  await page.getByRole("switch", { name: "Grab frames" }).click();
  await expect(page.getByRole("switch", { name: "Grab frames" })).not.toBeChecked();
  await expect(page.getByLabel("Folder in Plex")).toHaveValue("/data/tv");
  expect(await media()).toBe(was); // the toggle doesn't save what's being typed
  const real = await send(t, "GET", "/api/settings/media");
  await page.route("**/api/settings/media", (route) =>
    route.fulfill({ json: { ...real, mounted: true, plex_prefix: "/wrong", sample: { plex_path: "/data/tv/a.mkv", container_path: "/media/a.mkv", found: false } } }),
  );
  await page.getByLabel("Folder in Plex").fill("/wrong");
  await button("Save and finish").click();
  await expect(page.getByRole("alert")).toContainText("the video file above isn't there");
  await expect(button("Finish")).toBeEnabled();
  await page.unroute("**/api/settings/media");
  await page.getByLabel("Folder in Plex").fill("/data/tv");
  await page.getByLabel("Folder in Plex").press("Enter");
  await expect(page).toHaveURL(`${base}/`);
  expect(await media()).toBe("/data/tv");

  // Old addresses still open their step.
  for (const [step, title] of [["tofa", "Connect your media server"], ["ai", "Bring your own AI model"], ["media", "Your media folder"], ["libraries", "Pick your TV libraries"]]) {
    await page.goto(`${base}/setup?step=${step}`);
    await heading(title);
    if (step === "tofa") await expect(button("Tofa")).toHaveAttribute("aria-pressed", "true");
  }

  // On a phone the steps are a bar, and nothing is wider than the screen.
  await page.setViewportSize({ width: 390, height: 844 });
  for (const size of ["default", "largest"]) {
    await page.evaluate((s) => localStorage.setItem("frametxt.textsize", s), size);
    for (const [step, n] of [["server", 2], ["ai", 5]]) {
      await page.goto(`${base}/setup?step=${step}`);
      await expect(page.getByText(`Step ${n} of 6`)).toBeVisible();
      await expect(step === "ai" ? page.getByLabel("Server address") : button("Sign in with Plex")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    }
  }
}
