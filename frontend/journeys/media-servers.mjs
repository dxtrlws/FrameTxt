import { makeAccount } from "./steps/account.mjs";
import { connectPlex, TOFA_KEY } from "./steps/servers.mjs";

/** Settings → Media servers: every server with its logo and its own libraries. */
export default async function mediaServers(t) {
  const { page, base, servers, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await page.goto(`${base}/settings/server`);
  await expect(page.getByRole("heading", { name: "Media servers" })).toBeVisible();

  // Adding one: chosen by its logo and name.
  await page.getByRole("button", { name: "Add a server" }).click();
  for (const kind of ["Plex", "Jellyfin", "Emby", "Tofa"]) {
    const logo = page.getByRole("button", { name: kind, exact: true }).locator("img");
    await expect.poll(() => logo.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  }
  await page.getByRole("button", { name: "Tofa", exact: true }).click();
  await page.getByLabel("Tofa address").fill(servers.tofa);
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await page.getByLabel("API key").fill(TOFA_KEY);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText("4K TV Shows and TV Shows")).toBeVisible();
}
