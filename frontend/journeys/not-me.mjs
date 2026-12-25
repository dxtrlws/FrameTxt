import { connect, makeAccount, openPhone, PASSWORD, providerButton, signInWithPassword, signInWithProvider } from "./steps/account.mjs";

/** "Was this you?" answered with No closes the way that browser came in: the password, or the provider. */
export default async function notMe({ page, base, provider, expect }) {
  await makeAccount({ page, base });
  await connect({ page, base, provider, expect });
  const phone = await openPhone(page);

  await phone.goto(base);
  await signInWithPassword(phone);
  await page.reload();
  await expect(page.getByText("Was this you?")).toContainText("with your password");
  await page.getByRole("button", { name: "No: sign it out and change my password" }).click();
  await expect(page.getByText("Safari on iPhone was signed out. Change your password so it can't sign in again.")).toBeVisible();
  await expect(page.getByLabel("Current password")).toBeVisible();

  await signInWithProvider(phone, base);
  await page.reload();
  await expect(page.getByText("Was this you?")).toContainText("with Pocket ID");
  await page.getByRole("button", { name: "No: sign it out and disconnect Pocket ID" }).click();
  await expect(page.getByText("Safari on iPhone was signed out. Disconnect Pocket ID so it can't sign in again.")).toBeVisible();
  await expect(page.getByLabel("Current password")).toHaveCount(0); // a new password wouldn't stop it
  const dialog = page.getByRole("alertdialog", { name: "Disconnect Pocket ID?" });
  await dialog.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByText("Pocket ID was disconnected. Check your account there too: someone else may be using it.")).toBeVisible();

  await phone.goto(base);
  await phone.getByLabel("Username").waitFor();
  await expect(providerButton(phone)).toHaveCount(0);
  await phone.context().close();
}
