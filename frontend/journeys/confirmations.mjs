import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";
import { inMore } from "./steps/show.mjs";

/** The "are you sure?" window: what means no, where the keyboard goes, and leaving the editor with changes not saved. */
export default async function confirmations(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  const sent = [];
  page.on("request", (r) => r.method() === "POST" && sent.push(new URL(r.url()).pathname));

  // Cancel, Escape and a click outside all mean no, and the keyboard goes back to the button that asked.
  await page.goto(`${base}/shows/${id}`);
  const approve = page.getByRole("button", { name: /^Approve \d+$/ });
  const question = page.getByRole("alertdialog", { name: /^Approve \d+ cards\?$/ });
  const yes = question.getByRole("button", { name: /^Approve \d+ cards$/ });
  for (const no of [() => question.getByRole("button", { name: "Cancel" }).click(), () => page.keyboard.press("Escape"), () => page.mouse.click(20, 20)]) {
    await approve.click();
    await expect(yes).toBeFocused();
    await no();
    await expect(question).toHaveCount(0);
    await expect(approve).toBeFocused();
  }
  // A double-click asks, and its second click answers nothing.
  await approve.dblclick();
  await expect(yes).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(question).toHaveCount(0);
  // Going back in the browser means no too, without loading the page again.
  await page.locator("main").getByRole("link", { name: "Library", exact: true }).click();
  await page.locator(`main a[href^="/shows/${id}"]`).first().click();
  await page.evaluate(() => (window.samePage = true));
  await approve.click();
  await expect(question).toBeVisible();
  await page.goBack();
  await expect(question).toHaveCount(0);
  expect(await page.evaluate(() => window.samePage)).toBe(true);
  await page.goForward();

  // Tab stays inside.
  await approve.click();
  await expect(yes).toBeFocused();
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press("Tab");
    expect(await question.evaluate((w) => w.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(question).toHaveCount(0);

  // At every text size it's in the middle, and all of it can be seen.
  for (const size of ["larger", "largest", "default"]) {
    await page.evaluate((s) => localStorage.setItem("frametxt.textsize", s), size);
    await page.reload();
    await approve.click();
    await expect(yes).toBeFocused();
    await expect.poll(() => question.evaluate((w) => {
      const r = w.getBoundingClientRect();
      const page = w.parentElement.getBoundingClientRect();
      return Math.abs(r.left + r.right - page.left - page.right) < 2 && Math.abs(r.top + r.bottom - page.top - page.bottom) < 2 && r.top >= 0 && r.left >= 0;
    })).toBe(true);
    await page.keyboard.press("Escape");
    await expect(question).toHaveCount(0);
  }
  expect(sent.filter((p) => p.endsWith("/approve"))).toEqual([]);

  // The second click of a double-click isn't an answer on Cancel either, and one question waits for another.
  let answer;
  const held = new Promise((r) => (answer = r));
  await page.route("**/layout/count?*", async (route) => {
    await held;
    await route.fulfill({ json: { episodes: 2, ai_requests: 2, model: "llava", skipped: 0, by_hand: 1 } });
  });
  await (await inMore(page, /^Lay out all again/)).click();
  await approve.click();
  await expect(question).toBeVisible();
  const again = page.getByRole("alertdialog", { name: "Lay out 2 episodes again?" });
  const counted = page.waitForResponse(/layout\/count/);
  answer();
  await (await counted).finished();
  await page.waitForTimeout(300); // for the page to ask
  await expect(question).toBeVisible();
  await expect(again).toHaveCount(0);
  await question.getByRole("button", { name: "Cancel" }).click();
  await expect(again).toContainText("2 requests to your AI model (llava)");
  await again.getByRole("button", { name: "Cancel" }).dispatchEvent("click", { detail: 2 });
  await expect(again).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(again).toHaveCount(0);
  await expect(approve).toBeFocused();
  await page.unroute("**/layout/count?*");

  // A window with a field, too: it's taller, starts in the field, and gives the keyboard back.
  const over = page.getByRole("button", { name: "Start over", exact: true });
  const deleting = page.getByRole("alertdialog", { name: "Delete everything?" });
  for (const [size, theme, viewport] of [["largest", "light", { width: 390, height: 640 }], ["larger", "dark", { width: 1280, height: 600 }], ["default", "dark", { width: 1280, height: 900 }]]) {
    await page.setViewportSize(viewport);
    await page.goto(`${base}/settings/storage`);
    await page.evaluate(([s, t]) => (localStorage.setItem("frametxt.textsize", s), localStorage.setItem("frametxt.theme", t)), [size, theme]);
    await page.reload();
    await over.click();
    await expect(deleting.getByRole("textbox").first()).toBeFocused();
    expect(await deleting.evaluate((w) => getComputedStyle(w).backgroundColor)).toBe(theme === "light" ? "rgb(255, 255, 255)" : "rgb(35, 35, 39)");
    expect(await deleting.evaluate((w) => {
      const r = w.getBoundingClientRect();
      const page = w.parentElement.getBoundingClientRect();
      return r.top >= page.top && r.bottom <= page.bottom + 1 && r.left >= page.left && r.right <= page.right + 1;
    })).toBe(true);
    await page.keyboard.press("Escape");
    await expect(deleting).toHaveCount(0);
    await expect(over).toBeFocused();
  }

  // The editor asks before leaving changes, by its link and by its keys, which wait while it asks.
  const { seasons } = await send(t, "GET", `/api/shows/${id}`);
  const card = seasons.flatMap((s) => s.episodes).find((e) => e.card_id).card_id;
  await page.goto(`${base}/cards/${card}`);
  const save = page.getByRole("button", { name: "Save", exact: true });
  await page.getByRole("switch", { name: "Letter shadow" }).click();
  await expect(save).toBeEnabled();
  const leave = page.getByRole("alertdialog", { name: "Leave without saving?" });
  await page.getByRole("link", { name: /^Back to / }).click();
  await expect(leave.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("a"); // Approve and next, when nothing is asked
  await page.keyboard.press("Enter");
  await expect(leave).toHaveCount(0);
  await expect(page).toHaveURL(`${base}/cards/${card}`);
  await expect(save).toBeEnabled();
  expect(sent.filter((p) => p.endsWith("/approve") || p.endsWith("/versions"))).toEqual([]);
  // After a click on nothing, no old field gets the keyboard, or the shortcuts would stop.
  await page.getByRole("heading", { level: 1 }).click();
  for (const key of ["ArrowRight", "l"]) {
    await page.keyboard.press(key);
    await expect(leave).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(leave).toHaveCount(0);
    expect(await page.evaluate(() => new Promise((r) => setTimeout(() => r(document.activeElement.tagName), 100)))).toBe("BODY");
  }
  await page.getByRole("link", { name: /^Back to / }).click();
  await leave.getByRole("button", { name: "Leave without saving" }).click();
  await expect(page).not.toHaveURL(`${base}/cards/${card}`);

  // Yes does it.
  await page.goto(`${base}/shows/${id}`);
  await approve.click();
  await yes.click();
  await expect(page.getByText(/cards approved\.$/)).toBeVisible();
}
