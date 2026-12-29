import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut } from "./steps/servers.mjs";

/** The Library's list: New this week, picking shows, coming back to the same place, and the last sync. */
export default async function libraryList(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  // Many shows (made up), and new episodes this week.
  const names = Array.from({ length: 40 }, (_, i) => `Show ${String(i + 1).padStart(2, "0")}`);
  await page.route("**/api/shows", async (route) => {
    const json = await (await route.fetch()).json();
    const one = json.shows.find((s) => s.title === "Harbor Lights");
    json.shows.push(...names.map((title, i) => ({ ...one, id: 9000 + i, title })));
    const ep = { ...one.strip[0], show_id: one.id, show_title: one.title, first_seen_at: new Date().toISOString() };
    json.new_episodes = { ...json.new_episodes, total: 12, shows: 1, episodes: Array.from({ length: 12 }, (_, i) => ({ ...ep, id: 8000 + i })) };
    await route.fulfill({ json });
  });
  const counted = [];
  await page.route("**/api/shows/bulk/count", (route) => (counted.push(route.request().postDataJSON().show_ids), route.fulfill({ status: 500, json: {} })));
  await page.setViewportSize({ width: 1400, height: 900 });
  await page.goto(`${base}/`);

  // New this week scrolls sideways with its arrows, and can be hidden.
  const fresh = page.getByRole("region", { name: "New this week" });
  await expect(fresh.getByRole("button", { name: "Newer episodes" })).toBeDisabled();
  await fresh.getByRole("button", { name: "Older episodes" }).click();
  await expect(fresh.getByRole("button", { name: "Newer episodes" })).toBeEnabled();
  await fresh.getByRole("button", { name: "Hide" }).click();
  await page.reload();
  await expect(fresh.getByRole("button", { name: "Show" })).toBeVisible();
  await expect(fresh.getByRole("link")).toHaveCount(0);

  // Picking shows: a click, then a run with Shift. Escape stops.
  await page.getByRole("button", { name: "Pick shows" }).click();
  const box = (name) => page.getByRole("checkbox", { name: name });
  await box("Show 01").click();
  await box("Show 04").click({ modifiers: ["Shift"] });
  await expect(page.getByRole("status").filter({ hasText: "4 shows" })).toBeVisible();
  await expect(box("Show 03")).toBeChecked();
  await expect.poll(() => counted.at(-1)?.length).toBe(4);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("checkbox")).toHaveCount(0);

  // From a show, and from Settings, the way back is the same filter at the same place.
  await page.getByRole("button", { name: /^To review/ }).click();
  await expect(page.getByRole("link", { name: "The Quiet Year" })).toHaveCount(0);
  await page.evaluate(() => new Promise((done) => {
    window.addEventListener("scroll", () => setTimeout(done), { once: true }); // the page hears of it a frame later
    window.scrollTo(0, 700);
  }));
  await page.getByRole("link", { name: "Harbor Lights" }).dispatchEvent("click");
  await page.locator("main").getByRole("link", { name: "Library", exact: true }).click();
  await expect(page).toHaveURL(`${base}/?filter=to_review`);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(700);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("link", { name: "Back to Library" }).click();
  await expect(page).toHaveURL(`${base}/?filter=to_review`);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(700);

  // The last sync is said in the sidebar, in Settings, and on a phone; so is one that failed.
  const synced = page.locator("a:visible", { hasText: / synced / });
  await expect(synced).toHaveCount(1);
  await page.goto(`${base}/settings/about`);
  await expect(synced).toHaveCount(1);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base}/`);
  await expect(synced).toHaveCount(1);
  await page.route("**/api/status", async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, sync: { ...json.sync, status: "failed", message: "", error: "Made up" }, queue: { ...json.queue, failed: 3 } } });
  });
  await page.goto(`${base}/review`);
  const tabs = page.getByRole("navigation", { name: "Main" });
  await expect(tabs.getByRole("link", { name: /^Last sync failed/ })).toBeVisible();
  await expect(tabs.getByRole("link", { name: /^Activity.*3 failed$/ })).toBeVisible();
}
