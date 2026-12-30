import { makeAccount, PASSWORD } from "./steps/account.mjs";
import { connectPlex, layOut, send, TOFA_KEY } from "./steps/servers.mjs";
import { choose } from "./steps/select.mjs";

/** Settings → Media servers: every server with its logo and its own libraries, and changing one. */
export default async function mediaServers(t) {
  const { page, base, servers, expect } = t;
  await makeAccount(t);
  await connectPlex(t);
  await layOut(t, "Harbor Lights");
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

  // Its libraries are paired by the shows they share before it's added. Going back leaves nothing behind.
  const adding = page.getByRole("region", { name: "Add a server" });
  await expect(adding.getByRole("combobox", { name: "TV Shows gets cards from", exact: true })).toHaveText("TV Shows");
  await expect(adding.getByText("2 of 2 shows match")).toBeVisible();
  await adding.getByRole("button", { name: "Back" }).click();
  await adding.getByRole("button", { name: "Cancel" }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Add a server" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit Tofa" })).toBeHidden();
  await page.getByRole("button", { name: "Add a server" }).click();
  await page.getByRole("button", { name: "Tofa", exact: true }).click();
  await page.getByLabel("Tofa address").fill(servers.tofa);
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await page.getByLabel("API key").fill(TOFA_KEY);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await choose(adding.getByRole("combobox", { name: "TV Shows gets cards from", exact: true }), "Any library");
  await adding.getByRole("button", { name: "Add Tofa" }).click();
  await expect(page.getByText("4K TV Shows and TV Shows")).toBeVisible();

  // Changing one. Its name needs no password, and Cancel drops what was typed.
  const edit = page.getByRole("form", { name: "Edit Tofa" });
  await page.getByRole("button", { name: "Edit Tofa" }).click();
  await edit.getByLabel("Name", { exact: true }).fill("Nope");
  await edit.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Edit Tofa" }).click();
  await edit.getByRole("button", { name: "Test connection" }).click();
  await expect(edit.getByText(/^Connected/)).toBeVisible();
  await edit.getByLabel("Name", { exact: true }).fill("Attic");
  await edit.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("button", { name: "Edit Attic" })).toBeVisible();

  // A new address needs the key again, and the password. It has to be the same server.
  const attic = page.getByRole("form", { name: "Edit Attic" });
  await page.getByRole("button", { name: "Edit Attic" }).click();
  await attic.getByLabel("Address").fill(servers.tofa.replace("127.0.0.1", "localhost"));
  await expect(attic.getByRole("button", { name: "Test connection" })).toBeDisabled();
  await attic.getByLabel("API key").fill(TOFA_KEY);
  await attic.getByLabel("Your FrameTxt password").fill("not-the-password");
  await attic.getByRole("button", { name: "Save" }).click();
  await expect(attic.getByText("Your current password isn't right.")).toBeVisible();
  await attic.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await attic.getByRole("button", { name: "Save" }).click();
  await expect(attic).toBeHidden();
  await expect(page.getByText(servers.tofa.replace("127.0.0.1", "localhost"))).toBeVisible();

  // Each of its libraries gets cards from one of the main server's, or none.
  await page.getByRole("button", { name: "Edit Attic" }).click();
  await choose(attic.getByRole("combobox", { name: "4K TV Shows gets cards from" }), "TV Shows");
  await attic.getByRole("switch", { name: "Send cards to TV Shows", exact: true }).click();
  await expect(attic.getByText("1 matched")).toBeVisible();
  await attic.getByRole("button", { name: "Save" }).click();
  await expect(attic).toBeHidden();
  await page.getByRole("button", { name: "Edit Attic" }).click();
  await expect(attic.getByRole("combobox", { name: "4K TV Shows gets cards from" })).toHaveText("TV Shows");
  await expect(attic.getByRole("switch", { name: "Send cards to TV Shows", exact: true })).not.toBeChecked();
  await attic.getByRole("button", { name: "Cancel" }).click();

  // The main server's libraries are in its own form.
  await page.getByRole("button", { name: "Edit Fake Plex" }).click();
  const main = page.getByRole("form", { name: "Edit Fake Plex" });
  await main.getByRole("switch", { name: "Spoiler-safe stills for TV Shows" }).click();
  await main.getByRole("button", { name: "Save" }).click();
  await expect(main).toBeHidden();
  await page.getByRole("button", { name: "Edit Fake Plex" }).click();
  await expect(main.getByRole("switch", { name: "Spoiler-safe stills for TV Shows" })).toBeChecked();
  await main.getByRole("button", { name: "Cancel" }).click();

  // Make main: says what happens to the cards first, and asks for the password.
  await send(t, "PUT", "/api/settings/plex-webhook", { on: true });
  await page.getByRole("button", { name: "Edit Attic" }).click();
  await attic.getByRole("button", { name: "Make main" }).click();
  const ask = page.getByRole("alertdialog", { name: "Make Attic your main server?" });
  await expect(ask.getByText(/cards? (is|are) kept\./)).toBeVisible();
  await expect(ask.getByText("check the library mapping of Fake Plex")).toBeVisible();
  await ask.getByLabel("Your FrameTxt password").fill("not-the-password");
  await ask.getByRole("button", { name: /^Make main/ }).click();
  await expect(ask.getByText("Your current password isn't right.")).toBeVisible();
  await ask.getByLabel("Your FrameTxt password").fill(PASSWORD);
  await ask.getByRole("button", { name: /^Make main/ }).click();
  await expect(ask).toBeHidden();

  // The old main server stays, and waits until its mapping is checked.
  await expect(page.getByText("Check mapping")).toBeVisible();
  const left = page.getByRole("region", { name: "Finish switching to Attic" });
  await expect(left.getByText("0 of 2 done")).toBeVisible();
  await page.getByRole("button", { name: "Edit Fake Plex" }).click();
  await expect(main.getByText("Your main server changed")).toBeVisible();
  await main.getByRole("button", { name: "Looks right" }).click();
  await expect(main).toBeHidden();
  await expect(page.getByText("Check mapping")).toBeHidden();
  await expect(left.getByText("1 of 2 done")).toBeVisible();
  await left.getByRole("button", { name: "Dismiss" }).click();
  await expect(left).toBeHidden();
}
