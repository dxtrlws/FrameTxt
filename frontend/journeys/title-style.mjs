import { makeAccount } from "./steps/account.mjs";
import { choose } from "./steps/select.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";

/** A show's Title style: previews follow what's changed, nothing is saved until it's used, and AI requests are said first. The AI model is made up. */
export default async function titleStyle(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  const saved = async () => (await send(t, "GET", `/api/shows/${id}/style`)).style;
  const preview = () => page.waitForRequest((r) => r.url().endsWith(`/api/shows/${id}/style/preview`));

  const opener = page.getByRole("button", { name: "Title style" });
  const box = page.getByRole("dialog", { name: /^Title style/ });
  const part = (name) => box.locator("summary", { hasText: name });
  const drawn = async () => {
    await expect(box.locator("figure").first()).toBeVisible();
    await expect(box.getByRole("status").filter({ hasText: /./ })).toHaveCount(0);
  };

  // Without an AI model there's a way to add one. The previews come by themselves.
  await page.goto(`${base}/shows/${id}`);
  await opener.click();
  await drawn();
  await expect(box.getByRole("link", { name: "Add an AI model" })).toHaveAttribute("href", "/settings/ai");
  await expect(box.getByRole("button", { name: "Reset to automatic" })).toBeDisabled();

  // A change is tried on the previews only.
  await part(/^Season and episode line/).click();
  let asked = preview();
  await choose(box.getByRole("combobox", { name: "Bold" }), "The episode number");
  expect((await asked).postDataJSON().style).toMatchObject({ label_bold: "episode", source: "user" });
  await expect(box.getByText(/adjusted this style by hand/)).toBeVisible();
  await drawn();
  expect((await saved()).label_bold).toBe("none");

  // Fonts: everything when it opens, less as you type, and any other name can be typed.
  await part(/^Title/).click();
  const font = box.getByRole("combobox", { name: "Title font" });
  await font.click();
  await expect(page.getByRole("option").nth(1)).toBeVisible();
  const all = await page.getByRole("option").allInnerTexts();
  const other = all.at(-1);
  await font.fill(other.toLowerCase());
  await expect(page.getByRole("option")).toHaveCount(all.filter((f) => f.toLowerCase().includes(other.toLowerCase())).length);
  await page.keyboard.press("Enter");
  await expect(font).toHaveValue(other);
  await expect(page.getByRole("option")).toHaveCount(0);
  await font.fill("No Such Font");
  await expect(page.getByText(/^Not one of yours/)).toBeVisible();
  await page.keyboard.press("Escape"); // closes the list, not the window, and keeps what was typed
  await expect(page.getByText(/^Not one of yours/)).toHaveCount(0);
  await expect(font).toHaveValue("No Such Font");
  await expect(box).toBeVisible();
  await font.fill(other);
  await page.keyboard.press("Escape");
  await drawn();

  // Closed without using it: nothing is saved, and the keyboard is back where it was.
  await page.keyboard.press("Escape");
  await expect(box).toHaveCount(0);
  await expect(opener).toBeFocused();
  expect((await saved()).label_bold).toBe("none");

  // With an AI model: reading the poster says how many requests it takes, and what it answers isn't lost to an edit made just before.
  await page.route("**/api/status", async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, capabilities: { ...json.capabilities, ai_model: "llava" } } });
  });
  await page.route("**/api/settings/placement", async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, mode: "ai", model: "llava" } });
  });
  await page.route(`**/api/shows/${id}/style/preview`, async (route) => {
    if (!route.request().postDataJSON().design) return route.continue();
    const json = await (await route.fetch({ postData: "{}" })).json();
    await new Promise((r) => setTimeout(r, 1000));
    await route.fulfill({ json: { ...json, style: { ...json.style, source: "ai", model: "llava", reason: "Tall, narrow capitals" } } });
  });
  await page.reload();
  await opener.click();
  await drawn();
  await expect(box.getByText("1 or 2 AI requests", { exact: true })).toBeVisible();
  await part(/^Season and episode line/).click();
  await choose(box.getByRole("combobox", { name: "Position" }), "Below the title");
  await box.getByRole("button", { name: "Read the poster" }).click();
  await expect(box.getByText("llava copied the lettering: “Tall, narrow capitals”")).toBeVisible();
  await expect(box.getByRole("button", { name: "Read it again" })).toBeEnabled();

  // Using it with AI placement on says how many requests that is. Escape there only closes the question.
  await page.route(`**/api/shows/${id}/layout/count?force=true`, (route) => route.fulfill({ json: { episodes: 2, ai_requests: 2, model: "llava", skipped: 0, by_hand: 0 } }));
  asked = preview();
  await choose(box.getByRole("combobox", { name: "Bold" }), "The season number");
  await asked;
  await drawn();
  const question = page.getByRole("alertdialog", { name: "Use for all episodes?" });
  await box.getByRole("button", { name: "Use for all episodes" }).click();
  await expect(question).toContainText("2 requests to your AI model (llava)");
  await expect(question.getByRole("button", { name: "Lay out 2 again" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(question).toHaveCount(0);
  await expect(box).toBeVisible();
  expect((await saved()).label_bold).toBe("none");

  // A spot of its own needs no AI: used straight away.
  await part(/^Where the text goes/).click();
  asked = preview();
  await box.getByRole("radio", { name: "Bottom left" }).click();
  await asked;
  await drawn();
  await box.getByRole("button", { name: "Use for all episodes" }).click();
  await expect(box).toHaveCount(0);
  await expect(page.getByText(/^Title style saved\./)).toBeVisible();
  expect(await saved()).toMatchObject({ label_bold: "season", text_position: "bottom_left", source: "user" });

  // Back to automatic, with the previews drawn again.
  await opener.click();
  await drawn();
  asked = preview();
  await box.getByRole("button", { name: "Reset to automatic" }).click();
  await asked;
  await drawn();
  expect(await saved()).toMatchObject({ label_bold: "none", source: "auto" });

  // On a phone it fills the screen, the previews stay while the settings scroll, and nothing goes off the side.
  await page.setViewportSize({ width: 390, height: 844 });
  for (const name of [/^Where the text goes/, /^Title/, /^Shadow/]) await part(name).click();
  await part(/^Picture between/).scrollIntoViewIfNeeded();
  await expect(box.locator("figure").first()).toBeInViewport({ ratio: 0.95 });
  await expect(box.getByRole("button", { name: "Use for all episodes" })).toBeInViewport({ ratio: 1 });
  const at = await box.boundingBox();
  expect([at.x, at.y, at.width, at.height]).toEqual([0, 0, 390, 844]);
  const cutOff = () => page.evaluate(() => [...document.querySelectorAll("[role=dialog] details, [role=dialog] details *")].filter((e) => e.checkVisibility() && e.getBoundingClientRect().right > window.innerWidth).length);
  expect(await cutOff()).toBe(0);
  // On its side there's too little height for that: everything scrolls.
  await page.setViewportSize({ width: 844, height: 390 });
  await part(/^Picture between/).click();
  await box.getByRole("button", { name: "Add a picture" }).scrollIntoViewIfNeeded();
  await expect(box.getByRole("button", { name: "Add a picture" })).toBeInViewport({ ratio: 1 });
}
