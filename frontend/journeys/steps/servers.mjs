// Steps for journeys with media servers: the fake Plex and Tofa (backend/tests/fakeplex.py, faketofa.py).

export const PLEX_TOKEN = "good-token";
export const TOFA_KEY = "tofa_testkey000000000000000000000000000000000000";

export async function send({ page, base, expect }, method, path, data) {
  const r = await page.request.fetch(base + path, { method, data, headers: { "X-FrameTxt": "1" } });
  expect(r.ok(), await r.text()).toBe(true);
  return r.json();
}

/** Makes the fake Plex the main server, with its first library on, and reads it. */
export async function connectPlex(t) {
  await send(t, "POST", "/api/plex/manual", { base_url: t.servers.plex, token: PLEX_TOKEN, replace: true });
  const { libraries } = await send(t, "GET", "/api/libraries");
  await send(t, "PUT", "/api/libraries", { libraries: [{ id: libraries[0].id, enabled: true }] });
  await sync(t);
}

export async function sync(t) {
  await send(t, "POST", "/api/sync");
  await t.expect.poll(async () => (await send(t, "GET", "/api/sync")).job.status).toBe("succeeded");
}
