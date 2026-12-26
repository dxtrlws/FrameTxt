import { readFile } from "node:fs/promises";
import { makeAccount, PASSWORD } from "./steps/account.mjs";

/** What replaces the whole database, or shows the keys, asks for the password: going back to a backup, Start over and
 *  exporting the settings with keys. A wrong password leaves the window open. */
export default async function backups({ page, base, expect }) {
  await makeAccount({ page, base });
  await page.goto(`${base}/settings/backups`);
  await page.getByRole("button", { name: "Back up now" }).click();
  await expect(page.getByText(/^Backed up/)).toBeVisible();

  /** Tries a wrong password in the open window, then types the right one (without pressing the button). */
  const tryPasswords = async (dialog, action) => {
    const password = dialog.getByLabel("Your FrameTxt password");
    const button = dialog.getByRole("button", { name: action, exact: true });
    await expect(button).toBeDisabled();
    await password.fill("not my password");
    await password.press("Enter");
    await expect(dialog.getByRole("alert")).toHaveText("Your current password isn't right.");
    await expect(password).toHaveAttribute("aria-invalid", "true");
    await password.fill(PASSWORD);
    await expect(button).toBeEnabled();
    return button;
  };

  // The settings file: without keys straight away, with them after the password.
  const contents = async (download) => JSON.parse(await readFile(await (await download).path(), "utf8"));
  let download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Export", exact: true }).click();
  expect((await contents(download)).with_keys).toBe(false);

  await page.getByLabel("Include keys and tokens").check();
  await page.getByRole("button", { name: "Export", exact: true }).click();
  const exporting = page.getByRole("alertdialog", { name: "Export with keys and tokens?" });
  const exportButton = await tryPasswords(exporting, "Export");
  download = page.waitForEvent("download");
  await exportButton.click();
  expect((await download).suggestedFilename()).toMatch(/^frametxt-settings-\d{8}\.json$/);
  expect((await contents(download)).with_keys).toBe(true);
  await expect(exporting).toHaveCount(0);

  // Going back to the backup. Closing the window forgets what was typed.
  const restore = page.getByRole("button", { name: "Restore", exact: true });
  const goingBack = page.getByRole("alertdialog", { name: /^Go back to / });
  await restore.click();
  await expect(goingBack).toContainText("Since then"); // it can't go back before it has read the backup
  await expect(goingBack).toContainText("Your password, signed-in browsers and single sign-on setup go back to what they were in this backup too.");
  await tryPasswords(goingBack, "Restore and restart");
  await goingBack.getByRole("button", { name: "Cancel" }).click();
  await restore.click();
  await expect(goingBack).toContainText("Since then");
  await expect(goingBack.getByLabel("Your FrameTxt password")).toHaveValue("");
  await (await tryPasswords(goingBack, "Restore and restart")).click();
  await expect(page.getByText(/^Going back to /)).toBeVisible();
  await expect(restore).toBeVisible(); // the page loads again (nothing restarts in these tests)
  await expect(page.getByText(/^Going back to /)).toHaveCount(0);

  // Starting over needs the words as well.
  await page.getByRole("button", { name: "Start over", exact: true }).click();
  const startingOver = page.getByRole("alertdialog", { name: "Delete everything?" });
  await startingOver.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await expect(startingOver.getByRole("button", { name: "Delete and start over" })).toBeDisabled();
  await startingOver.getByLabel("Your FrameTxt password").fill("");
  await startingOver.getByLabel("Type start over to confirm").fill("start over");
  await (await tryPasswords(startingOver, "Delete and start over")).click();
  await expect(page.getByText("Starting over…")).toBeVisible();
}
