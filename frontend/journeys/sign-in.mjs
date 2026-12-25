import { makeAccount, signInButton, signInWithPassword, signOutButton } from "./steps/account.mjs";

/** The owner makes their account, signs out, mistypes the password, and gets back in. */
export default async function signIn({ page, base, expect }) {
  const locked = async () => expect((await page.request.get(`${base}/api/status`)).status()).toBe(401);

  await page.goto(base);
  await expect(page.getByRole("heading", { name: "Make your account" })).toBeVisible();
  await locked();
  await makeAccount({ page, base });

  await signOutButton(page).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Sign in/ })).toHaveCount(1); // no provider is connected
  await locked();

  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill("harbour-lights-43");
  await signInButton(page).click();
  await expect(page.getByRole("alert")).toHaveText("Wrong username or password.");
  await locked();

  await signInWithPassword(page);
  await page.reload();
  await expect(signOutButton(page)).toBeVisible();
}
