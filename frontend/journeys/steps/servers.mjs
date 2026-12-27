// Steps for journeys with media servers: the fake Plex and Tofa (backend/tests/fakeplex.py, faketofa.py).

export const PLEX_TOKEN = "good-token";
export const TOFA_KEY = "tofa_testkey000000000000000000000000000000000000";

export async function send({ page, base, expect }, method, path, data) {
  const r = await page.request.fetch(base + path, { method, data, headers: { "X-FrameTxt": "1" } });
  expect(r.ok(), await r.text()).toBe(true);
  return r.json();
}

/** Makes the fake Plex the main server, with its first library on, and reads it. Setup only takes another server while no
 * library is on, so the test server's goes off first. */
export async function connectPlex(t) {
  const before = await send(t, "GET", "/api/libraries");
  await send(t, "PUT", "/api/libraries", { libraries: before.libraries.map((l) => ({ id: l.id, enabled: false })) });
  await send(t, "POST", "/api/plex/manual", { base_url: t.servers.plex, token: PLEX_TOKEN });
  const { libraries } = await send(t, "GET", "/api/libraries");
  await send(t, "PUT", "/api/libraries", { libraries: [{ id: libraries[0].id, enabled: true }] });
  await sync(t);
}

export async function sync(t) {
  await send(t, "POST", "/api/sync");
  await t.expect.poll(async () => (await send(t, "GET", "/api/sync")).job.status).toBe("succeeded");
}

/** Gives every episode of a show a card, by its title. */
export async function layOut(t, title) {
  const { shows } = await send(t, "GET", "/api/shows");
  const show = shows.find((s) => s.title === title);
  await send(t, "POST", `/api/shows/${show.id}/layout`, {});
  const waiting = async () => {
    const { queue, review_count } = await send(t, "GET", "/api/status");
    return queue.queued + queue.running + (review_count ? 0 : 1);
  };
  await t.expect.poll(waiting, { timeout: 60_000 }).toBe(0);
}
