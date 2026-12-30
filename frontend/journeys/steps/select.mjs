/** Picks something from one of FrameTxt's menus: `field` is the button that opens it. */
export async function choose(field, option) {
  await field.click();
  await field.page().getByRole("option", { name: option, exact: true }).click();
}
