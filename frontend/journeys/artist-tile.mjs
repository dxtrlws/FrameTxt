import { makeAccount } from "./steps/account.mjs";
import { connectPlex, send } from "./steps/servers.mjs";

/** An episode with only an artist's card: its picture on the show page offers to make FrameTxt's too. */
export default async function artistTile(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");
  // The artist's part is made up: every episode's card is theirs.
  await page.route(`**/api/shows/${id}`, async (route) => {
    const json = await (await route.fetch()).json();
    const artist = { artist: { creator: "mia", set_title: "Set" }, artist_covers: true };
    const seasons = json.seasons.map((s) => ({ ...s, episodes: s.episodes.map((e) => ({ ...e, ...artist })) }));
    await route.fulfill({ json: { ...json, seasons, aura: { off: false, creator: "mia", sets: 1, suggest_style: false, put_back: 0 } } });
  });
  const asked = [];
  page.on("request", (r) => r.method() === "POST" && /\/episodes\/\d+\/layout$/.test(r.url()) && asked.push(r.url()));
  await page.goto(`${base}/shows/${id}`);

  const tile = page.getByTitle("Make a FrameTxt card for this episode too").first();
  const dialog = page.getByRole("alertdialog");
  await tile.click();
  await expect(dialog).toContainText("The artist's card stays on Plex until you choose FrameTxt's.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect(asked).toHaveLength(0);

  await tile.click();
  await dialog.getByRole("button", { name: "Make a card" }).click();
  await expect(page).toHaveURL(/\/cards\/\d+$/);
  expect(asked).toHaveLength(1);
}
