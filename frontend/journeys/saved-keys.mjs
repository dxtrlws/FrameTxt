import { makeAccount } from "./steps/account.mjs";

/** A saved key only goes to the address it was saved for: the forms ask for it again when the address changes. */
export default async function savedKeys({ page, base, expect }) {
  await makeAccount({ page, base });
  const send = async (method, path, data) => {
    const r = await page.request.fetch(base + path, { method, data, headers: { "X-FrameTxt": "1" } });
    expect(r.ok()).toBe(true);
  };
  await send("PUT", "/api/aura", { on: false, url: "http://127.0.0.1:9", key: "saved-key-5f2c81" });
  const fields = { server: "https://gotify.example.com", token: "saved-key-5f2c81" };
  await send("POST", "/api/settings/notifications/services", { kind: "gotify", name: "Den", fields });

  // A notification service.
  await page.goto(`${base}/settings/notifications`);
  await page.getByRole("button", { name: "Edit", exact: true }).first().click();
  const dialog = page.getByRole("dialog", { name: "Change Gotify" });
  const saved = dialog.getByPlaceholder("Saved: leave blank to keep it");
  await expect(saved).toBeVisible();
  await dialog.getByPlaceholder("https://gotify.example.com").fill("https://other.example.com");
  await expect(saved).toHaveCount(0);
  await expect(dialog).toContainText("The address is different, so type the hidden fields again.");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toContainText("Fill in the app token.");
  await dialog.getByPlaceholder("https://gotify.example.com").fill("https://gotify.example.com/");
  await expect(saved).toBeVisible();
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toHaveCount(0);

  // An AI model on a server of your own.
  const model = { provider: "openai_compatible", model: "llava", base_url: "http://127.0.0.1:9", api_key: "saved-key-5f2c81" };
  await send("POST", "/api/ai-models", model);
  await page.goto(`${base}/settings/ai`);
  await page.getByRole("button", { name: "Edit", exact: true }).first().click();
  await expect(page.getByPlaceholder(/^Saved key .* \(leave blank to keep it\)$/)).toBeVisible();
  await page.getByPlaceholder("http://192.168.1.20:11434").fill("http://127.0.0.1:7/v1");
  await expect(page.getByPlaceholder("Type the key again for this address")).toBeVisible();

  // A login in an address isn't shown again, and stays when the form is saved.
  const login = "me:harbour-lights-99";
  await send("PUT", "/api/settings/plex-webhook", { on: true, base_url: `http://${login}@frametxt.example.com` });
  await page.goto(`${base}/settings/new-episodes`);
  await expect(page.getByText("type the login of this address in place of •••")).toBeVisible();
  await send("POST", "/api/settings/notifications/services", { kind: "ntfy", name: "Attic", fields: { server: `https://${login}@ntfy.example.com`, topic: "t" } });
  await page.goto(`${base}/settings/notifications`);
  await page.getByRole("button", { name: "Edit", exact: true }).last().click();
  const attic = page.getByRole("dialog", { name: "Change ntfy" });
  await expect(attic.getByPlaceholder("https://ntfy.sh")).toHaveValue("https://•••@ntfy.example.com");
  await attic.getByRole("button", { name: "Save", exact: true }).click();
  await expect(attic).toHaveCount(0);

  // A settings file that moves AURA says that its key has to be typed again.
  await page.goto(`${base}/settings/backups`);
  const file = { format: "frametxt-settings", version: 1, settings: { "aura.url": "http://127.0.0.1:7" } };
  await page.locator('input[type="file"]').setInputFiles({ name: "settings.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(file)) });
  const importing = page.getByRole("alertdialog", { name: "Import 1 change?" });
  await expect(importing).toContainText("AURA: the file has another address");
  await importing.getByRole("button", { name: "Cancel" }).click();

  // AURA: nothing answers there, so turning it on shows the form.
  await page.goto(`${base}/settings/aura`);
  await page.getByRole("switch").first().click();
  const address = page.getByLabel("Address");
  await expect(page.getByLabel("Saved", { exact: true })).toBeVisible();
  await address.fill("http://127.0.0.1:7");
  await expect(page.getByPlaceholder("Type the key again for this address")).toBeVisible();
  await expect(page.getByRole("button", { name: "Connect", exact: true })).toBeDisabled();
  await address.fill("http://127.0.0.1:9");
  await expect(page.getByLabel("Saved", { exact: true })).toBeVisible();
}
