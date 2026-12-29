/** One of the actions in the show page's More menu, which is opened when it isn't yet. */
export async function inMore(page, name) {
  const item = page.getByRole("menuitem", { name });
  const more = page.getByRole("button", { name: "More" });
  if ((await more.getAttribute("aria-expanded")) !== "true") {
    await item.waitFor({ state: "detached" }); // a menu on its way out
    await more.click();
  }
  await item.waitFor();
  return item;
}
