import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";

/** The card editor's keys, what a phone still says, and picking between an artist's card and FrameTxt's. */
export default async function cardEditorKeys(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  const { seasons } = await send(t, "GET", `/api/shows/${id}`);
  const [first, second] = seasons.flatMap((s) => s.episodes).filter((e) => e.card_id);
  const card = first.card_id;
  const detail = () => send(t, "GET", `/api/cards/${card}`);

  const button = (name) => page.getByRole("button", { name, exact: true });
  const title = page.getByRole("textbox", { name: "Title" });
  const save = button("Save");
  const asks = (path) => page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname.endsWith(path));
  // Changes what the server says about the first card.
  let change = null;
  await page.route(`**/api/cards/${card}`, async (route) => {
    const res = await route.fetch();
    return change ? route.fulfill({ json: change(await res.json()) }) : route.fulfill({ response: res });
  });
  const open = async () => {
    await page.goto(`${base}/cards/${card}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  };

  // Undo and redo by key, and none of the letters do anything while typing.
  await page.setViewportSize({ width: 1440, height: 800 });
  await open();
  const was = await title.inputValue();
  await title.click();
  await page.keyboard.press("End");
  await page.keyboard.type(" slate"); // A, L, S, T and E are all keys here
  await expect(title).toHaveValue(`${was} slate`);
  await expect(page).toHaveURL(`${base}/cards/${card}`);
  const spot = page.getByRole("group", { name: "Where the text goes" }).getByRole("button", { name: "Bottom left" });
  await spot.click();
  await expect(spot).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("ControlOrMeta+z");
  await expect(spot).toHaveAttribute("aria-pressed", "false");
  await page.keyboard.press("ControlOrMeta+Shift+z");
  await expect(spot).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("ControlOrMeta+s");
  await expect.poll(async () => (await detail()).version.layers.zone).toBe("bottom_left");
  await expect(button("Undo")).toBeDisabled();

  // C compares, T asks TMDB, S puts the next still on, L lays out again.
  await page.keyboard.press("c");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const answers = (path) => page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith(path));
  const answered = answers("/stills/tmdb");
  await page.keyboard.press("t");
  await (await answered).finished();
  change = (d) => ({ ...d, stills: [...d.stills, { ...d.stills[0], id: 9999 }] });
  await open();
  await expect(title).toBeEnabled();
  const asked = asks("/draft");
  await page.keyboard.press("s");
  expect((await asked).postDataJSON().still_id).toBe(9999);
  await expect(page.getByRole("alert")).toBeVisible(); // there's no such still: the card stays as it was
  await expect(save).toBeDisabled();
  change = null;
  await open();
  await expect(title).toBeEnabled();
  // With AI placement on for the show, it says what that sends first, also when Lay out all again would leave the card alone.
  const { style } = await send(t, "GET", `/api/shows/${id}/style`);
  await send(t, "PUT", `/api/shows/${id}/style`, { style: { ...style, placement: "ai" }, apply: false }); // in another tab
  const ask = page.getByRole("alertdialog", { name: "Lay out this card again?" });
  for (const skipped of [false, true]) {
    await send(t, "PUT", `/api/shows/${id}/skip`, { skipped, season: null });
    await page.keyboard.press("l");
    await expect(ask, skipped ? "a skipped show" : "a show").toContainText("1 request to your AI model");
    await ask.getByRole("button", { name: "Cancel" }).click();
    await expect(ask).toHaveCount(0);
  }
  await send(t, "PUT", `/api/shows/${id}/skip`, { skipped: false, season: null });
  await send(t, "DELETE", `/api/shows/${id}/style`);
  const versions = (await detail()).versions.length;
  const queued = answers("/layout");
  await page.keyboard.press("l");
  await (await queued).finished();
  await expect.poll(async () => (await detail()).versions.length).toBe(versions + 1);
  await expect.poll(async () => (await detail()).card.status).toBe("needs_review");
  await open();
  await expect(title).toBeEnabled();
  await page.keyboard.press("a");
  await expect(page).toHaveURL(`${base}/cards/${second.card_id}`);
  expect((await detail()).card.status).toBe("approved");

  // A phone says where the card stands too, and sending is in the menu.
  await page.setViewportSize({ width: 390, height: 664 });
  await open();
  await expect(page.getByText("Approved", { exact: true })).toBeVisible();
  await button("More").click();
  await expect(page.getByRole("menuitem", { name: /^Send to/ })).toBeVisible();
  await page.keyboard.press("Escape");

  // With an artist's card on the server it's a choice: no Approve, and A does nothing.
  await page.setViewportSize({ width: 1440, height: 800 });
  change = (d) => ({ ...d, card: { ...d.card, status: "needs_review" }, artist: { creator: "mia", set_title: "Set", covers: true, pick: true, history: [] } });
  const sent = [];
  await page.route(`**/api/cards/${card}/{approve,apply,pick}`, (route) => {
    sent.push(new URL(route.request().url()).pathname.split("/").pop() + (route.request().postData() ?? ""));
    return route.fulfill({ json: { ok: true } });
  });
  await open();
  await expect(button("Keep the artist's card")).toBeVisible();
  await expect(button("Approve and next")).toHaveCount(0);
  await page.keyboard.press("a");
  // Editing FrameTxt's card has a way back, asks before dropping a change, and sends nothing.
  await button("Edit FrameTxt's card").click();
  await expect(title).toBeEnabled();
  await expect(button("Approve and next")).toHaveCount(0);
  await page.getByRole("heading", { level: 1 }).click();
  await page.keyboard.press("a");
  await title.fill("Not kept");
  await expect(save).toBeEnabled();
  await button("Back to the choice").click();
  await page.getByRole("alertdialog", { name: "Leave without saving?" }).getByRole("button", { name: "Leave without saving" }).click();
  await expect(button("Keep the artist's card")).toBeVisible();
  expect(sent).toEqual([]);
  // Saving goes back to the choice, unless something was typed meanwhile.
  await button("Edit FrameTxt's card").click();
  await page.route("**/versions", async (route) => {
    await new Promise((r) => setTimeout(r, 400));
    await route.fulfill({ json: change(await (await route.fetch()).json()) });
  });
  await title.fill("Ebb");
  const stored = page.waitForResponse((r) => r.url().endsWith("/versions"));
  await page.keyboard.press("ControlOrMeta+s");
  await page.waitForRequest((r) => r.url().endsWith("/versions"));
  await page.keyboard.type(" tide");
  await (await stored).finished();
  await expect(save).toBeEnabled();
  await expect(title).toHaveValue("Ebb tide");
  await save.click();
  await expect(button("Keep the artist's card")).toBeVisible();
  expect(sent).toEqual([]);
  // Using FrameTxt's asks first; on a phone the choice is along the bottom.
  await page.setViewportSize({ width: 390, height: 664 });
  await button("Use FrameTxt's card").click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Send FrameTxt's card" }).click();
  await expect.poll(() => sent).toEqual(['pick{"use":"frametxt"}']);
}
