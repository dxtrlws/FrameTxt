import { connect, makeAccount, PASSWORD, providerButton, signInButton, signInWithPassword, signOutButton } from "./steps/account.mjs";

/** Cancelling, somebody else's account, and a provider that's down: each says so, and the password still works. */
export default async function singleSignOnProblems({ page, base, provider, expect }) {
  const says = (text) => expect(page.getByRole("alert")).toHaveText(text);
  const look = async (button) => button.evaluate((b) => getComputedStyle(b).backgroundColor);

  await makeAccount({ page, base });
  await connect({ page, base, provider, expect });
  await page.goto(base);
  await signOutButton(page).click();
  await providerButton(page).waitFor();
  const main = await look(providerButton(page));

  await providerButton(page).click();
  await page.getByRole("link", { name: "Cancel" }).click();
  await says("You didn't finish signing in at Pocket ID.");
  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await expect(signInButton(page)).toHaveCSS("background-color", main); // the password is the main way in now
  await expect(providerButton(page)).not.toHaveCSS("background-color", main);
  await page.reload();
  await providerButton(page).waitFor();
  await expect(page.getByRole("alert")).toHaveCount(0); // said once

  await providerButton(page).click();
  await page.getByRole("link", { name: "Continue as Sam" }).click();
  await says("That Pocket ID account can't open FrameTxt.");
  expect((await page.request.get(`${base}/api/status`)).status()).toBe(401);

  await page.request.get(`${provider}/stop`);
  await providerButton(page).click();
  await says("Couldn't reach Pocket ID. Use your password instead.");
  await signInWithPassword(page);

  await page.goto(`${base}/settings/security`);
  await expect(page.getByText("including wrong passwords and accounts that were refused")).toBeVisible();
  await expect(page.getByText("Refused sam@example.com · through Pocket ID")).toBeVisible();
  await expect(page.getByText(/^Signed in with your password · /)).toHaveCount(1);
}
