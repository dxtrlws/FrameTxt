import { expect } from "playwright/test";

const PASSWORD = "harbour-lights-42";

/** The owner makes their account, signs out, mistypes the password, and gets back in. */
export default async function signIn({ page, base }) {
  const locked = async () => expect((await page.request.get(`${base}/api/status`)).status()).toBe(401);

  await page.goto(base);
  await expect(page.getByRole("heading", { name: "Make your account" })).toBeVisible();
  await locked();
  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Password again").fill(PASSWORD);
  await page.getByRole("button", { name: "Make account" }).click();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await locked();

  await page.getByLabel("Username").fill("dexter");
  await page.getByLabel("Password", { exact: true }).fill("harbour-lights-43");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("Wrong username or password.");
  await locked();

  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}
