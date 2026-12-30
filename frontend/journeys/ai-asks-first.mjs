import { makeAccount } from "./steps/account.mjs";
import { connectPlex, send } from "./steps/servers.mjs";

/** The show page says what a layout sends to the AI model, also when AI placement was turned on since the page loaded. */
export default async function aiAsksFirst(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  const laidOut = [];
  page.on("request", (r) => r.method() === "POST" && r.url().endsWith("/layout") && laidOut.push(r.url()));
  // With an artist's card on one episode (made up), a missing one has a button of its own, and so does the season.
  await page.route(`**/api/shows/${id}`, async (route) => {
    const json = await (await route.fetch()).json();
    Object.assign(json.seasons[0].episodes[1], { artist: { creator: "mia", set_title: "Set" }, artist_covers: true, artist_pick: false, status: "artist" });
    await route.fulfill({ json: { ...json, aura: { off: false, creator: "mia", sets: 1, suggest_style: false, put_back: 0 } } });
  });
  await page.goto(`${base}/shows/${id}`);
  await expect(page.getByRole("heading", { name: "Harbor Lights" })).toBeVisible();
  const { style } = await send(t, "GET", `/api/shows/${id}/style`);
  await send(t, "PUT", `/api/shows/${id}/style`, { style: { ...style, placement: "ai" }, apply: false }); // in another tab

  const ask = page.getByRole("alertdialog");
  const asks = async (button, text) => {
    await button.click();
    await expect(ask).toContainText(text);
    await ask.getByRole("button", { name: "Cancel" }).click();
    await expect(ask).toHaveCount(0);
    // Loaded again since, the page would know: back to before.
    await send(t, "PUT", `/api/shows/${id}/style`, { style: { ...style, placement: "rules" }, apply: false });
    await page.reload();
    await expect(page.getByRole("heading", { name: "Harbor Lights" })).toBeVisible();
    await send(t, "PUT", `/api/shows/${id}/style`, { style: { ...style, placement: "ai" }, apply: false });
  };
  await asks(page.getByRole("button", { name: /^Lay out \d+$/ }).first(), "2 requests to your AI model");
  await asks(page.getByTitle("Lay it out with this title anyway"), "1 request to your AI model");
  await asks(page.getByRole("button", { name: "Lay out", exact: true }), "1 request to your AI model");
  await asks(page.getByText("1 episode has no artist card").locator("xpath=../..").getByRole("button"), "2 requests to your AI model");
  expect(laidOut).toEqual([]);

  // A double-click asks once, and leaving before it's asked means no.
  const untitled = page.getByTitle("Lay it out with this title anyway");
  await untitled.dblclick();
  await expect(ask).toBeVisible();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300); // for a second question
  await expect(ask).toHaveCount(0);
  let answer;
  const held = new Promise((r) => (answer = r));
  const slow = async (route) => {
    await held;
    await route.fallback();
  };
  await page.route(`**/api/shows/${id}`, slow);
  const asked = page.waitForRequest((r) => r.url().endsWith(`/api/shows/${id}`));
  await untitled.click();
  await asked;
  await page.locator("main").getByRole("link", { name: "Library", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Library" })).toBeVisible();
  const came = page.waitForResponse((r) => r.url().endsWith(`/api/shows/${id}`));
  answer();
  await (await came).finished();
  await page.waitForTimeout(300); // for the page to use it
  await expect(ask).toHaveCount(0);
  // Without AI there's nothing to ask, so leaving doesn't stop it.
  await page.unroute(`**/api/shows/${id}`, slow);
  await send(t, "PUT", `/api/shows/${id}/style`, { style: { ...style, placement: "rules" }, apply: false });
  await page.goto(`${base}/shows/${id}`);
  let answerThis;
  const heldThis = new Promise((r) => (answerThis = r));
  await expect(page.getByRole("button", { name: "Lay out", exact: true })).toBeVisible();
  await page.route(`**/api/shows/${id}`, async (route) => {
    await heldThis;
    await route.fallback();
  });
  expect(laidOut).toEqual([]);
  await page.getByRole("button", { name: "Lay out", exact: true }).click();
  await page.locator("main").getByRole("link", { name: "Library", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Library" })).toBeVisible();
  answerThis();
  await expect.poll(() => laidOut.length).toBe(1);
  laidOut.length = 0;
  await send(t, "PUT", `/api/shows/${id}/style`, { style: { ...style, placement: "ai" }, apply: false });
  await page.goto(`${base}/shows/${id}`);

  // When that can't be asked, nothing is sent.
  await page.unroute(`**/api/shows/${id}`);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Harbor Lights" })).toBeVisible();
  await page.route(`**/api/shows/${id}`, (route) => route.fulfill({ status: 503, json: { detail: "Made up" } }));
  await page.getByTitle("Lay it out with this title anyway").click();
  await expect(page.getByText("Made up").first()).toBeVisible();
  await expect(ask).toHaveCount(0);
  expect(laidOut).toEqual([]);
}
