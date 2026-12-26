// Steps that journeys share: the owner's account and the sign-in provider.

export const PASSWORD = "harbour-lights-42";
export const CLIENT_ID = "k3Jx9vQ2";

export const signInButton = (page) => page.getByRole("button", { name: "Sign in", exact: true });
export const signOutButton = (page) => page.getByRole("button", { name: "Sign out" }).last();
export const providerButton = (page) => page.getByRole("button", { name: "Sign in with Pocket ID" });

export async function makeAccount({ page, base }) {
  await page.goto(base);
  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Password again").fill(PASSWORD);
  await page.getByRole("button", { name: "Make account" }).click();
  await signOutButton(page).waitFor();
}

/** Sets the provider up in Settings and links Dexter's account there. */
export async function connect({ page, base, provider, expect }) {
  await page.goto(`${base}/settings/security`);
  await page.getByRole("button", { name: "Set up" }).click();
  await expect(page.getByLabel("FrameTxt's address")).toHaveValue(base);
  await fillInProvider({ page, provider });
  await saveAndLink({ page, expect });
}

/** Types the provider's details in on the setup page. */
export async function fillInProvider({ page, provider }) {
  await page.getByLabel("Name on the button").fill("Pocket ID");
  await page.getByLabel("Issuer address").fill(provider);
  await page.getByLabel("Client ID").fill(CLIENT_ID);
  await page.getByLabel("Client secret").fill("client-secret-7f3a9c");
}

/** Step 3 of the setup page, and the visit to the provider. */
export async function saveAndLink({ page, expect }) {
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await page.getByRole("button", { name: "Save and connect" }).click();
  await page.getByRole("link", { name: "Continue as Dexter" }).click();
  await expect(page.getByText("Pocket ID · connected")).toBeVisible();
}

export async function signInWithPassword(page) {
  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await signInButton(page).click();
  await signOutButton(page).waitFor();
}

/** Another browser, which FrameTxt calls "Safari on iPhone". Close its context when done. */
export async function openPhone(page) {
  const context = await page.context().browser().newContext({
    userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
  });
  return context.newPage();
}

export async function signInWithProvider(page, base) {
  await page.goto(base);
  await providerButton(page).click();
  await page.getByRole("link", { name: "Continue as Dexter" }).click();
  await signOutButton(page).waitFor();
}

/** Tries a wrong password in the open window, then types the right one. Returns the button, without pressing it. */
export async function tryPasswords(expect, dialog, action) {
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
}
