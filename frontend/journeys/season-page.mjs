import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";
import { inMore } from "./steps/show.mjs";

/** Looking a season over on the show's page: ticking, New or Original, size, only cards to check, and the next step's button. */
export default async function seasonPage(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  await page.setViewportSize({ width: 1400, height: 900 });
  await page.goto(`${base}/shows/${id}`);

  // A refresh that fails leaves the page as it is, and it's asked again: by itself while cards are being made.
  const address = `**/api/shows/${id}`;
  const down = (route) => route.fulfill({ status: 503, json: { detail: "Made up" } });
  const heading = page.getByRole("heading", { name: "Harbor Lights" });
  const making = async (route) => {
    const json = await (await route.fetch()).json();
    const seasons = json.seasons.map((s) => ({ ...s, episodes: s.episodes.map((e) => (e.card_id ? { ...e, status: "generating" } : e)) }));
    await route.fulfill({ json: { ...json, seasons } });
  };
  await page.route(address, making);
  await page.reload();
  await expect(page.getByText(/in the queue/)).toBeVisible();
  await page.route(address, down);
  for (let i = 0; i < 2; i++) await page.waitForResponse((r) => r.url().endsWith(`/api/shows/${id}`) && r.status() === 503);
  await expect(heading).toBeVisible();
  await page.unroute(address);
  await expect(page.getByText(/in the queue/)).toHaveCount(0);
  await page.route(address, down);
  await (await inMore(page, /^Skip show/)).click();
  await expect(page.getByRole("alert")).toContainText("Made up");
  await expect(heading).toBeVisible();
  await page.unroute(address);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Don't skip" }).click();
  await expect(page.getByText("This show is skipped")).toHaveCount(0);
  // A refresh that fails late, after a newer one worked, isn't said.
  await page.route(address, making);
  await page.reload();
  await expect(page.getByText(/in the queue/)).toBeVisible();
  let fail;
  const held = new Promise((r) => (fail = r));
  let waiting = 0;
  await page.unroute(address);
  await page.route(address, async (route) => {
    if (waiting++) return route.continue();
    await held;
    await down(route);
  });
  await expect.poll(() => waiting).toBe(1);
  await (await inMore(page, /^Skip show/)).click();
  await expect(page.getByText("This show is skipped")).toBeVisible();
  const failed = page.waitForResponse((r) => r.url().endsWith(`/api/shows/${id}`) && r.status() === 503);
  fail();
  await (await failed).finished();
  await page.waitForTimeout(300); // for the page to use it
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Don't skip" }).click();
  await expect(page.getByText("This show is skipped")).toHaveCount(0);
  await page.unroute(address);
  // Nor does one that worked bring back how the show was before.
  await page.route(address, making);
  await page.reload();
  await expect(page.getByText(/in the queue/)).toBeVisible();
  await page.unroute(address);
  let old;
  const kept = new Promise((r) => (old = r));
  let polls = 0;
  await page.route(address, async (route) => {
    if (polls++) return route.continue();
    const response = await route.fetch();
    await kept;
    await route.fulfill({ response, headers: { ...response.headers(), "x-old": "1" } });
  });
  const isOld = page.waitForResponse((r) => r.headers()["x-old"] === "1");
  await expect.poll(() => polls).toBe(1);
  await page.waitForTimeout(300); // it has its answer
  await (await inMore(page, /^Skip show/)).click();
  await expect(page.getByText("This show is skipped")).toBeVisible();
  old();
  await (await isOld).finished();
  await page.waitForTimeout(300); // for the page to use it
  await expect(page.getByText("This show is skipped")).toBeVisible();
  await page.getByRole("button", { name: "Don't skip" }).click();
  await expect(page.getByText("This show is skipped")).toHaveCount(0);
  await page.unroute(address);
  // A show that's gone, or a page that never loaded, has only the message.
  await page.route(address, (route) => route.fulfill({ status: 404, json: { detail: "Show not found" } }));
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("Show not found");
  await expect(heading).toHaveCount(0);
  await page.unroute(address);
  await page.reload();

  // Ticks: one, a run with Shift, all; Escape lets go of them. Only cards to review have a box.
  const boxes = page.getByRole("checkbox", { name: /^Tick S/ });
  const bar = page.getByRole("status").filter({ hasText: "ticked" });
  await expect(boxes).toHaveCount(2);
  await boxes.first().click();
  await expect(bar).toContainText("1 ticked");
  await boxes.nth(1).click({ modifiers: ["Shift"] });
  await expect(bar).toContainText("2 ticked");
  await page.keyboard.press("Escape");
  await expect(bar).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Tick all 2 to review" })).toBeVisible();
  await boxes.first().focus();
  await page.keyboard.press("Space");
  await expect(boxes.first()).toBeChecked();

  // A run with Shift ticks the ones in between too (six cards, made up from the two).
  const six = async (route) => {
    const json = await (await route.fetch()).json();
    const seasons = json.seasons.map((s) => {
      const two = s.episodes.filter((e) => e.card_id);
      return { ...s, episodes: [0, 1, 2].flatMap((i) => two.map((e, j) => ({ ...e, id: e.id + i * 1000, card_id: e.card_id + i * 1000, episode: i * 2 + j + 1 }))) };
    });
    await route.fulfill({ json: { ...json, seasons } });
  };
  await page.route(`**/api/shows/${id}`, six);
  await page.reload();
  await expect(boxes).toHaveCount(6);
  await boxes.nth(1).click();
  await boxes.nth(4).click({ modifiers: ["Shift"] });
  await expect(bar).toContainText("4 ticked");
  await page.unroute(`**/api/shows/${id}`, six);
  await page.reload();
  await expect(boxes).toHaveCount(2);
  await boxes.first().click();

  // The picture the server had, and back.
  const picture = page.locator("main img[alt^='S01']").first();
  await expect(picture).toHaveAttribute("src", /\/api\/cards\//);
  await page.getByRole("button", { name: "Original" }).click();
  await expect(picture).not.toHaveAttribute("src", /\/api\/cards\//);
  await page.getByRole("button", { name: "New cards" }).click();

  // The size is remembered.
  const wide = async () => (await picture.boundingBox()).width;
  const before = await wide();
  const size = page.getByRole("slider", { name: "Card size" });
  await size.focus();
  await page.keyboard.press("End");
  await expect.poll(wide).toBeGreaterThan(before);
  const after = await wide();
  await page.reload();
  await expect.poll(wide).toBe(after);

  // Approving the ticked one leaves the other, then sending is the next step once all are approved.
  await boxes.first().click();
  await bar.getByRole("button", { name: "Approve 1" }).click();
  await expect(page.getByText("1 card approved.")).toBeVisible();
  await expect(boxes).toHaveCount(1);
  await page.getByRole("button", { name: "Approve 1", exact: true }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Approve 1 card" }).click();
  await page.getByRole("button", { name: /^Send 2 to / }).click();
  await page.getByRole("alertdialog", { name: /^Send 2 approved cards to / }).getByRole("button", { name: "Send 2 cards" }).click();
  await expect(page.getByText("Sent", { exact: true })).toHaveCount(2, { timeout: 60_000 });

  // Nothing left to check. Skipping is in More, and undone from the bar that says so.
  await page.getByRole("checkbox", { name: /Only cards to check/ }).click();
  await expect(page.getByText(/^Nothing to check in Season 1/)).toBeVisible();
  await (await inMore(page, /^Skip show/)).click();
  await expect(page.getByText("This show is skipped")).toBeVisible();
  await page.getByRole("button", { name: "Don't skip" }).click();
  await expect(page.getByText("This show is skipped")).toHaveCount(0);

  // With another server: names when every server has the card, a pill for each when one doesn't, also in Review.
  let states = {};
  await page.route(`**/api/shows/${id}`, async (route) => {
    const json = await (await route.fetch()).json();
    const tofa = { server_id: 5, name: "Attic", found: true, copies: 1, state: "", ...states };
    const seasons = json.seasons.map((s) => ({ ...s, episodes: s.episodes.map((e) => (e.card_id ? { ...e, main: { state: states.main ?? "sent", error: null }, status: states.status ?? e.status, others: [{ ...tofa, sent_version_id: e.version_id }] } : e)) }));
    await route.fulfill({ json: { ...json, seasons, servers: [{ server_id: 5, name: "Attic", kind: "tofa", held: false, show_found: true }] } });
  });
  states = { state: "sent" };
  await page.reload();
  await expect(page.getByText(/, Attic$/)).toHaveCount(2);
  states = { state: "stale" };
  await page.reload();
  await page.getByRole("button", { name: /^Attic · changed there/ }).first().click();
  await expect(page.getByText("Attic shows another picture").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByText("Attic shows another picture")).toHaveCount(0);
  states = { state: "", held: true, main: "unsent", status: "needs_review" };
  await page.reload();
  await expect(page.getByText(/waits for its mapping/)).toHaveCount(2);
  // Escape on a pill's panel keeps the ticks.
  states = { state: "stale", main: "stale", status: "stale" };
  await page.reload();
  await boxes.first().click();
  await page.getByRole("button", { name: /^Attic · changed there/ }).first().click();
  await page.keyboard.press("Escape");
  await expect(bar).toContainText("1 ticked");

  // Less motion: the header is there at once.
  const fade = () => page.locator(".animate-blur-fade").evaluate((e) => getComputedStyle(e).animationDuration);
  expect(await fade()).toBe("0.4s");
  await page.evaluate(() => localStorage.setItem("frametxt.motion", "less"));
  await page.reload();
  await expect(page.getByRole("heading", { name: "Harbor Lights" })).toBeVisible();
  expect(await fade()).toBe("0s");
}
