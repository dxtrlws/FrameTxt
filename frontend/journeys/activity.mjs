import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";

/** Activity: what's running and waiting, what failed and what to do about it, and the history with its filters. */
export default async function activity(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await page.setViewportSize({ width: 1400, height: 900 });
  const now = page.getByRole("button", { name: "Now" });
  const history = page.getByRole("button", { name: "History" });
  const part = (name) => page.getByRole("region", { name, exact: true });

  // Nothing yet.
  await page.goto(`${base}/queue`);
  await expect(page.getByRole("heading", { name: "Activity", level: 1 })).toBeVisible();
  await expect(now).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Nothing going on")).toBeVisible();

  // Paused: what's asked for waits. Cancel empties the list, and what's asked for after Resume is done.
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByText("Nothing new starts until you press Resume.")).toBeVisible();
  const { shows } = await send(t, "GET", "/api/shows");
  const show = shows.find((s) => s.title === "Harbor Lights");
  const { queued } = await send(t, "POST", `/api/shows/${show.id}/layout`, {});
  expect(queued).toBeGreaterThan(1);
  await page.reload();
  await expect(part("Waiting").getByRole("listitem")).toHaveCount(queued);
  await expect(part("Waiting").getByRole("listitem").first()).toContainText("Lay out");
  await page.getByRole("button", { name: "Cancel all waiting" }).click();
  await expect(page.getByText("Nothing going on")).toBeVisible();
  await page.getByRole("button", { name: "Resume" }).press("Enter");
  await expect(page.getByRole("button", { name: "Pause" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  expect((await send(t, "GET", "/api/status")).queue).toMatchObject({ paused: false, queued: 0 });
  await layOut(t, "Harbor Lights");

  // Failures come first, each with its reason and what to do. The list is made up, the page's requests are looked at.
  const { seasons } = await send(t, "GET", `/api/shows/${show.id}`);
  const ep = seasons[0].episodes[0];
  const job = (id, more) => ({
    id, type: "layout", status: "failed", message: "error", error: "It broke", attempts: 1, started_at: null, finished_at: null,
    card_id: ep.card_id, version_id: ep.version_id, needs_fix: false,
    episode: { id: ep.id, title: ep.title, season: 1, number: id, thumb: null }, show: { id: show.id, title: show.title }, ...more,
  });
  let failed = [
    job(6, { message: "tmdb_unauthorized", needs_fix: true, fresh: true }), job(7, { message: "tmdb_unreachable" }),
    job(1, { message: "no_still", error: "No usable still found (TMDB has no still yet)" }),
    job(2, { type: "apply", message: "plex_unreachable", error: "Can't reach Plex at http://nas" }),
    job(3, { message: "tmdb_unauthorized", needs_fix: true, error: "TMDB refused the key (401). Check it in Settings." }),
  ];
  let running = [job(4, { status: "running", error: null, message: "Finding faces and open space", started_at: new Date(Date.now() - 65_000).toISOString() })];
  const waiting = [job(5, { status: "queued", error: null, message: null, type: "apply" })];
  let more = 0; // failures past the end of the list
  const summary = () => ({ running: running.length, queued: 40, failed: failed.length + more, paused: false });
  let hold = null;
  await page.route("**/api/queue", async (route) => {
    const json = { summary: summary(), running, failed, waiting };
    if (hold) await hold;
    await route.fulfill({ json });
  });
  await page.route("**/api/status", async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, queue: { ...json.queue, ...summary() } } });
  });
  const asked = [];
  let retried = 1;
  let needsFix = 0;
  for (const what of ["retry", "clear"])
    await page.route(`**/api/queue/${what}`, async (route) => {
      const { job_ids: ids } = route.request().postDataJSON();
      asked.push([what, ids ?? "all"]);
      if (retried || what === "clear") failed = ids ? failed.filter((j) => !ids.includes(j.id)) : failed.filter((j) => what === "retry" && j.needs_fix);
      await route.fulfill({ json: what === "retry" ? { retried, skipped_needs_fix: needsFix, skipped_artist: 0 } : { cleared: 1 } });
    });
  await page.goto(`${base}/queue`);
  await expect(page.locator("main").getByRole("heading", { level: 2 })).toHaveText(["Needs a look", "Running", "Waiting"]);
  await expect(page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: /^Activity/ })).toContainText("5 failed");
  const bad = part("Needs a look").getByRole("listitem");
  await expect(bad.nth(0)).toContainText("then press Fresh TMDB stills again on the show's page.");
  await expect(bad.nth(1)).toContainText("Check FrameTxt's internet connection, then try again.");
  failed = failed.slice(2);
  await expect(bad).toHaveCount(3);
  await expect(bad.nth(0)).toContainText("TMDB has no still yet");
  await expect(bad.nth(0).getByRole("link", { name: "Open the card", exact: true })).toHaveAttribute("href", `/cards/${ep.card_id}`);
  await expect(bad.nth(1)).toContainText("Check that it's running, then try again.");
  await expect(bad.nth(2)).toContainText("Fix that in Settings, then lay it out again from the show's page.");
  await expect(part("Running")).toContainText("Finding faces and open space");
  await expect(part("Running")).toContainText(/1 min \d+ s/);
  await expect(part("Waiting")).toContainText("and 39 more");

  // One that can't be done now stays, and FrameTxt says why.
  retried = 0;
  await page.getByRole("button", { name: "Try Harbor Lights S01 · E02 again" }).click();
  await expect(page.getByText("FrameTxt is still busy with that card. Try again when it's done.")).toBeVisible();
  retried = 1;

  // An answer from before the click doesn't bring the old list back, and the keyboard isn't sent to the top of the page.
  let go;
  hold = new Promise((done) => (go = done));
  await page.waitForRequest("**/api/queue");
  const late = hold;
  hold = null;
  await page.getByRole("button", { name: "Try Harbor Lights S01 · E02 again" }).click();
  await expect(bad).toHaveCount(2);
  go();
  await late;
  await page.waitForTimeout(300);
  await expect(bad).toHaveCount(2);
  expect(await page.evaluate(() => document.activeElement !== document.body)).toBe(true);
  await page.getByRole("button", { name: "Take Harbor Lights S01 · E01 off this list" }).click();
  await expect(bad).toHaveCount(1);
  failed = [job(1, {}), job(2, {}), ...failed];
  await expect(bad).toHaveCount(3);
  await page.getByRole("button", { name: "Try 2 again" }).click();
  await expect(bad).toHaveCount(1);
  failed = [job(1, {}), ...failed];
  await expect(bad).toHaveCount(2);
  await page.getByRole("button", { name: "Clear all" }).click();
  const question = page.getByRole("alertdialog", { name: "Clear 2 failed jobs?" });
  await question.getByRole("button", { name: "Cancel" }).click();
  // When it can't be done, that's said until the next press, and the keyboard is back on the button.
  const clearAll = page.getByRole("button", { name: "Clear all" });
  const yes = question.getByRole("button", { name: "Clear 2 failed jobs" });
  await page.route("**/api/queue/clear", (route) => route.fulfill({ status: 500, json: { detail: "The disk is full" } }), { times: 1 });
  await clearAll.press("Enter");
  await yes.click();
  await expect(page.getByText("The disk is full")).toBeVisible();
  await expect(clearAll).toBeFocused();
  await page.waitForResponse("**/api/queue");
  await expect(page.getByText("The disk is full")).toBeVisible();
  // FrameTxt out of reach for a moment: said once, and gone when it answers again.
  const away = page.getByText("Can't reach FrameTxt. Is the container running?");
  await page.route("**/api/queue/clear", (route) => route.abort(), { times: 1 });
  await page.route("**/api/queue", (route) => route.abort(), { times: 1 });
  await clearAll.click();
  await yes.click();
  await expect(page.getByText("The disk is full")).toHaveCount(0);
  await expect(away).toHaveCount(1);
  await expect(away).toHaveCount(0);
  await clearAll.click();
  await yes.click();
  await expect(part("Needs a look")).toHaveCount(0);
  expect(asked).toEqual([["retry", [2]], ["retry", [2]], ["clear", [1]], ["retry", "all"], ["clear", "all"]]);

  // More failures than the list shows: Try all again is there even when all of the shown ones need a setting fixed.
  failed = [job(3, { message: "tmdb_unauthorized", needs_fix: true })];
  more = 200;
  retried = 0;
  needsFix = 201;
  await expect(part("Needs a look")).toContainText("and 200 more");
  await page.getByRole("button", { name: "Try all again" }).click();
  await expect(page.getByText("Nothing was tried again: fix the problem in Settings first.")).toBeVisible();
  // With others that are only busy, that's what it says.
  failed = [job(1, {}), job(2, {}), ...failed];
  more = 0;
  await page.getByRole("button", { name: "Try 2 again" }).click();
  await expect(page.getByText("FrameTxt is still busy with those cards. Try again when it's done.")).toBeVisible();
  failed = [];
  await expect(part("Needs a look")).toHaveCount(0);

  // A list that can't be read says so, and is asked for again by itself.
  running = [];
  await page.route("**/api/queue", (route) => route.fulfill({ status: 500, json: { detail: "The disk is full" } }), { times: 1 });
  await expect(page.getByText("This list may be out of date.")).toBeVisible();
  await expect(page.getByText("This list may be out of date.")).toHaveCount(0);

  failed = [job(3, { message: "tmdb_unauthorized", needs_fix: true })];
  await page.getByRole("button", { name: "Fix Harbor Lights S01 · E03 in Settings" }).click();
  await expect(page).toHaveURL(`${base}/settings/tmdb`);

  // The tabs are two addresses, and the keyboard stays on them.
  await page.goBack();
  await history.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`${base}/history`);
  await expect(history).toHaveAttribute("aria-pressed", "true");
  await expect(history).toBeFocused();

  // History: under its days, by show and kind, and the same for the file.
  const today = part("Today").getByRole("listitem");
  await expect(today.filter({ hasText: "Card laid out" }).first()).toContainText("Harbor Lights · S01");
  await expect(today.filter({ hasText: /^.*Synced \d+ shows/ }).first()).toBeVisible();
  await expect(today.filter({ hasText: "Paused" }).first()).toBeVisible();
  await page.getByRole("combobox", { name: "What happened" }).click();
  await page.getByRole("option", { name: "Syncs" }).click();
  await expect(today.filter({ hasText: "Card laid out" })).toHaveCount(0);
  await expect(today.filter({ hasText: /Synced/ }).first()).toBeVisible();
  const file = page.getByRole("link", { name: "Export CSV" });
  await expect(file).toHaveAttribute("href", "/api/events.csv?kind=sync");
  await page.getByRole("combobox", { name: "Show", exact: true }).click();
  await page.getByRole("option", { name: "Harbor Lights" }).click();
  await expect(file).toHaveAttribute("href", `/api/events.csv?show_id=${show.id}&kind=sync`);
  await expect(page.getByText("Nothing like that yet.")).toBeVisible();
  const syncs = await page.request.get(`${base}/api/events.csv?kind=sync`);
  expect(await syncs.text()).not.toContain("card_laid_out");
  const csv = await page.request.get(`${base}/api/events.csv?show_id=${show.id}`);
  expect(await csv.text()).toContain("Harbor Lights");

  // Phone: the reason goes under the row, and nothing is wider than the screen.
  failed = [job(1, { message: "no_still", error: "No usable still found (TMDB has no still yet)" })];
  running = [job(4, { status: "running", error: null, started_at: new Date().toISOString() })];
  await page.setViewportSize({ width: 390, height: 844 });
  for (const at of ["/queue", "/history"]) {
    await page.goto(`${base}${at}`);
    await expect(page.locator("main").getByRole("listitem").first()).toBeVisible();
    await expect(at === "/queue" ? now : history).toHaveAttribute("aria-pressed", "true");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
}
