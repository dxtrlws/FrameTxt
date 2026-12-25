import { connect, makeAccount, providerButton, signOutButton } from "./steps/account.mjs";

/** The owner connects their provider, signs out, and comes back in with it. */
export default async function singleSignOn({ page, base, provider, expect }) {
  await makeAccount({ page, base });
  await connect({ page, base, provider, expect });
  await expect(page.getByText("Only dexter@example.com can sign in with it.")).toBeVisible();

  await signOutButton(page).click(); // from the page that was open before anything was linked
  await expect(page.getByText("or use your password")).toBeVisible();
  await page.reload(); // nothing sends them to the provider by itself
  await providerButton(page).click();
  await page.getByRole("link", { name: "Continue as Dexter" }).click();
  await expect(signOutButton(page)).toBeVisible();
  expect(page.url()).toBe(`${base}/`);

  const session = async () => (await page.context().cookies()).find((c) => c.name === "frametxt_session");
  expect((await session()).expires).toBeGreaterThan(Date.now() / 1000 + 29 * 86400);

  await signOutButton(page).click();
  await page.getByLabel("Keep me signed in").uncheck();
  await providerButton(page).click();
  await page.getByRole("link", { name: "Continue as Dexter" }).click();
  await expect(signOutButton(page)).toBeVisible();
  expect((await session()).expires).toBe(-1); // until the browser closes

  await page.goto(`${base}/?sign-in=expired`); // signed in already: nothing to say, now or after signing out
  await expect(signOutButton(page)).toBeVisible();
  await expect(page).toHaveURL(`${base}/`);
  await signOutButton(page).click();
  await providerButton(page).waitFor();
  await expect(page.getByRole("alert")).toHaveCount(0);

  await page.route("**/api/auth/oidc/start", (route) => route.abort());
  await providerButton(page).click();
  await expect(page.getByRole("alert")).toContainText("Can't reach FrameTxt"); // not the provider's fault
}
