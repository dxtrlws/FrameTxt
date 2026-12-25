import { connect, makeAccount, providerButton, signInButton, signOutButton } from "./steps/account.mjs";

/** The sign-in page on a phone: both ways in fit on the screen, and the provider's button works. */
export default async function singleSignOnPhone({ page, base, provider, expect }) {
  await makeAccount({ page, base });
  await connect({ page, base, provider, expect });
  await page.goto(base);
  await signOutButton(page).click();
  await providerButton(page).waitFor();

  await page.setViewportSize({ width: 390, height: 844 });
  for (const part of [providerButton(page), signInButton(page), page.getByLabel("Keep me signed in")]) await expect(part).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  await providerButton(page).click();
  await page.getByRole("link", { name: "Continue as Dexter" }).click();
  await expect(page.getByRole("link", { name: "Library" })).toBeVisible();
}
