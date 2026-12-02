import type { Route } from "@playwright/test";
import { test, expect } from "./test-base";
import { mockApi } from "./fixtures";

const ok = (body: unknown) => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
const item = (kind: string, key: string, label: string, text: string, theme = "ok", withheld: string | null = null, proposed: string | null = null) => ({ kind, key, label, text, id: `${kind}:${key}`, theme, withheld, proposed });

const CASES = [
  { id: 2, title: "Murder of Allison Feldman", status: "published", review: "waiting" },
  { id: 1, title: "The Lighthouse Keeper Vanishing", status: "published", review: "approved" },
];
const PHOTOS = [
  { asset_id: 11, person: "Allison F.", code: "VIS_000011", image_url: "/api/visuals/11/file", width: 373, height: 459, face_ok: true, face_note: "One woman's face." },
  { asset_id: 12, person: "Boyfriend", code: "VIS_000012", image_url: "/api/visuals/12/file", width: 689, height: 425, face_ok: false, face_note: "Three faces." },
];
const review = (overrides: Record<string, unknown> = {}) => ({
  case: { id: 2, title: "Murder of Allison Feldman", status: "published" }, language: "fa", review: "waiting", released_at: null, photos: PHOTOS, propagation: { state: "idle" },
  covers: [
    { key: "long", label: "Full film", title: item("film_title", "film", "Film title", "آیا شدت تجاوز به قتل دختر زیبا منجر شده بود؟"), cover_text: item("cover_text", "long", "Film cover text", "تجاوز و خیانت؛ رازی که پنهان ماند"), photo_asset_id: null },
    { key: "C1", label: "Short 1", title: item("short_title", "C1", "Short 1 title", "هوس ممنوع در خانه"), cover_text: item("cover_text", "C1", "Short 1 cover text", "خیانت زیر یک سقف؛ چه کسی دروغ می‌گفت؟"), photo_asset_id: 11 },
  ],
  ...overrides,
});

async function mockPage(page: import("@playwright/test").Page, state: Record<string, unknown> = {}) {
  await mockApi(page);
  const seen: { search: string[]; photos: unknown[]; approved: number; edits: unknown[] } = { search: [], photos: [], approved: 0, edits: [] };
  await page.route("**/api/persian-review/cases*", (r: Route) => { seen.search.push(new URL(r.request().url()).searchParams.get("q") ?? ""); return r.fulfill(ok({ cases: CASES })); });
  await page.route("**/api/cases/2/persian-review", (r: Route) => r.fulfill(ok(review(state))));
  await page.route("**/api/cases/2/persian-review/photos", (r: Route) => { seen.photos.push(r.request().postDataJSON()); return r.fulfill(ok({ finished: true, assignment: {}, override: [], photo_ids: [], approved_by: "owner", finished_at: null })); });
  await page.route("**/api/cases/2/persian-review/approve", (r: Route) => { seen.approved += 1; return r.fulfill(ok({ released: true, covers: { made: 2, skipped: [] }, propagation: { state: "running" } })); });
  await page.route("**/api/cases/2/texts/fa/**", (r: Route) => { seen.edits.push(r.request().postDataJSON()); return r.fulfill(ok({})); });
  return seen;
}

test("the page lists the last cases on the left, searches by name, and shows the Persian film and Short texts of the chosen case", async ({ page }) => {
  const seen = await mockPage(page);
  await page.goto("/persian-review");
  await expect(page.getByText("Last five and pinned cases")).toBeVisible();
  await expect(page.getByRole("button", { name: /Murder of Allison Feldman/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Murder of Allison Feldman" })).toBeVisible();          // the first case is open
  for (const label of ["Full film", "Short 1"]) await expect(page.getByText(label, { exact: true })).toBeVisible();
  await expect(page.getByLabel("Film title")).toHaveValue("آیا شدت تجاوز به قتل دختر زیبا منجر شده بود؟");
  await expect(page.getByLabel("Film title")).toHaveAttribute("dir", "rtl");
  await page.getByLabel("Search cases").fill("Allison");
  await expect(page.getByText("Search results")).toBeVisible();
  expect(seen.search).toContain("Allison");
});

test("each film and Short has a picture list of the case's approved photographs, and a choice is saved", async ({ page }) => {
  const seen = await mockPage(page);
  await page.goto("/persian-review");
  await page.getByRole("button", { name: "Full film photograph" }).click();
  const list = page.getByRole("listbox", { name: "Full film photographs" });
  await expect(list.getByRole("option")).toHaveCount(3);                                                       // no photograph + the two approved ones
  await expect(list.locator("img")).toHaveCount(2);                                                            // each photograph is shown as a picture, not only named
  await expect(list.getByRole("option", { name: /Allison F\. VIS_000011/ })).toBeVisible();                    // with the person it shows
  await expect(list.getByText("face rule not met")).toBeVisible();
  await list.getByRole("option", { name: /VIS_000011/ }).click();
  await expect.poll(() => seen.photos.length).toBeGreaterThan(0);
  expect(seen.photos[0]).toEqual({ assignment: { C1: 11, long: 11 } });                                       // the choice of Short 1 is kept
  await expect(list).toBeHidden();
});

test("Approved is only possible when every text passes, and it sends the approval", async ({ page }) => {
  const seen = await mockPage(page);
  await page.goto("/persian-review");
  await page.getByRole("button", { name: "Approved", exact: true }).click();
  await expect.poll(() => seen.approved).toBe(1);
  await expect(page.getByText(/The other languages are being written/)).toBeVisible();
});

test("a text that is refused or empty blocks the approval and shows why", async ({ page }) => {
  const bad = review().covers;
  bad[1] = { ...bad[1], title: item("short_title", "C1", "Short 1 title", "", "refused", "Only about the murder, no betrayal.") };
  await mockPage(page, { covers: bad });
  await page.goto("/persian-review");
  await expect(page.getByRole("button", { name: "Approved", exact: true })).toBeDisabled();
  await expect(page.getByText("Withheld: Only about the murder, no betrayal.")).toBeVisible();
  await expect(page.getByText(/Not ready to approve: Short 1 title is empty, refused or not checked/)).toBeVisible();
});

test("the progress and the proposed film titles of the other languages are shown after the approval", async ({ page }) => {
  await mockPage(page, { review: "approved", propagation: { state: "done", languages: ["de", "en"], done: ["de", "en"], written: { de: 11, en: 11 }, locked: [{ language: "de", label: "Film title", proposed: "War es Gewalt?" }], refused: [], failed: [] } });
  await page.goto("/persian-review");
  await expect(page.getByText("The other languages are written.")).toBeVisible();
  await expect(page.getByText("DE: War es Gewalt?")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approved", exact: true })).toBeDisabled();                               // nothing to approve again
});

test("Use this saves a published film title and it survives switching cases", async ({ page }) => {
  const covers = review().covers;
  covers[0] = { ...covers[0], title: item("film_title", "film", "Film title", "", "refused", "Gives away the twist.", "آیا خیانت به مرگ منجر شد؟") };
  const seen = await mockPage(page, { covers });
  let persisted = "";
  await page.route("**/api/cases/2/texts/fa/film_title/film", async (route) => {
    const body = route.request().postDataJSON();
    seen.edits.push(body);
    persisted = body.text;
    await route.fulfill(ok({}));
  });
  await page.route("**/api/cases/2/persian-review", (route) => {
    const current = review({ covers: [{ ...covers[0], title: item("film_title", "film", "Film title", persisted, "refused", "Gives away the twist.", "آیا خیانت به مرگ منجر شد؟") }, covers[1]] });
    return route.fulfill(ok(current));
  });
  await page.route("**/api/cases/1/persian-review", (route) => route.fulfill(ok(review({ case: { id: 1, title: "The Lighthouse Keeper Vanishing", status: "published" }, covers: [] }))));
  await page.goto("/persian-review");
  await expect(page.getByText("Suggested:")).toBeVisible();
  await expect(page.getByText("آیا خیانت به مرگ منجر شد؟")).toBeVisible();
  await page.getByRole("button", { name: "Use this" }).click();
  await expect(page.getByLabel("Film title")).toHaveValue("آیا خیانت به مرگ منجر شد؟");
  await expect.poll(() => seen.edits.length).toBeGreaterThan(0);
  expect(seen.edits[0]).toEqual({ text: "آیا خیانت به مرگ منجر شد؟", revise_published: true });
  await page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ }).click();
  await expect(page.getByRole("heading", { name: "The Lighthouse Keeper Vanishing" })).toBeVisible();
  await page.getByRole("button", { name: /Murder of Allison Feldman/ }).click();
  await expect(page.getByLabel("Film title")).toHaveValue("آیا خیانت به مرگ منجر شد؟");
});

test("switching cases waits for a typed draft to save", async ({ page }) => {
  await mockPage(page);
  let persisted = "هوس ممنوع در خانه";
  await page.route("**/api/cases/2/texts/fa/short_title/C1", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    persisted = route.request().postDataJSON().text;
    await route.fulfill(ok({}));
  });
  await page.route("**/api/cases/2/persian-review", (route) => {
    const covers = review().covers;
    covers[1] = { ...covers[1], title: item("short_title", "C1", "Short 1 title", persisted) };
    return route.fulfill(ok(review({ covers })));
  });
  await page.route("**/api/cases/1/persian-review", (route) => route.fulfill(ok(review({ case: { id: 1, title: "The Lighthouse Keeper Vanishing", status: "published" }, covers: [] }))));
  await page.goto("/persian-review");
  await page.getByLabel("Short title").fill("خیانت پنهان در خانه");
  await page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ }).click();
  await expect(page.getByRole("heading", { name: "The Lighthouse Keeper Vanishing" })).toBeVisible();
  expect(persisted).toBe("خیانت پنهان در خانه");
  await page.getByRole("button", { name: /Murder of Allison Feldman/ }).click();
  await expect(page.getByLabel("Short title")).toHaveValue("خیانت پنهان در خانه");
});

test("a failed save keeps the draft open instead of discarding it on case switch", async ({ page }) => {
  const seen = await mockPage(page);
  await page.route("**/api/cases/2/texts/fa/short_title/C1", (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "save unavailable" }) }));
  await page.goto("/persian-review");
  await page.getByLabel("Short title").fill("متنی که هنوز ذخیره نشده");
  await page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ }).click();
  await expect(page.getByRole("heading", { name: "Murder of Allison Feldman" })).toBeVisible();
  await expect(page.getByLabel("Short title")).toHaveValue("متنی که هنوز ذخیره نشده");
  await expect(page.getByText("Save failed. Your text remains here.")).toBeVisible();
  await page.getByRole("button", { name: "Approved", exact: true }).click();
  expect(seen.approved).toBe(0);
});
