import { fillInProvider, makeAccount, PASSWORD, providerButton, saveAndLink, signInWithPassword, signOutButton } from "./steps/account.mjs";

/** FrameTxt opened at another address than the one single sign-on works at: finishing setup, signing in, and moving it. */
export default async function anotherAddress({ page, base, provider, expect }) {
  const other = base.replace("127.0.0.1", "localhost");
  const setup = "/settings/security/single-sign-on";
  const there = page.getByRole("button", { name: "Save and continue there" });
  await makeAccount({ page, base });

  // Setup: the details are saved here, and connecting goes on at FrameTxt's address.
  await page.goto(`${other}${setup}`);
  await signInWithPassword(page);
  await fillInProvider({ page, provider });
  await page.getByRole("button", { name: "Test" }).click();
  await expect(page.getByRole("status")).toContainText("Your client ID and secret are checked when you connect.");
  await expect(there).toHaveCount(0);
  await page.getByLabel("FrameTxt's address").fill(base);
  await expect(page.getByText(`finished at ${base}`)).toBeVisible();
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await there.click();
  await expect(page).toHaveURL(`${base}${setup}`);
  await expect(page.getByLabel("Client ID")).toHaveValue("k3Jx9vQ2");
  await expect(page.getByLabel("Your FrameTxt password")).toHaveValue("");
  await expect(there).toHaveCount(0);
  await saveAndLink({ page, expect });
  await page.goto(base); // the security page has a Sign out for each browser
  await signOutButton(page).click();
  await providerButton(page).waitFor();
  await expect(page.getByText("Continues at")).toHaveCount(0);

  // Signing in: the button goes on at FrameTxt's address, with the choice made here. The password works here too.
  await page.goto(other);
  await signOutButton(page).click();
  await expect(page.getByText(`Continues at ${new URL(base).host}`)).toBeVisible();
  await signInWithPassword(page);
  await signOutButton(page).click();
  await page.getByLabel("Keep me signed in").uncheck();
  await providerButton(page).click();
  await page.getByRole("link", { name: "Continue as Dexter" }).click();
  await expect(signOutButton(page)).toBeVisible();
  expect(page.url()).toBe(`${base}/`);
  const session = (await page.context().cookies(base)).find((c) => c.name === "frametxt_session");
  expect(session.expires).toBe(-1); // until the browser closes

  // A link that starts signing in does nothing at the wrong address, or it could go round in circles.
  await page.goto(`${other}/?sign-in=start`);
  await expect(page).toHaveURL(`${other}/`);
  await expect(providerButton(page)).toBeEnabled();
  await expect(page.getByRole("alert")).toHaveCount(0);

  // Moving FrameTxt: the link stays, and the provider has to know the new return address.
  await page.goto(`${base}${setup}`);
  const reminder = page.getByText("Add this new return address at your provider");
  await expect(page.getByLabel("FrameTxt's address")).toHaveValue(base);
  await expect(reminder).toHaveCount(0);
  await page.getByLabel("FrameTxt's address").fill(other);
  await expect(reminder).toBeVisible();
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await there.click();
  await expect(page).toHaveURL(`${other}${setup}`);
  await signInWithPassword(page);
  await page.goto(`${other}/settings/security`);
  await expect(page.getByText("Pocket ID · connected")).toBeVisible();
}
