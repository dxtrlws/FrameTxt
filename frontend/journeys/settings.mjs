import { makeAccount } from "./steps/account.mjs";
import { connectPlex, send } from "./steps/servers.mjs";

// Every address Settings has had, the page that opens, and the part of it (or its tab).
const ADDRESSES = [
  ["server", "Media servers"],
  ["plex", "Media servers", "/settings/server"],
  ["kometa", "Media servers", "/settings/server#kometa", "Kometa and labels"],
  ["media-servers", "Media servers", "/settings/server#files", "Files next to the video"],
  ["tmdb", "TMDB and stills"],
  ["stills", "TMDB and stills", "/settings/tmdb#stills", "Which stills to use"],
  ["ai", "AI models"],
  ["aura", "AURA"],
  ["title-style", "Title style and fonts"],
  ["fonts", "Title style and fonts", "/settings/title-style/fonts", "Adding your own"],
  ["placement", "Title style and fonts", "/settings/title-style/fonts", "Adding your own"],
  ["new-episodes", "New episodes and schedules"],
  ["schedules", "New episodes and schedules", "/settings/new-episodes#sync", "Sync with Plex"],
  ["notifications", "Notifications"],
  ["appearance", "Appearance"],
  ["security", "Sign-in and security"],
  ["storage", "Storage and backups"],
  ["backups", "Storage and backups", "/settings/storage#backups", "Backups"],
  ["health", "Health and logs"],
  ["logs", "Health and logs", "/settings/health/logs"],
  ["about", "About"],
];

// A setting in every part of a page that quick search links to, by a name it has or had.
const SEARCHES = [
  ["Library mapping", "/settings/server#other"],
  ["Kometa and labels", "/settings/server#kometa"],
  ["How often FrameTxt syncs", "/settings/new-episodes#sync"],
  ["Text size", "/settings/appearance#accessibility"],
  ["Single sign-on", "/settings/security#single-sign-on"],
  ["Signed-in browsers", "/settings/security#browsers"],
  ["Recent sign-ins", "/settings/security#recent"],
  ["Stats", "/settings/storage#stats"],
  ["Files next to the video", "/settings/server#files"],
  ["Still sources", "/settings/tmdb#stills"],
  ["Media folder", "/settings/tmdb#media-folder"],
  ["AI placement", "/settings/ai#placement"],
  ["Default title style", "/settings/title-style"],
  ["Upload a font", "/settings/title-style/fonts"],
  ["Webhook", "/settings/new-episodes#webhook"],
  ["When the daily backup is made", "/settings/new-episodes#every-day"],
  ["Time zone", "/settings/appearance#dates"],
  ["Skip sign-in at home", "/settings/security#home"],
  ["Restore a backup", "/settings/storage#backups"],
  ["Export settings", "/settings/storage#settings-file"],
  ["Start over", "/settings/storage#start-over"],
  ["App log", "/settings/health/logs"],
];

/** Settings: every old address, and every part quick search links to, opens where the setting is now, and it can be seen. */
export default async function settings(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);

  for (const [old, title, now = `/settings/${old}`, part] of ADDRESSES) {
    await page.goto(`${base}/settings/${old}`);
    await expect(page.getByRole("heading", { level: 1, name: title, exact: true })).toBeVisible();
    await expect(page).toHaveURL(base + now);
    await expect(page.getByRole("navigation", { name: "Settings" }).locator('[aria-current="page"]')).toHaveText(new RegExp(`^${title}`));
    if (part) await expect(page.getByRole("heading", { level: 2, name: part, exact: true })).toBeInViewport();
  }
  for (const [old, now] of [["/fonts", "/settings/title-style/fonts"], ["/logs?q=sync", "/settings/health/logs?q=sync"], ["/settings/logs?q=sync", "/settings/health/logs?q=sync"], ["/about", "/settings/about"]]) {
    await page.goto(base + old);
    await expect(page).toHaveURL(base + now);
  }

  const search = page.getByRole("dialog", { name: "Search" });
  for (const [name, href] of SEARCHES) {
    await page.goto(`${base}/settings/about`);
    await page.getByRole("button", { name: "Find a setting" }).click();
    await page.keyboard.type(name);
    await search.getByRole("option", { name: new RegExp(`^${name}`) }).first().click();
    await expect(page).toHaveURL(base + href);
    const id = href.split("#")[1];
    if (id) await expect(page.locator(`#${id}`)).toBeInViewport();
  }

  // The tabs are addresses: Back goes to the one before.
  await page.goto(`${base}/settings/health`);
  await page.getByRole("button", { name: "Logs", exact: true }).click();
  await expect(page).toHaveURL(`${base}/settings/health/logs`);
  await expect(page.getByRole("link", { name: "Download log" })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(`${base}/settings/health`);

  // The arrow keys pick the next choice, like the browser's own.
  await page.goto(`${base}/settings/new-episodes`);
  const arrivals = page.getByRole("radiogroup", { name: "When a new episode arrives" });
  await arrivals.getByRole("radio", { name: /^Lay out and wait/ }).focus();
  const saved = page.waitForResponse((r) => r.request().method() === "PUT" && r.url().endsWith("/api/settings/plex-webhook"));
  await page.keyboard.press("ArrowUp");
  expect((await (await saved).json()).mode).toBe("off");
  await expect(arrivals.getByRole("radio", { name: /^Do nothing/ })).toBeChecked();
  // A media folder that couldn't be read the first time isn't shown, or saved, as an empty one.
  await send(t, "PUT", "/api/settings/media", { plex_prefix: "/data/tv", frames: true });
  await page.route("**/api/settings/media", (route) => route.abort(), { times: 1 });
  await page.goto(`${base}/settings/tmdb`);
  await expect(page.getByText("Couldn't load this setting.")).toBeVisible();
  await page.getByRole("switch", { name: /^Use .* thumbnails$/ }).click();
  await expect(page.getByLabel("Folder in Plex")).toHaveValue("/data/tv");
  await expect(page.getByText("Couldn't load this setting.")).toHaveCount(0);
  await page.goto(`${base}/settings/health`);

  // Health's own link goes to the part that fixes it. There's no backup yet.
  await page.getByRole("link", { name: "Open Backups" }).first().click();
  await expect(page).toHaveURL(`${base}/settings/storage#backups`);
  await expect(page.getByRole("button", { name: "Back up now" })).toBeInViewport();

  // Changes to the default title style aren't lost by going somewhere else.
  await page.goto(`${base}/settings/title-style`);
  await page.getByRole("radio", { name: "Bottom left", exact: true }).click();
  const leaving = page.getByRole("alertdialog", { name: "Leave without saving?" });
  await page.getByRole("link", { name: "AURA" }).click();
  await leaving.getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(`${base}/settings/title-style`);
  await page.getByRole("link", { name: "AURA" }).click();
  await leaving.getByRole("button", { name: /^Leave/ }).click();
  await expect(page).toHaveURL(`${base}/settings/aura`);

  // On a phone: the list first, then one page, and back.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base}/settings`);
  await page.getByRole("link", { name: /^Storage and backups/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Storage and backups" })).toBeVisible();
  await page.getByRole("link", { name: "‹ Settings" }).click();
  await expect(page.getByRole("link", { name: /^About/ })).toBeVisible();
}
