import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";
import { inMore } from "./steps/show.mjs";

/** The Library's filters count artists' cards, and the show page says what laying out again replaces. */
export default async function libraryAndShow(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const harbor = shows.find((s) => s.title === "Harbor Lights");
  const poster = (title) => page.getByRole("link", { name: title });
  const filter = (name) => page.getByRole("button", { name });

  // AURA is off: only FrameTxt's cards count, and nothing is said about artists.
  await page.goto(`${base}/?filter=laid_out`);
  await expect(poster("Harbor Lights")).toBeVisible();
  await expect(poster("The Quiet Year")).toHaveCount(0);
  await expect(filter(/^With artist's cards/)).toHaveCount(0);

  // AURA is on (its part is made up): The Quiet Year has only an artist's cards.
  const coverage = { "Harbor Lights": { artist: 0, frametxt: 2, missing: 1 }, "The Quiet Year": { artist: 1, frametxt: 0, missing: 1 } };
  const none = { artist: 0, frametxt: 0, missing: 2 };
  await page.route("**/api/shows", async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, aura: true, shows: json.shows.map((s) => ({ ...s, coverage: coverage[s.title] ?? none })) } });
  });
  await page.goto(`${base}/?filter=laid_out`);
  await expect(poster("Harbor Lights")).toBeVisible();
  await expect(poster("The Quiet Year")).toBeVisible();
  await filter(/^With artist's cards/).click();
  await expect(poster("The Quiet Year")).toBeVisible();
  await expect(poster("Harbor Lights")).toHaveCount(0);
  await filter(/^With missing cards/).click();
  await expect(poster("The Quiet Year")).toBeVisible();
  await filter(/^Not laid out/).click();
  await expect(filter(/^Not laid out/)).toHaveAttribute("aria-pressed", "true");
  await expect(poster("The Quiet Year")).toHaveCount(0);

  // Seasons are tabs, and a menu when they don't fit. The page never scrolls sideways.
  await page.goto(`${base}/shows/${harbor.id}`);
  const tabs = page.getByRole("group", { name: "Season" });
  const menu = page.getByRole("combobox", { name: "Season" });
  await expect(tabs.getByRole("button", { name: /^Season 1/ })).toHaveAttribute("aria-pressed", "true");
  await expect(menu).toHaveCount(0);
  await page.route(`**/api/shows/${harbor.id}`, async (route) => {
    const json = await (await route.fetch()).json();
    const more = Array.from({ length: 11 }, (_, i) => ({ ...json.seasons[0], season: i + 2, episodes: [] }));
    await route.fulfill({ json: { ...json, seasons: [...json.seasons, ...more] } });
  });
  await page.reload();
  await expect(menu).toBeVisible();
  await expect(tabs).toHaveCount(0);
  await menu.click();
  await page.getByRole("option", { name: /^Season 12/ }).click();
  await expect(menu).toContainText("Season 12");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await page.setViewportSize({ width: 2400, height: 900 });
  await expect(tabs.getByRole("button", { name: /^Season 12/ })).toHaveAttribute("aria-pressed", "true"); // they fit now
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.unroute(`**/api/shows/${harbor.id}`);

  // Laying out again says first how many cards changed by hand it replaces, and asks nothing when there are none.
  const { seasons } = await send(t, "GET", `/api/shows/${harbor.id}`);
  const edited = seasons.flatMap((s) => s.episodes).find((e) => e.card_id).card_id;
  const { version } = await send(t, "GET", `/api/cards/${edited}`);
  await send(t, "POST", `/api/cards/${edited}/versions`, { doc: version.layers });
  await page.reload();
  const again = async () => (await inMore(page, /^Lay out all again/)).click();
  const more = page.getByRole("button", { name: "More" });
  const asked = page.getByRole("alertdialog", { name: /^Lay out \d+ episodes again\?$/ });
  await again();
  await expect(asked).toContainText("1 card you changed by hand will be replaced.");
  await expect(asked.getByRole("button", { name: "Cancel" })).toBeFocused(); // a yes loses something
  await asked.getByRole("button", { name: "Cancel" }).click();
  await expect(asked).toHaveCount(0);
  await expect(more).toBeFocused(); // what was chosen went away with its menu
  expect((await send(t, "GET", `/api/cards/${edited}`)).version.version_no).toBe(2); // cancelled: nothing queued
  await again();
  await asked.getByRole("button", { name: /^Lay out \d+ again$/ }).click();
  await expect(page.getByText(/episodes queued\./)).toBeVisible();
  await expect(page.getByText(/in the queue/)).toHaveCount(0, { timeout: 60_000 });
  const queued = page.waitForResponse((r) => r.url().endsWith(`/api/shows/${harbor.id}/layout`));
  await again();
  await queued; // without a question

  // Library's bar says when Approve or Stop skipping didn't work, and a window opened after that starts without it.
  const busy = async () => {
    const { queue } = await send(t, "GET", "/api/status");
    return queue.queued + queue.running;
  };
  await expect.poll(busy, { timeout: 60_000 }).toBe(0);
  await page.goto(`${base}/`);
  await page.getByRole("button", { name: "Pick shows" }).click();
  await page.getByRole("checkbox", { name: "Harbor Lights" }).click();
  const bar = page.getByRole("status").filter({ hasText: "1 show" });
  const failed = page.getByText("Made up");
  await page.route("**/api/shows/bulk", (route) => route.fulfill({ status: 503, json: { detail: "Made up" } }));
  await bar.getByRole("button", { name: /^Approve/ }).click();
  await expect(bar).toContainText("Made up");
  await bar.getByRole("button", { name: "More" }).click();
  await page.getByRole("menuitem", { name: /^Skip these shows/ }).click();
  const skip = page.getByRole("alertdialog", { name: "Skip 1 show?" });
  await expect(skip).toBeVisible();
  await expect(failed).toHaveCount(0);
  await skip.getByRole("button", { name: "Skip 1 show" }).click();
  await expect(skip).toContainText("Made up"); // said in the window while it's open
  await expect(failed).toHaveCount(1);
  await skip.getByRole("button", { name: "Cancel" }).click();
  await expect(failed).toHaveCount(0);
  await send(t, "PUT", `/api/shows/${harbor.id}/skip`, { skipped: true, season: null });
  await bar.getByRole("button", { name: "Clear" }).click();
  await page.getByRole("checkbox", { name: "Harbor Lights" }).click();
  await bar.getByRole("button", { name: "More" }).click();
  await page.getByRole("menuitem", { name: /^Stop skipping these shows/ }).click();
  await expect(bar).toContainText("Made up");
  await page.unroute("**/api/shows/bulk");
  await bar.getByRole("button", { name: "More" }).click();
  await page.getByRole("menuitem", { name: /^Stop skipping these shows/ }).click();
  await expect(page.getByText("1 show not skipped any more.")).toBeVisible();
}
