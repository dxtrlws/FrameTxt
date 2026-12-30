import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";

/** The card editor: everything in one window, the text typed onto the card, the deeper settings, and the phone's panel. */
export default async function cardEditor(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  const { seasons } = await send(t, "GET", `/api/shows/${id}`);
  const cards = seasons.flatMap((s) => s.episodes).filter((e) => e.card_id);
  const card = cards[0].card_id;
  const detail = (which = card) => send(t, "GET", `/api/cards/${which}`);
  const titleOn = (d) => d.version.layers.layers.find((l) => l.id === "title").text;

  const button = (name) => page.getByRole("button", { name, exact: true });
  const save = button("Save");
  const title = page.getByRole("textbox", { name: "Title" });
  // What was typed or picked is on the card.
  const onCard = async () => {
    const spots = page.getByRole("group", { name: "Where the text goes" });
    await expect(spots).toHaveAttribute("aria-busy", "true", { timeout: 1000 }).catch(() => undefined); // may be done already
    await expect(spots).toHaveAttribute("aria-busy", "false");
  };
  const canvas = page.locator("main canvas").first();
  const pageScrolls = () => page.evaluate(() => document.documentElement.scrollHeight > window.innerHeight + 1);
  const inWindow = async (what) => {
    await expect(what).toBeVisible();
    const { width, height } = page.viewportSize();
    // Once it has stopped sliding in.
    await expect.poll(async () => {
      const b = await what.boundingBox();
      return b.x >= -1 && b.y >= -1 && b.x + b.width <= width + 1 && b.y + b.height <= height + 1 ? "inside" : JSON.stringify(b);
    }).toBe("inside");
  };

  // Everything fits the window, at the default and the largest text size, with no sidebar.
  await page.setViewportSize({ width: 1440, height: 800 });
  await page.goto(`${base}/cards/${card}`);
  await expect(canvas).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  for (const what of [canvas, page.getByRole("region", { name: "Stills" }), title, button("Approve and next"), page.getByRole("button", { name: /^Export/ })]) await inWindow(what);
  expect(await pageScrolls()).toBe(false);
  for (const [size, height] of [["largest", 800], ["default", 560]]) {
    await page.setViewportSize({ width: 1440, height });
    await page.evaluate((s) => localStorage.setItem("frametxt.textsize", s), size);
    await page.reload();
    await inWindow(canvas);
    expect(await pageScrolls()).toBe(false);
    const panel = await page.getByRole("complementary", { name: "Settings for this card" }).boundingBox();
    expect(Math.abs(panel.y + panel.height - height)).toBeLessThan(2); // down to the bottom, no shorter
    const b = await canvas.boundingBox();
    expect(Math.abs(b.width / b.height - 16 / 9)).toBeLessThan(0.02);
  }
  await page.setViewportSize({ width: 1440, height: 800 });
  await page.reload();

  // In a tall window nothing is pushed to the bottom: the rows follow the settings, and the stills get bigger.
  const oneStill = page.getByRole("region", { name: "Stills" }).locator("img").first();
  const small = (await oneStill.boundingBox()).width;
  await page.setViewportSize({ width: 1500, height: 1435 });
  await expect.poll(async () => (await oneStill.boundingBox()).width).toBeGreaterThan(small + 60);
  const lastSwitch = await page.getByRole("switch", { name: /^Show (Plex now|the original)$/ }).boundingBox();
  const styleRow = await page.getByRole("button", { name: /^This episode's style/ }).boundingBox();
  expect(styleRow.y - lastSwitch.y - lastSwitch.height).toBeLessThan(40);
  await page.setViewportSize({ width: 1440, height: 800 });

  // Saving by key says so, also when there was nothing to save.
  await page.keyboard.press("ControlOrMeta+s");
  await expect(page.getByRole("status").filter({ hasText: "Nothing to save" })).toBeVisible();

  // Best spot has FrameTxt pick it.
  const picked = page.waitForRequest((r) => r.url().endsWith("/draft"));
  await button("Best spot").click();
  expect((await picked).postDataJSON().zone).toBe("auto");
  await onCard();
  await button("Undo").click();
  await expect(save).toBeDisabled();

  // Typing puts the title on the card, and approving straight after keeps it.
  await expect(save).toBeDisabled();
  await title.fill("Fog on the pier");
  await expect(save).toBeEnabled();
  await page.keyboard.press("ControlOrMeta+s");
  await expect(page.getByRole("status").filter({ hasText: /^Saved$/ })).toBeVisible();
  expect(titleOn(await detail())).toBe("Fog on the pier");
  await expect(button("Undo")).toBeDisabled(); // the page has it too

  // A saved title stays when something else changes.
  const spot = (name) => page.getByRole("group", { name: "Where the text goes" }).getByRole("button", { name });
  await spot("Bottom right").click();
  await expect(spot("Bottom right")).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("ControlOrMeta+s");
  await expect.poll(async () => (await detail()).version.layers.zone).toBe("bottom_right");
  await expect(button("Undo")).toBeDisabled(); // it's saved
  await expect(save).toBeDisabled();
  let now = await detail();
  expect(titleOn(now)).toBe("Fog on the pier");
  expect(now.version.layers.zone).toBe("bottom_right");

  // Undo takes the field along.
  await title.fill("Something else");
  await button("Undo").click(); // before it's on the card
  await expect(title).toHaveValue("Fog on the pier");
  await expect(save).toBeDisabled();
  await title.fill("Something else");
  await title.press("Enter");
  await onCard();
  await button("Undo").click();
  await expect(title).toHaveValue("Fog on the pier");
  await expect(save).toBeDisabled();
  await button("Redo").click();
  await expect(title).toHaveValue("Something else");
  await button("Undo").click();

  // The strength is one step to undo, however far it slid.
  const strength = page.getByRole("slider", { name: "Shadow strength" });
  await page.getByRole("combobox", { name: "Shadow" }).click();
  await page.getByRole("option", { name: "Soft oval" }).click();
  await expect(page.getByRole("combobox", { name: "Shadow" })).toContainText("Soft oval"); // it's on the card
  const was = await strength.inputValue();
  const knob = await strength.locator("xpath=..").boundingBox();
  await page.mouse.move(knob.x + knob.width / 2, knob.y + knob.height / 2);
  await page.mouse.down();
  await page.mouse.move(knob.x - 10, knob.y + knob.height / 2, { steps: 4 });
  await page.mouse.move(knob.x - 25, knob.y + knob.height / 2, { steps: 4 });
  await page.mouse.up();
  await expect(strength).not.toHaveValue(was);
  await button("Undo").click();
  await expect(strength).toHaveValue(was);
  await button("Undo").click();
  await expect(save).toBeDisabled();
  await expect(page.getByRole("combobox", { name: "Shadow" })).toContainText("Soft side");

  // E opens this episode's style, Escape goes back; a change there is said, and can go back to the show's.
  await page.getByRole("heading", { level: 1 }).click();
  await page.keyboard.press("e");
  await page.getByRole("slider", { name: "Title size" }).focus();
  await page.keyboard.press("End");
  await expect(page.getByText("Only this episode")).toBeVisible();
  await button("Back from This episode's style").click();
  await expect(page.getByRole("button", { name: /^This episode's style/ })).toContainText("1 changed");
  await page.keyboard.press("e");
  await button("Title size: back to the show's style").click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: /^This episode's style/ })).toContainText("Show's style");
  await expect(page.getByRole("combobox", { name: "Shadow" })).toContainText("Soft side"); // not the one undone
  await page.getByRole("button", { name: /^Export/ }).click();
  await expect(page.getByRole("link", { name: "ZIP of layers" })).toHaveAttribute("href", `/api/cards/${card}/export.zip`);
  await button("Back from Export").click();

  // Real size and faces by key, the original over the corner, and what each key does.
  await expect(title).toBeEnabled();
  await page.getByRole("heading", { level: 1 }).click();
  await page.keyboard.press("r");
  await expect(page.getByText("Phone list")).toBeVisible();
  await page.keyboard.press("r");
  await page.keyboard.press("f");
  await expect(page.getByRole("switch", { name: "Show faces" })).toBeChecked();
  await page.getByRole("switch", { name: /^Show (Plex now|the original)$/ }).click();
  await expect(page.getByText(/^(Plex now|the original)$/)).toBeVisible();
  await button("More").click();
  await page.getByRole("menuitem", { name: "Keyboard shortcuts" }).click();
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
  const at = page.url();
  await page.keyboard.press("ArrowRight"); // for the window, not the page behind it
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(page.url()).toBe(at);

  // Versions: an older one can be used again.
  await page.getByRole("button", { name: /^Versions/ }).click();
  await button("Use version 1").click();
  await page.getByRole("alertdialog", { name: "Leave without saving?" }).getByRole("button", { name: "Leave without saving" }).click();
  await expect(button("Use version 2")).toBeVisible();
  await expect.poll(async () => titleOn(await detail())).not.toBe("Fog on the pier");

  await expect(button("Undo")).toBeDisabled();
  await expect(button("Redo")).toBeDisabled();

  // Back puts the keyboard on the row it came from, at once: any later and it's taken from what was pressed next.
  const focused = await button("Back from Versions").evaluate((back) => {
    back.click();
    return document.activeElement?.getAttribute("data-row");
  });
  expect(focused).toBe("versions");
  await page.getByRole("button", { name: /^Export/ }).press("Enter");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: /^Export/ })).toBeFocused();

  // Text dragged by hand stays there while the title changes, and so do the shadow's strength and the letters' shadow.
  const block = async () => (await send(t, "POST", `/api/cards/${card}/check`, { doc: (await detail()).version.layers })).block;
  const drawing = canvas.locator("xpath=ancestor::div[contains(@class,'konvajs-content')]");
  await spot("Bottom left").click();
  await expect(spot("Bottom left")).toHaveAttribute("aria-pressed", "true");
  await save.click();
  await expect(button("Undo")).toBeDisabled();
  await expect(save).toBeDisabled();
  await expect.poll(async () => (await detail()).version.layers.zone).toBe("bottom_left");
  const from = await block();
  const frame = await drawing.boundingBox();
  const grab = { x: frame.x + (from.x + from.w / 2) * frame.width, y: frame.y + (from.y + from.h / 2) * frame.height };
  await page.mouse.move(grab.x, grab.y);
  await page.mouse.down();
  await page.mouse.move(grab.x + 60, grab.y - 40, { steps: 5 });
  await page.mouse.up();
  const letters = page.getByRole("switch", { name: "Letter shadow" });
  const had = await letters.isChecked();
  await letters.click();
  await strength.focus();
  await page.keyboard.press("End");
  await title.fill("Tides");
  await save.click();
  await expect.poll(async () => titleOn(await detail())).toBe("Tides");
  const to = await block();
  expect(Math.abs(to.x - from.x - 60 / frame.width)).toBeLessThan(0.01);
  expect(Math.abs(to.y + to.h - (from.y + from.h) + 40 / frame.height)).toBeLessThan(0.02);
  await expect(strength).toHaveValue("0.9");
  expect(await letters.isChecked()).toBe(!had);
  // One that wasn't dragged isn't moved by changing it, and changing it back.
  const still = await block();
  await title.fill("Tides again");
  await save.click();
  await expect.poll(async () => titleOn(await detail())).toBe("Tides again");
  expect(Math.abs((await block()).x - still.x)).toBeLessThan(0.005);

  // A longer title moves up to fit, and a shorter one is back where it was put.
  const placed = await block();
  await title.fill("Tides again and again and again until the harbour is quiet");
  await onCard();
  await title.fill("Tides again");
  await onCard();
  const already = (await detail()).versions.length;
  await save.click();
  await expect.poll(async () => (await detail()).versions.length).toBe(already + 1);
  expect(Math.abs((await block()).y - placed.y)).toBeLessThan(0.005);

  // The shadow changed while a new spot is being drawn is on the card too, and the style going back takes its size along.
  await page.route("**/draft", async (route) => {
    await new Promise((r) => setTimeout(r, 700));
    await route.continue();
  });
  const letterShadow = await letters.isChecked();
  await spot("Middle left").click();
  await letters.click();
  await title.fill("Tides once more"); // starts it over
  await onCard();
  await expect(spot("Middle left")).toHaveAttribute("aria-pressed", "true");
  expect(await letters.isChecked()).toBe(!letterShadow);
  await page.getByRole("button", { name: /^This episode's style/ }).click();
  await page.getByRole("slider", { name: "Title size" }).focus();
  await page.keyboard.press("End");
  await page.keyboard.press("Escape"); // from the slider
  await letters.click(); // before the size is on the card
  await onCard();
  await button("Undo").click();
  await button("Undo").click();
  await expect(page.getByRole("button", { name: /^This episode's style/ })).toContainText("Show's style");
  await page.unroute("**/draft");
  await save.click();
  await expect(save).toBeDisabled();
  await expect.poll(async () => (await detail()).version.layers.zone).toBe("middle_left");

  await expect(button("Undo")).toBeDisabled();

  // Saving from the keyboard leaves the cursor in the title: what's typed next isn't a shortcut.
  await page.route("**/versions", async (route) => {
    await new Promise((r) => setTimeout(r, 400));
    await route.continue();
  });
  await title.fill("Neap");
  const savedOnce = page.waitForResponse((r) => r.url().endsWith("/versions"));
  await page.keyboard.press("ControlOrMeta+s");
  await savedOnce;
  await page.keyboard.type(" tides at last");
  await expect(title).toBeFocused();
  await expect(title).toHaveValue("Neap tides at last");
  await expect(page).toHaveURL(`${base}/cards/${card}`);
  await page.unroute("**/versions");
  await save.click();
  await expect.poll(async () => titleOn(await detail())).toBe("Neap tides at last");

  // The kind of shadow that was picked is kept after coming back to the card.
  await page.getByRole("combobox", { name: "Shadow" }).click();
  await page.getByRole("option", { name: "Corner gradient" }).click();
  await expect(page.getByRole("combobox", { name: "Shadow" })).toContainText("Corner gradient");
  await save.click();
  await expect.poll(async () => (await detail()).version.layers.layers.find((l) => l.type === "scrim").style).toBe("gradient");
  await page.reload();
  await title.fill("Tides again");
  await onCard();
  await expect(page.getByRole("combobox", { name: "Shadow" })).toContainText("Corner gradient");
  await save.click();
  await expect.poll(async () => titleOn(await detail())).toBe("Tides again");

  // When a redraw fails, the title isn't lost: it isn't approved without it, and Save tries again.
  await page.route("**/draft", (route) => route.abort());
  await title.fill("Slack water");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(save).toBeEnabled();
  await button("Approve and next").click();
  await expect(save).toBeEnabled();
  now = await detail();
  expect(now.card.status).toBe("needs_review");
  await page.unroute("**/draft");
  await save.click();
  await expect.poll(async () => titleOn(await detail())).toBe("Slack water");
  // A slow one: two clicks on Save make one version, and what's typed meanwhile is kept.
  await page.route("**/draft", async (route) => {
    await new Promise((r) => setTimeout(r, 600));
    await route.continue();
  });
  const count = (await detail()).versions.length;
  await title.fill("Spring");
  await title.press("ControlOrMeta+s");
  await title.press("ControlOrMeta+s");
  await title.fill("Spring tide");
  await expect.poll(async () => titleOn(await detail()), { timeout: 10_000 }).toBe("Spring tide");
  expect((await detail()).versions.length).toBe(count + 1);
  await page.unroute("**/draft");

  // A card that isn't there has a way back.
  await page.goto(`${base}/cards/99999`);
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByRole("link", { name: "Back to Library" }).click();
  await expect(page).toHaveURL(`${base}/`);
  await page.goto(`${base}/cards/${card}`);

  // The strip and the arrow keys go to the other card, and typing never lands on it.
  const strip = page.getByRole("complementary", { name: "Episodes" });
  await expect(strip.locator("[aria-current]")).toHaveCount(1);
  await strip.locator("[data-card]").nth(1).click();
  await expect(page).toHaveURL(`${base}/cards/${cards[1].card_id}`);
  await page.keyboard.press("ArrowLeft");
  await expect(page).toHaveURL(`${base}/cards/${card}`);

  // A card that couldn't be loaded says so, and going back in the browser opens the one before it.
  const other = `**/api/cards/${cards[1].card_id}`;
  await page.route(other, (route) => route.fulfill({ status: 503, json: { detail: "Made up" } }));
  await strip.locator("[data-card]").nth(1).click();
  await expect(page.getByRole("link", { name: "Back to Library" })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(`${base}/cards/${card}`);
  await expect(title).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.unroute(other);

  // Another season is in the list above the strip, and opens at its first card.
  const two = async (route) => {
    const json = await (await route.fetch()).json();
    const [one] = json.seasons;
    const later = { ...one, season: 2, episodes: one.episodes.filter((e) => e.card_id === cards[1].card_id) };
    await route.fulfill({ json: { ...json, seasons: [one, later] } });
  };
  await page.route(`**/api/shows/${id}`, two);
  await page.reload();
  await page.getByRole("combobox", { name: "Season" }).click();
  await page.getByRole("option", { name: "Season 2" }).click();
  await expect(page).toHaveURL(`${base}/cards/${cards[1].card_id}`);
  await page.unroute(`**/api/shows/${id}`, two);

  // A late answer about the card before doesn't bring its season back.
  const split = async (route) => {
    const json = await (await route.fetch()).json();
    const [one] = json.seasons;
    const only = (season, which) => ({ ...one, season, episodes: one.episodes.filter((e) => e.card_id === which.card_id).map((e) => ({ ...e, season })) });
    await route.fulfill({ json: { ...json, seasons: [only(1, cards[0]), only(2, cards[1])] } });
  };
  await page.route(`**/api/shows/${id}`, split);
  const inTwo = async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, episode: { ...json.episode, season: 2 } } });
  };
  await page.route(other, inTwo);
  await page.reload();
  const seasonNow = page.getByRole("combobox", { name: "Season" });
  await expect(seasonNow).toContainText("Season 2");
  let answer;
  const held = new Promise((r) => (answer = r));
  let late = 0;
  await page.route(`**/api/cards/${card}`, async (route) => {
    late++;
    await held;
    await route.continue();
  });
  await seasonNow.click();
  await page.getByRole("option", { name: "Season 1" }).click();
  await expect(page).toHaveURL(`${base}/cards/${card}`);
  await expect.poll(() => late).toBe(2); // the page and the strip
  await page.goBack();
  await expect(page).toHaveURL(`${base}/cards/${cards[1].card_id}`);
  await expect(title).toHaveValue(cards[1].title);
  const came = page.waitForResponse((r) => r.url().endsWith(`/api/cards/${card}`));
  answer();
  await (await came).finished();
  await page.waitForTimeout(300); // for the page to use it
  await expect(seasonNow).toContainText("Season 2");
  await page.unroute(`**/api/cards/${card}`);
  await page.unroute(other);
  await page.unroute(`**/api/shows/${id}`, split);

  // Approving with the title still being typed keeps it, and goes on to the next card.
  await page.goto(`${base}/cards/${card}`);
  await title.fill("The last ferry");
  await button("Approve and next").click();
  await expect(page).toHaveURL(`${base}/cards/${cards[1].card_id}`);
  now = await detail();
  expect(titleOn(now)).toBe("The last ferry");
  expect(now.card.status).toBe("approved");
  await expect(title).toHaveValue(cards[1].title);

  // Phone: the card, the episodes and a panel with tabs, in one window; Approve stays in reach on every tab.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base}/cards/${cards[1].card_id}`);
  const approve = button("Approve and next");
  await expect(canvas).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  const tab = (name) => page.getByRole("group", { name: "Settings", exact: true }).getByRole("button", { name: new RegExp(`^${name}\\b`) });
  for (const [name, has] of [["Text", spot("Bottom left")], ["Still", button("Fresh TMDB still")], ["Versions", page.getByText(/^Version 1/)]]) {
    await tab(name).click();
    await inWindow(has);
    await inWindow(approve);
    await inWindow(canvas);
    expect(await pageScrolls()).toBe(false);
  }
  await tab("Text").click();
  await expect(tab("Text")).toHaveAccessibleName(/worth a look/); // the other tabs don't show the warning
  const room = async () => (await page.getByRole("region", { name: "Settings for this card" }).boundingBox()).height;
  const before = await room();
  await button("More room for the settings").click();
  await expect.poll(room).toBeGreaterThan(before + 50);
  await button("More room for the settings").click();
  await expect.poll(room).toBe(before);
  await spot("Middle right").click();
  await expect(spot("Middle right")).toHaveAttribute("aria-pressed", "true");
  await save.click();
  await expect(save).toHaveCount(0);
  await approve.click();
  await expect(page).toHaveURL(`${base}/review`);
  expect((await detail(cards[1].card_id)).version.layers.zone).toBe("middle_right");

  // On a small phone with the largest text too, also with a change to save and in Real size.
  await page.setViewportSize({ width: 375, height: 844 });
  await page.evaluate(() => localStorage.setItem("frametxt.textsize", "largest"));
  await page.goto(`${base}/cards/${card}`);
  await title.fill("Low water");
  await inWindow(save);
  await inWindow(approve);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)).toBe(true);
  await button("More").click();
  await page.getByRole("menuitem", { name: "Real size" }).click();
  await expect(page.getByText("Phone list")).toBeVisible();
  await inWindow(approve);
  expect(await pageScrolls()).toBe(false);
  await onCard();
  await save.click();
  await expect(save).toHaveCount(0);
  await page.evaluate(() => localStorage.setItem("frametxt.textsize", "default"));

  // On its side, the phone scrolls to it all.
  await page.setViewportSize({ width: 740, height: 360 });
  await page.goto(`${base}/cards/${card}`);
  await spot("Bottom left").scrollIntoViewIfNeeded();
  await inWindow(spot("Bottom left"));
  await inWindow(approve);
}
