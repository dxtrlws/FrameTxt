import { makeAccount } from "./steps/account.mjs";
import { connectPlex, layOut, send } from "./steps/servers.mjs";
import { inMore } from "./steps/show.mjs";

/** Fresh TMDB stills on a show: what it says before, the result, "Pick a still", and when it's greyed out. TMDB is made up. */
export default async function freshStills(t) {
  const { page, base, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
  const { shows } = await send(t, "GET", "/api/shows");
  const { id } = shows.find((s) => s.title === "Harbor Lights");

  let run = null;
  let change = (json) => json;
  await page.route("**/api/status", async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: { ...json, capabilities: { ...json.capabilities, tmdb: true } } });
  });
  await page.route(`**/api/shows/${id}`, async (route) => {
    const json = await (await route.fetch()).json();
    await route.fulfill({ json: change({ ...json, fresh_stills: run }) });
  });
  const none = { id: 7, left: 0, changed: 0, made: 0, same: 0, failed: 0, cancelled: 0, skipped: {}, needs_still: 0, unknown_show: false, retry: false, why: null };
  const asked = [];
  await page.route(`**/api/shows/${id}/layout`, async (route) => {
    asked.push(route.request().postDataJSON());
    run = { ...none, left: 2 };
    await route.fulfill({ json: { queued: 2, fresh_stills: run } });
  });
  const button = page.getByRole("menuitem", { name: /^Fresh TMDB stills/ });
  const press = async () => (await inMore(page, /^Fresh TMDB stills/)).click();
  /** Whether it can be pressed, looked at in the open menu. */
  const isOn = async (on) => {
    await inMore(page, /^Fresh TMDB stills/);
    if (on) await expect(button).not.toHaveAttribute("aria-disabled", "true");
    else await expect(button).toHaveAttribute("aria-disabled", "true");
    await page.keyboard.press("Escape");
    await expect(button).toHaveCount(0);
  };

  // Without AI placement nothing is asked first. The result comes when every card had its turn.
  const question = page.getByRole("alertdialog", { name: "Look for fresh TMDB stills?" });
  await page.goto(`${base}/shows/${id}`);
  await press();
  await expect(page.getByText("Looking for stills on TMDB: 2 to go")).toBeVisible();
  await isOn(false);
  await expect(question).toHaveCount(0);
  expect(asked).toEqual([{ refresh_tmdb: true }]);
  run = { ...none, changed: 1, same: 3, skipped: { by_hand: 2, artist: 1 }, needs_still: 1, failed: 1, retry: true, why: "Can't reach TMDB" };
  await expect(
    page.getByText("Fresh TMDB stills: 1 card changed, 3 stayed the same, 3 skipped (2 changed by hand, 1 with an artist's card). 1 needs a still picked. 1 couldn't be done: Can't reach TMDB. You can retry from the Queue page."),
  ).toBeVisible();
  await expect(page.getByText(/^The changed card waits in Review. If the old one is on .+, it stays there until you send the new one.$/)).toBeVisible();
  await isOn(true);

  // Only first cards: nothing changed, and there are no old ones.
  await press();
  await isOn(false);
  run = { ...none, made: 2 };
  await expect(page.getByText("Fresh TMDB stills: 2 new cards.", { exact: true })).toBeVisible();
  await expect(page.getByText("The new cards wait in Review.", { exact: true })).toBeVisible();

  // Once they're approved, that's over.
  await page.getByRole("button", { name: /^Approve \d+$/ }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: /^Approve \d+ cards?$/ }).click();
  await expect(page.getByText(/cards approved\.$/)).toBeVisible();
  await expect(page.getByText(/^Fresh TMDB stills: /)).toHaveCount(0);

  // History says the same.
  await page.route("**/api/events?*", async (route) => {
    const json = await (await route.fetch()).json();
    const event = { ...json.events[0], id: 99999, entity_type: "show", entity_id: id, action: "fresh_stills", details: { ...none, changed: 2, same: 1 } };
    await route.fulfill({ json: { ...json, events: [event, ...json.events] } });
  });
  await page.goto(`${base}/history`);
  await expect(page.getByText("2 cards changed, 1 stayed the same.")).toBeVisible();
  await page.goto(`${base}/shows/${id}`);

  // A card with no room for its text is marked.
  await expect(page.getByText("Pick a still", { exact: true })).toHaveCount(0);
  const each = (json, more) => ({ ...json, seasons: json.seasons.map((s) => ({ ...s, episodes: s.episodes.map((e, i) => ({ ...e, ...more(e, i) })) })) });
  change = (json) => each(json, (_, i) => (i === 0 ? { flags: ["pick_a_still"] } : {}));
  await page.reload();
  await expect(page.getByText("Pick a still", { exact: true })).toHaveCount(1);
  await expect(page.getByText(/^Fresh TMDB stills: /)).toHaveCount(0); // an old result isn't said again

  // With AI placement on, it says first that it's at most that many requests.
  change = (json) => ({ ...json, placement: { ...json.placement, ai: true } });
  await page.route(`**/api/shows/${id}/layout/count?fresh=true`, (route) =>
    route.fulfill({ json: { episodes: 2, ai_requests: 2, model: "llava", skipped: 0, by_hand: 0 } }),
  );
  await page.reload();
  await press();
  await expect(question).toContainText("that's up to 2 requests to your AI model (llava)");
  const before = asked.length;
  await question.getByRole("button", { name: "Look for stills" }).click();
  await expect.poll(() => asked.length).toBe(before + 1);

  // Artists' cards on every episode: there's nothing for it to do.
  run = null;
  const artist = { artist: { creator: "mia", set_title: "Set" }, artist_covers: true };
  change = (json) => each(json, (_, i) => ({ ...artist, ...(i ? { artist_pick: false, status: "artist" } : { artist_pick: true, status: "needs_review" }) }));
  await page.reload();
  await inMore(page, /^Fresh TMDB stills/);
  await expect(button).toHaveAttribute("aria-disabled", "true");
  await expect(button).toContainText("Every episode has an artist's card, and those are left alone");
}
