import { CLIENT_ID, connect, fillInProvider, makeAccount, PASSWORD, providerButton, signOutButton } from "./steps/account.mjs";

/** The owner renames the provider, sees what changing the client ID would do, and disconnects. */
export default async function disconnectProvider({ page, base, provider, expect }) {
  const setup = `${base}/settings/security/single-sign-on`;
  await makeAccount({ page, base });
  await connect({ page, base, provider, expect });

  const phoneContext = await page.context().browser().newContext({
    userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
  });
  const phone = await phoneContext.newPage();
  await phone.goto(base);
  await providerButton(phone).click();
  await phone.getByRole("link", { name: "Continue as Dexter" }).click();
  await signOutButton(phone).waitFor();

  // Both lists say how each browser got in.
  await page.reload();
  const listed = page.getByText("Safari on iPhone", { exact: true }).locator("../..");
  await expect(listed).toContainText(/Signed in today, .* with Pocket ID · /);
  await expect(page.getByText(/^Signed in today, .* with your password · /)).toBeVisible();
  await expect(page.getByText("Signed in with Pocket ID · Safari on iPhone")).toBeVisible();

  // Changing the name only saves; changing the client ID says what it ends.
  await page.getByRole("button", { name: "Change", exact: true }).first().click(); // the other is Home network's
  const warning = page.getByText("This ends the link with dexter@example.com");
  await expect(page.getByLabel("Client ID")).toHaveValue(CLIENT_ID);
  await page.getByLabel("Client ID").fill("another-app");
  await expect(warning).toBeVisible();
  await expect(page.getByRole("button", { name: "Save and connect" })).toBeVisible();
  await page.getByLabel("Client ID").fill(CLIENT_ID);
  await expect(warning).toHaveCount(0);
  await page.getByLabel("Name on the button").fill("Home ID");
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page).toHaveURL(`${base}/settings/security`);
  await expect(page.getByText("Home ID · connected")).toBeVisible();

  // Disconnect names the phone, wants the password, and only signs the phone out.
  await page.getByRole("button", { name: "Disconnect" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Disconnect Home ID?" });
  await expect(dialog).toContainText("Safari on iPhone signed in with it and will be signed out.");
  await expect(dialog).toContainText("This browser stays signed in");
  await dialog.getByLabel("Your FrameTxt password").fill("not my password");
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(dialog.getByRole("alert")).toContainText("password isn't right");
  await dialog.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Sign in with your own provider")).toBeVisible();
  await expect(page.getByText("Safari on iPhone", { exact: true })).toHaveCount(0); // gone from the signed-in list too
  await expect(page.getByText("Signed in with Pocket ID · Safari on iPhone")).toBeVisible(); // under the name it had then

  await phone.reload();
  await phone.getByLabel("Username").waitFor();
  await expect(phone.getByRole("button", { name: /Sign in with/ })).toHaveCount(0);
  await phoneContext.close();

  await page.goto(setup); // still signed in, and nothing is left of the old details
  await expect(page.getByLabel("FrameTxt's address")).toHaveValue(base);
  await expect(page.getByLabel("Client ID")).toHaveValue("");

  // Details that were saved but never connected can go too, also when it can't be looked up who's signed in.
  await fillInProvider({ page, provider });
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await page.route("**/api/auth/oidc/link", (route) => route.abort());
  await page.getByRole("button", { name: "Save and connect" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.goto(`${base}/settings/security`);
  await page.getByRole("button", { name: "Remove", exact: true }).waitFor();
  await page.route("**/api/auth/account", (route) => route.abort());
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  const remove = page.getByRole("alertdialog", { name: "Remove Pocket ID?" });
  await expect(remove).toContainText("Any other browser that signed in with it will be signed out.");
  await remove.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await remove.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("Sign in with your own provider")).toBeVisible();
}
