import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";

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
  await expect(filter(/with artist's cards$/)).toHaveCount(0);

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
  await filter(/with artist's cards$/).click();
  await expect(poster("The Quiet Year")).toBeVisible();
  await expect(poster("Harbor Lights")).toHaveCount(0);
  await filter(/with missing cards$/).click();
  await expect(poster("The Quiet Year")).toBeVisible();
  await filter(/not laid out$/).click();
  await expect(page.getByRole("heading", { name: /^Not laid out/ })).toBeVisible();
  await expect(poster("The Quiet Year")).toHaveCount(0);

  // The season row never scrolls up and down; on a phone many seasons still scroll sideways.
  await page.goto(`${base}/shows/${harbor.id}`);
  const row = page.getByRole("button", { name: /^Season 1/ }).first().locator("..");
  const scroll = () => row.evaluate((e) => ({ down: getComputedStyle(e).overflowY !== "visible" && e.scrollHeight > e.clientHeight, across: e.scrollWidth > e.clientWidth }));
  await row.waitFor();
  expect(await scroll()).toEqual({ down: false, across: false });
  await page.route(`**/api/shows/${harbor.id}`, async (route) => {
    const json = await (await route.fetch()).json();
    const more = Array.from({ length: 11 }, (_, i) => ({ ...json.seasons[0], season: i + 2, episodes: [] }));
    await route.fulfill({ json: { ...json, seasons: [...json.seasons, ...more] } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await page.getByRole("button", { name: /^Season 12/ }).waitFor();
  expect(await scroll()).toEqual({ down: false, across: true });
  await row.evaluate((e) => e.scrollTo(200, 0));
  expect(await row.evaluate((e) => e.scrollLeft)).toBe(200);
  await page.setViewportSize({ width: 1280, height: 900 });
  expect(await scroll()).toEqual({ down: false, across: false }); // on more lines instead
  await page.unroute(`**/api/shows/${harbor.id}`);

  // Laying out again says first how many cards changed by hand it replaces, and asks nothing when there are none.
  const { seasons } = await send(t, "GET", `/api/shows/${harbor.id}`);
  const edited = seasons.flatMap((s) => s.episodes).find((e) => e.card_id).card_id;
  const { version } = await send(t, "GET", `/api/cards/${edited}`);
  await send(t, "POST", `/api/cards/${edited}/versions`, { doc: version.layers });
  await page.reload();
  const again = page.getByRole("button", { name: "Lay out all again" });
  let asked = "";
  page.once("dialog", (d) => ((asked = d.message()), d.dismiss()));
  await again.click();
  await expect.poll(() => asked).toContain("1 card you changed by hand will be replaced.");
  await expect(again).toBeEnabled();
  expect((await send(t, "GET", `/api/cards/${edited}`)).version.version_no).toBe(2); // cancelled: nothing queued
  page.once("dialog", (d) => d.accept());
  await again.click();
  await expect(page.getByText(/episodes queued\./)).toBeVisible();
  await expect(again).toBeEnabled({ timeout: 60_000 });
  asked = "";
  page.once("dialog", (d) => ((asked = d.message()), d.accept()));
  const queued = page.waitForResponse((r) => r.url().endsWith(`/api/shows/${harbor.id}/layout`));
  await again.click();
  await queued;
  expect(asked).toBe("");
}
