import type { Route } from "@playwright/test";
import { test, expect } from "./test-base";
import { mockApi } from "./fixtures";

const ok = (body: unknown) => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
const item = (kind: string, key: string, label: string, text: string, status = "ok", reason: string | null = null, proposed: string | null = null) => ({ kind, key, label, text, id: `${kind}:${key}`, status, reason, proposed });

const CASES = [
  { id: 2, title: "Murder of Allison Feldman", status: "published", review: "waiting" },
  { id: 1, title: "The Lighthouse Keeper Vanishing", status: "published", review: "approved" },
];
const FILM_TITLE = "Did betrayal lead to the murder of Allison?";
const SHORT_TITLE = "A secret under one roof";
const review = (overrides: Record<string, unknown> = {}) => ({
  case: { id: 2, title: "Murder of Allison Feldman", status: "published" }, language: "en", review: "waiting", released_at: null, propagation: { state: "idle" },
  titles: [
    { key: "long", label: "Full film", title: item("film_title", "film", "Film title", FILM_TITLE) },
    { key: "C1", label: "Short 1", title: item("short_title", "C1", "Short 1 title", SHORT_TITLE) },
  ],
  description: item("description", "film", "YouTube description", "A short, soft description."),
  ...overrides,
});

async function mockPage(page: import("@playwright/test").Page, state: Record<string, unknown> = {}) {
  await mockApi(page);
  const seen: { search: string[]; approved: number; edits: unknown[] } = { search: [], approved: 0, edits: [] };
  await page.route("**/api/title-review/cases*", (r: Route) => { seen.search.push(new URL(r.request().url()).searchParams.get("q") ?? ""); return r.fulfill(ok({ cases: CASES })); });
  await page.route("**/api/cases/2/title-review", (r: Route) => r.fulfill(ok(review(state))));
  await page.route("**/api/cases/2/title-review/approve", (r: Route) => { seen.approved += 1; return r.fulfill(ok({ released: true, propagation: { state: "running" } })); });
  await page.route("**/api/cases/2/texts/en/**", (r: Route) => { seen.edits.push(r.request().postDataJSON()); return r.fulfill(ok({})); });
  return seen;
}

test("the page lists the last cases on the left, searches by name, and shows the English film and Short texts of the chosen case", async ({ page }) => {
  const seen = await mockPage(page);
  await page.goto("/title-review");
  await expect(page.getByText("Last five and pinned cases")).toBeVisible();
  await expect(page.getByRole("button", { name: /Murder of Allison Feldman/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Murder of Allison Feldman" })).toBeVisible();          // the first case is open
  for (const label of ["Full film", "Short 1"]) await expect(page.getByText(label, { exact: true })).toBeVisible();
  await expect(page.getByLabel("Film title")).toHaveValue(FILM_TITLE);
  await expect(page.getByLabel("Film title")).toHaveAttribute("lang", "en");
  await page.getByLabel("Search cases").fill("Allison");
  await expect(page.getByText("Search results")).toBeVisible();
  expect(seen.search).toContain("Allison");
});

test("the page points to the Covers tab and has no cover text or photograph controls", async ({ page }) => {
  await mockPage(page);
  await page.goto("/title-review");
  await expect(page.getByTestId("title-review-covers-note")).toContainText("Covers are made by you and handed over on the Covers tab.");
  await expect(page.getByLabel("YouTube description")).not.toHaveCount(0);
  await expect(page.getByRole("button", { name: "Full film photograph" })).toHaveCount(0);
  await expect(page.getByText("Cover text")).toHaveCount(0);
});

test("Approved is only possible when every text passes, and it sends the approval", async ({ page }) => {
  const seen = await mockPage(page);
  await page.goto("/title-review");
  await page.getByRole("button", { name: "Approved", exact: true }).click();
  await expect.poll(() => seen.approved).toBe(1);
  await expect(page.getByText(/The other languages are being written/)).toBeVisible();
});

test("a text that is refused or empty blocks the approval and shows why", async ({ page }) => {
  const bad = review().titles;
  bad[1] = { ...bad[1], title: item("short_title", "C1", "Short 1 title", "", "refused", "Only about the murder, no betrayal.") };
  await mockPage(page, { titles: bad });
  await page.goto("/title-review");
  await expect(page.getByRole("button", { name: "Approved", exact: true })).toBeDisabled();
  await expect(page.getByText("Refused: Only about the murder, no betrayal.")).toBeVisible();
  await expect(page.getByText(/Not ready to approve: Short 1 title is empty, refused or not checked/)).toBeVisible();
});

test("the progress and the proposed film titles of the other languages are shown after the approval", async ({ page }) => {
  await mockPage(page, { review: "approved", propagation: { state: "done", languages: ["de", "en"], done: ["de", "en"], written: { de: 11, en: 11 }, locked: [{ language: "de", label: "Film title", proposed: "War es Gewalt?" }], refused: [], failed: [] } });
  await page.goto("/title-review");
  await expect(page.getByText("The other languages are written.")).toBeVisible();
  await expect(page.getByText("DE: War es Gewalt?")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approved", exact: true })).toBeDisabled();                               // nothing to approve again
});

test("Use this saves a published film title and it survives switching cases", async ({ page }) => {
  const titles = review().titles;
  titles[0] = { ...titles[0], title: item("film_title", "film", "Film title", "", "refused", "Gives away the twist.", "Did betrayal lead to her death?") };
  const seen = await mockPage(page, { titles });
  let persisted = "";
  await page.route("**/api/cases/2/texts/en/film_title/film", async (route) => {
    const body = route.request().postDataJSON();
    seen.edits.push(body);
    persisted = body.text;
    await route.fulfill(ok({}));
  });
  await page.route("**/api/cases/2/title-review", (route) => {
    const current = review({ titles: [{ ...titles[0], title: item("film_title", "film", "Film title", persisted, "refused", "Gives away the twist.", "Did betrayal lead to her death?") }, titles[1]] });
    return route.fulfill(ok(current));
  });
  await page.route("**/api/cases/1/title-review", (route) => route.fulfill(ok(review({ case: { id: 1, title: "The Lighthouse Keeper Vanishing", status: "published" }, titles: [], description: null }))));
  await page.goto("/title-review");
  await expect(page.getByText("Suggested:")).toBeVisible();
  await expect(page.getByText("Did betrayal lead to her death?")).toBeVisible();
  await page.getByRole("button", { name: "Use this" }).click();
  await expect(page.getByLabel("Film title")).toHaveValue("Did betrayal lead to her death?");
  await expect.poll(() => seen.edits.length).toBeGreaterThan(0);
  expect(seen.edits[0]).toEqual({ text: "Did betrayal lead to her death?", revise_published: true });
  await page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ }).click();
  await expect(page.getByRole("heading", { name: "The Lighthouse Keeper Vanishing" })).toBeVisible();
  await page.getByRole("button", { name: /Murder of Allison Feldman/ }).click();
  await expect(page.getByLabel("Film title")).toHaveValue("Did betrayal lead to her death?");
});

test("switching cases waits for a typed draft to save", async ({ page }) => {
  await mockPage(page);
  let persisted = SHORT_TITLE;
  await page.route("**/api/cases/2/texts/en/short_title/C1", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    persisted = route.request().postDataJSON().text;
    await route.fulfill(ok({}));
  });
  await page.route("**/api/cases/2/title-review", (route) => {
    const titles = review().titles;
    titles[1] = { ...titles[1], title: item("short_title", "C1", "Short 1 title", persisted) };
    return route.fulfill(ok(review({ titles })));
  });
  await page.route("**/api/cases/1/title-review", (route) => route.fulfill(ok(review({ case: { id: 1, title: "The Lighthouse Keeper Vanishing", status: "published" }, titles: [], description: null }))));
  await page.goto("/title-review");
  await page.getByLabel("Short title").fill("Betrayal hidden at home");
  await page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ }).click();
  await expect(page.getByRole("heading", { name: "The Lighthouse Keeper Vanishing" })).toBeVisible();
  expect(persisted).toBe("Betrayal hidden at home");
  await page.getByRole("button", { name: /Murder of Allison Feldman/ }).click();
  await expect(page.getByLabel("Short title")).toHaveValue("Betrayal hidden at home");
});

test("a failed save keeps the draft open instead of discarding it on case switch", async ({ page }) => {
  const seen = await mockPage(page);
  await page.route("**/api/cases/2/texts/en/short_title/C1", (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "save unavailable" }) }));
  await page.goto("/title-review");
  await page.getByLabel("Short title").fill("A text that is not saved yet");
  await page.getByRole("button", { name: /The Lighthouse Keeper Vanishing/ }).click();
  await expect(page.getByRole("heading", { name: "Murder of Allison Feldman" })).toBeVisible();
  await expect(page.getByLabel("Short title")).toHaveValue("A text that is not saved yet");
  await expect(page.getByText("Save failed. Your text remains here.")).toBeVisible();
  await page.getByRole("button", { name: "Approved", exact: true }).click();
  expect(seen.approved).toBe(0);
});
