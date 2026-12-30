import { makeAccount, PASSWORD, tryPasswords } from "./steps/account.mjs";

/** Every change to Skip sign-in at home, or to what counts as home, asks for the password. */
export default async function skipAtHome({ page, base, expect }) {
  await makeAccount({ page, base });
  await page.goto(`${base}/settings/security`);
  const toggle = page.getByRole("switch", { name: "Skip sign-in at home" });
  const dialog = (name) => page.getByRole("alertdialog", { name });

  // Closing the window changes nothing.
  await toggle.click();
  await dialog("Skip sign-in at home?").getByRole("button", { name: "Cancel" }).click();
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await (await tryPasswords(expect, dialog("Skip sign-in at home?"), "Turn on")).click();
  await expect(toggle).toBeChecked();

  // A network that isn't one says so in the window, and what was typed is still there after closing it.
  const networks = page.getByLabel("Counts as home");
  const home = dialog("Change what counts as home?");
  await page.getByRole("button", { name: "Change", exact: true }).click();
  await networks.fill("nonsense");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await home.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await home.getByRole("button", { name: "Save", exact: true }).click();
  await expect(home.getByRole("alert")).toContainText("“nonsense” isn't an address or network");
  await home.getByRole("button", { name: "Cancel" }).click();
  await expect(networks).toHaveValue("nonsense");
  await networks.fill("192.168.7.0/24");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await (await tryPasswords(expect, home, "Save")).click();
  await expect(home).toHaveCount(0);
  await expect(page.getByText("192.168.7.0/24")).toBeVisible();

  await toggle.click();
  await (await tryPasswords(expect, dialog("Stop skipping sign-in?"), "Turn off")).click();
  await expect(toggle).not.toBeChecked();
  await page.reload();
  await expect(page.getByText("192.168.7.0/24")).toBeVisible();
  await expect(toggle).not.toBeChecked();
}
