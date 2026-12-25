import { CLIENT_ID, fillInProvider, makeAccount, PASSWORD, providerButton, saveAndLink, signInWithPassword, signOutButton } from "./steps/account.mjs";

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
  await page.getByLabel("FrameTxt's address").fill("https://");
  await expect(there).toHaveCount(0); // not an address yet
  await page.getByLabel("FrameTxt's address").fill(base);
  await expect(page.getByText(`finished at ${base}`)).toBeVisible();
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await there.click();
  await expect(page).toHaveURL(`${base}${setup}?moved=no`);
  await expect(page.getByText("Add this new return address")).toHaveCount(0); // it's the first one
  await expect(page.getByLabel("Client ID")).toHaveValue(CLIENT_ID);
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

  // The choice is still there after coming back without signing in.
  await signOutButton(page).click();
  await page.goto(other);
  await page.getByLabel("Keep me signed in").uncheck();
  await providerButton(page).click();
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page.getByRole("alert")).toContainText("You didn't finish signing in");
  await expect(page.getByLabel("Keep me signed in")).not.toBeChecked();

  // FrameTxt's address sends the browser back here (a proxy that redirects, say): it stops and says so.
  await page.route(`${base}/**`, (route) => route.fulfill({ status: 302, headers: { location: `${other}/?sign-in=start` } }));
  await page.goto(other);
  await providerButton(page).click();
  await expect(page.getByRole("alert")).toContainText("sent you back here");
  await expect(page).toHaveURL(`${other}/`);
  await page.unroute(`${base}/**`);

  // Nothing opens at FrameTxt's address (204 leaves the browser here, as Stop does): the password still works.
  await page.route(`${base}/**`, (route) => route.fulfill({ status: 204 }));
  await providerButton(page).click();
  await signInWithPassword(page);
  await page.unroute(`${base}/**`);
  await page.goto(other);
  await signOutButton(page).click();

  // Moving FrameTxt: the link stays, and the provider has to know the new return address.
  await page.goto(`${base}${setup}`);
  await signInWithPassword(page);
  const reminder = page.getByText("Add this new return address at Pocket ID");
  await expect(page.getByLabel("FrameTxt's address")).toHaveValue(base);
  await expect(reminder).toHaveCount(0);
  await page.getByLabel("FrameTxt's address").fill(other);
  await expect(reminder).toBeVisible();
  await expect(page.getByText("Your account stays connected.")).toBeVisible();
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await page.route(`${other}/**`, (route) => route.fulfill({ status: 204 })); // nothing opens there at first
  await there.click();
  await expect(there).toBeEnabled();
  await expect(reminder).toBeVisible(); // saved by now, and still to do
  await page.unroute(`${other}/**`);
  await there.click();
  await expect(page).toHaveURL(`${other}/settings/security?moved=yes`);
  await signInWithPassword(page);
  await expect(page.getByText("Pocket ID · connected")).toBeVisible();
  await expect(reminder).toBeVisible();
  await expect(page.getByText(`${other}/api/auth/oidc/callback`)).toBeVisible();

  // Nothing about the address changed: it's just saved, without going there or a reminder.
  await page.goto(`${base}${setup}`);
  await expect(page.getByLabel("FrameTxt's address")).toHaveValue(other);
  await page.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page).toHaveURL(`${base}/settings/security`);
  await expect(page.getByText("Pocket ID · connected")).toBeVisible();
  await expect(reminder).toHaveCount(0);
}
