import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";

/** The sidebar, the list of settings in its place, quick search, and old addresses. */
export default async function gettingAround(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  await page.setViewportSize({ width: 1400, height: 900 });

  // The sidebar shrinks to icons, and stays that way in this browser.
  await page.goto(`${base}/`);
  const main = page.getByRole("navigation", { name: "Main" }).first();
  await expect(main.getByRole("link", { name: /^Review.*waiting for you$/ })).toBeVisible();
  await page.getByRole("button", { name: "Shrink the sidebar to icons" }).click();
  await page.reload();
  const grow = page.getByRole("button", { name: "Show the whole sidebar" });
  await expect(grow).toBeVisible();
  await main.getByRole("link", { name: "Activity" }).click();
  await expect(page.getByRole("heading", { name: "Activity" })).toBeVisible();
  await page.getByRole("button", { name: "History" }).click();
  await expect(page).toHaveURL(`${base}/history`);
  await expect(main.getByRole("link", { name: "Activity" })).toHaveAttribute("aria-current", "page");
  await grow.click();

  // In Settings the list of settings takes its place, with a way back.
  await main.getByRole("link", { name: "Settings" }).click();
  const list = page.getByRole("navigation", { name: "Settings" });
  await expect(main).toBeHidden();
  await list.getByRole("link", { name: "Appearance" }).click();
  await expect(page.getByRole("heading", { name: "Appearance" })).toBeVisible();
  await page.getByRole("link", { name: "Back to Library" }).click();
  await expect(page.getByRole("heading", { name: "Library" })).toBeVisible();

  // Quick search: a show, by keyboard. Escape closes it, and the keyboard goes back.
  const search = page.getByRole("dialog", { name: "Quick search" });
  const field = search.getByRole("combobox");
  const open = () => page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(field).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(search).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Search", exact: true })).toBeFocused();
  // It opens after a menu on the page was used too.
  await page.getByRole("combobox", { name: "Sort shows" }).click();
  await page.getByRole("option", { name: "Most to review" }).click();
  await expect(page.getByRole("option")).toHaveCount(0);
  await open();
  await page.keyboard.type("harbor");
  await expect(search.getByRole("option", { name: /^Harbor Lights/ })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`${base}/shows/${id}`);
  await expect(search).toHaveCount(0);

  // A setting by what's on its page.
  await open();
  await page.keyboard.type("text size");
  await search.getByRole("option", { name: /^Text size/ }).click();
  await expect(page).toHaveURL(`${base}/settings/appearance#accessibility`);
  await open();
  await page.keyboard.type("no such thing");
  await expect(search.getByText("Nothing found. Try another word.")).toBeVisible();
  await page.keyboard.press("Escape");

  // An action asks first, on the show's page, and only once.
  const sent = [];
  page.on("request", (r) => r.method() === "POST" && sent.push(new URL(r.url()).pathname));
  const question = page.getByRole("alertdialog", { name: /^Approve \d+ cards\?$/ });
  await open();
  await page.keyboard.type("harbor");
  await search.getByRole("option", { name: /^Approve \d+ cards in Harbor Lights/ }).click();
  await expect(question).toBeVisible();
  await expect(page).toHaveURL(`${base}/shows/${id}`);
  await question.getByRole("button", { name: "Cancel" }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: /^Approve \d+$/ })).toBeVisible();
  await expect(question).toHaveCount(0);
  expect(sent).toEqual([]);
  // Asked for on the show's own page, it adds no step to Back.
  const steps = () => page.evaluate(() => history.length);
  const was = await steps();
  await open();
  await page.keyboard.type("harbor");
  await search.getByRole("option", { name: /^Approve \d+ cards in Harbor Lights/ }).click();
  await question.getByRole("button", { name: "Cancel" }).click();
  expect(await steps()).toBe(was);

  // Leaving the editor with changes not saved asks, from quick search and the sidebar too.
  const { seasons } = await send(t, "GET", `/api/shows/${id}`);
  const card = seasons.flatMap((s) => s.episodes).find((e) => e.card_id).card_id;
  await page.goto(`${base}/cards/${card}`);
  await page.getByRole("switch", { name: "Letter shadow" }).click();
  const leave = page.getByRole("alertdialog", { name: "Leave without saving?" });
  await open();
  await page.keyboard.type("harbor");
  await expect(search.getByRole("option", { name: /^Harbor Lights/ })).toBeVisible();
  await page.keyboard.press("Enter");
  await leave.getByRole("button", { name: "Cancel" }).click();
  await expect(main).toHaveCount(0); // the editor has the whole window
  await page.getByRole("link", { name: "Back to Harbor Lights" }).click();
  await leave.getByRole("button", { name: "Leave without saving" }).click();
  await expect(page).toHaveURL(`${base}/shows/${id}?season=1`);

  // Old addresses still work.
  await page.goto(`${base}/shows/${id}/series`);
  await expect(page).toHaveURL(`${base}/shows/${id}`);
  await page.goto(`${base}/review?show=${id}&card=${card}&view=season`);
  await expect(page).toHaveURL(`${base}/shows/${id}?season=1&card=${card}`);
  await expect(page.getByText("You were here")).toBeVisible();
  await page.goto(`${base}/shows/${id}?card=${card}`); // what an old link to a card that isn't waiting becomes
  await expect(page.getByText("You were here")).toBeVisible();
  await page.keyboard.press("g");
  await expect(page).toHaveURL(`${base}/review?show=${id}&card=${card}`);
  // It opens the card's own season, not the first one (the show's cards are made up as Season 2's).
  const later = async (route) => {
    const json = await (await route.fetch()).json();
    const [one] = json.seasons;
    const first = { ...one, episodes: one.episodes.map((e) => ({ ...e, id: e.id + 1000, card_id: null, version_id: null })) };
    await route.fulfill({ json: { ...json, seasons: [first, { ...one, season: 2 }] } });
  };
  await page.route(`**/api/shows/${id}`, later);
  await page.goto(`${base}/shows/${id}?card=${card}`);
  await expect(page.getByText("You were here")).toBeVisible();
  await page.unroute(`**/api/shows/${id}`, later);

  // Phone: four tabs; search and the library are behind buttons.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base}/`);
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveText([/^Library/, /^Review/, /^Activity/, /^Settings/]);
  await page.getByRole("button", { name: "Search, library and sort" }).click();
  await page.getByPlaceholder("Search shows").fill("quiet");
  await expect(page.locator("main").getByRole("link", { name: "Harbor Lights" })).toHaveCount(0);
  await expect(page.locator("main").getByRole("link", { name: "The Quiet Year" })).toBeVisible();
}
