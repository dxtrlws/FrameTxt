import { makeAccount } from "./steps/account.mjs";
import { choose } from "./steps/select.mjs";

/** Saving the default title style asks first when cards already made follow it, and says what goes out without review. */
export default async function defaultStyle({ page, base, expect }) {
  await makeAccount({ page, base });
  // The test library has no cards, so the count is made up. Saving is real.
  let count = { cards: 34, waiting: 3, send: 30, ai_requests: 34, model: "llava" };
  await page.route("**/api/settings/title-style/cards", (route) => route.fulfill({ json: count }));
  await page.goto(`${base}/settings/title-style`);
  const bold = page.getByRole("combobox", { name: "Bold" });
  const save = page.getByRole("button", { name: "Save defaults" });
  const asking = page.getByRole("alertdialog", { name: "Redo 34 cards too?" });
  const press = (name) => asking.getByRole("button", { name, exact: true }).click();
  const saving = (method) => page.waitForRequest((r) => r.url().includes("/api/settings/title-style") && r.method() === method);

  await choose(bold, "The season number");
  await save.click();
  await expect(asking).toContainText("30 cards already sent");
  await expect(asking).toContainText("The other 4 will wait in Review.");
  await expect(asking).toContainText("34 requests to your AI model (llava)");
  await expect(asking).toContainText("3 cards already in the queue");
  await press("Cancel");
  await expect(save).toBeEnabled(); // nothing saved yet

  await save.click();
  let request = saving("PUT");
  await press("Only save");
  expect((await request).postDataJSON()).toMatchObject({ redo: false, defaults: { label_bold: "season" } });
  await expect(page.getByText("✓ Saved")).toBeVisible();

  await choose(bold, "The episode number");
  await save.click();
  request = saving("PUT");
  await press("Save and redo");
  expect((await request).postDataJSON()).toMatchObject({ redo: true });
  await expect(asking).toHaveCount(0);

  request = saving("DELETE");
  await page.getByRole("button", { name: "Back to built-in" }).click();
  await press("Save and redo");
  expect((await request).url()).toContain("redo=true");
  await expect(bold).toHaveText("Nothing");

  // No cards follow it: saved without asking.
  count = { cards: 0, waiting: 0, send: 0, ai_requests: 0, model: null };
  await choose(bold, "The season number");
  await save.click();
  await expect(page.getByText("✓ Saved")).toBeVisible();
  await page.reload();
  await expect(bold).toHaveText("The season number");
}
