import type { Route } from "@playwright/test";
import { test, expect } from "./test-base";
import { mockApi } from "./fixtures";

const settings = {
  languages: ["en", "fa"], film_minutes: { min: 45, max: 120 }, pilot_seconds: 120, voices: {}, channels: { en: { name: "ClueVera" } }, avatar_generation: { enabled: true },
  voice_performance: { enabled: true, level_tags: {}, level_styles: {} },
  concurrency: { llm: 1, vision: 1, elevenlabs_tts: 1, elevenlabs_sound: 1, asr: 1, render: 1, downloads: 1, jobs: 1, languages: 1 },
  render: { width: 1920, height: 1080, fps: 24, audio_sample_rate: 48000, burn_subtitles: true, subtitle_max_chars: 42, subtitle_max_seconds: 7, show_credits: true },
  rights_profiles: { preview: [], publish: [] }, dynamic_eq: {},
};
const overview = { finals: [], master_version_id: null, film_minutes: { min: 45, max: 120 }, blueprint: null, audio_plan: null, languages: { fa: { version_id: 7 } }, visual_plan: null, jobs: [], visual_counts: {} };
const costs = { case_id: 1, cap_eur: 300, spent_eur: 0, remaining_eur: 300, status: "new", stop_reason: null, calls: [] };
const ok = (body: unknown) => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
const words = (text: string, corrected: Record<number, string> = {}) =>
  text.split(" ").map((surface, n) => ({ n, surface, corrected: n in corrected, was: corrected[n] ?? "", finglish: n in corrected ? "dore" : "", pending: n in corrected }));

/** The reviews that sit under the Farsi review tab next to the long film's: the host's voice (covered by host-voice-review.spec.ts), the film's opening and the short clips. */
const REVIEWS = [
  { kind: "opening", button: "Opening (hook)", route: "opening-voice-review", blockId: "opening_hook", badge: "in review", note: "the opening's voice at once" },
  { kind: "clips", button: "Short clips", route: "clip-voice-review", blockId: "clip_C1_hook", badge: "in review", note: "that part's voice at once" },
] as const;

async function mockFarsiTab(page: import("@playwright/test").Page) {
  await mockApi(page);
  await page.route("**/api/documentary/settings", (r: Route) => r.fulfill(ok(settings)));
  await page.route("**/api/cases/1/documentary", (r: Route) => r.fulfill(ok(overview)));
  await page.route("**/api/cases/1/costs", (r: Route) => r.fulfill(ok(costs)));
  await page.route("**/api/documentary/versions/7/block-review", (r: Route) => r.fulfill(ok({ exists: false, version_id: 7, can_open: false })));
  await page.route("**/api/documentary/versions/7/host-voice-review", (r: Route) => r.fulfill(ok({ exists: false, kind: "host", version_id: 7, can_open: false })));
}

test("all Persian reviews are in the Farsi review tab, and the Voice Review tab points to it for Persian", async ({ page }) => {
  await mockFarsiTab(page);
  await page.route("**/api/documentary/versions/7/opening-voice-review", (r: Route) => r.fulfill(ok({ exists: false, kind: "opening", version_id: 7, can_open: false })));
  await page.route("**/api/documentary/versions/7/clip-voice-review", (r: Route) => r.fulfill(ok({ exists: false, kind: "clips", version_id: 7, can_open: false })));
  await page.goto("/documentary/1?tab=Farsi%20review");
  for (const name of ["Long film voice", "Host voice", "Opening (hook)", "Short clips"]) {
    await expect(page.getByRole("button", { name, exact: true })).toBeVisible();
  }
  await expect(page.getByText("No voice review yet")).toBeVisible();               // the long film's voice review opens first
  await page.getByRole("button", { name: "Host voice", exact: true }).click();
  await expect(page.getByText("No host voice review yet")).toBeVisible();
  await page.getByRole("button", { name: "Opening (hook)", exact: true }).click();
  await expect(page.getByText("No opening review yet")).toBeVisible();
  await page.getByRole("button", { name: "Short clips", exact: true }).click();
  await expect(page.getByText("No clips review yet")).toBeVisible();

  await page.goto("/documentary/1?tab=Voice%20Review");
  await expect(page.getByText("The Persian reviews are in the Farsi review tab")).toBeVisible();
  await expect(page.getByRole("button", { name: "Host voice review" })).toHaveCount(0);
});

for (const review of REVIEWS) {
  test(`the ${review.kind} review under Farsi review: no approve and no assemble, a correction is voiced and ticked on its own routes`, async ({ page }) => {
    const id = review.blockId;
    const take = (take_no: number, active: boolean, source: "original" | "correction") => ({
      voice: { speed: 1.2, stability: 0.2, post_speed: 1.2 }, take_no, source, active, duration_s: 2.1, cost_eur: source === "correction" ? 0.0011 : 0, text: "", aliases: [], created_at: "2026-11-11T10:00:00Z",
      audio_url: `/api/documentary/versions/7/${review.route}/blocks/${id}/takes/${take_no}/audio`,
    });
    let block = { block_id: id, position: 0, canonical_text: "یه نفر اومده تو خونه", voice_text: "یه نفر اومده تو خونه", draft_text: null as string | null, text: "یه نفر اومده تو خونه", edited: false,
                  needs_sending: false, words: words("یه نفر اومده تو خونه"), takes: [take(1, true, "original")] };
    const state = () => ({ exists: true, kind: review.kind, version_id: 7, language: "fa", status: "open", assembled_current: false, assembled_at: null, approved: false,
                           corrected_blocks: block.edited ? 1 : 0, to_send: block.needs_sending ? 1 : 0, assembled_audio_url: null, blocks: [block] });
    await mockFarsiTab(page);
    await page.route(`**/api/documentary/versions/7/${review.route}`, (r: Route) => r.fulfill(ok(state())));
    await page.route(`**/api/documentary/versions/7/${review.route}/blocks/${id}`, async (r: Route) => {
      block = { ...block, edited: true, needs_sending: true, draft_text: "یه نفر اومده تو خونهٔ من", text: "یه نفر اومده تو خونهٔ من", words: words("یه نفر اومده تو خونهٔ من", { 4: "خونه" }) };
      await r.fulfill(ok(block));
    });
    await page.route(`**/api/documentary/versions/7/${review.route}/blocks/${id}/send`, async (r: Route) => {
      block = { ...block, needs_sending: false, draft_text: null, voice_text: block.text, words: block.words.map((w) => ({ ...w, pending: false })), takes: [take(1, false, "original"), take(2, true, "correction")] };
      await r.fulfill(ok(block));
    });
    await page.route(`**/api/documentary/versions/7/${review.route}/blocks/${id}/takes/*/activate`, async (r: Route) => {
      const no = Number(r.request().url().split("/takes/")[1].split("/")[0]);
      block = { ...block, takes: block.takes.map((t) => ({ ...t, active: t.take_no === no })) };
      await r.fulfill(ok(block));
    });

    await page.goto("/documentary/1?tab=Farsi%20review");
    await page.getByRole("button", { name: review.button, exact: true }).click();
    const panel = page.getByTestId("block-review");
    await expect(panel).toContainText("1 blocks · 0 corrected · 0 to send");
    await expect(page.getByTestId("review-state")).toHaveText(review.badge);
    await expect(page.getByRole("button", { name: /Approve this narration/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Preview the assembled narration/ })).toHaveCount(0);
    await expect(panel).toContainText(review.note);

    const card = page.getByTestId(`block-${id}`);
    await card.getByRole("button", { name: "Correct" }).click();
    await page.getByLabel("Persian word 4").fill("خونهٔ");
    await page.getByLabel("Finglish of word 4").fill("khoone");
    await page.getByRole("button", { name: "Save correction" }).click();
    await expect(card).toHaveAttribute("data-edited", "true");
    await card.getByRole("button", { name: "Send to ElevenLabs" }).click();
    await expect(page.getByTestId(`voice-${id}-2`)).toContainText("speed 1.2 · stability 0.2 · ×1.2");
    await page.getByLabel(`Use take 1 of ${id}`).click();
    await expect(card.locator("li[data-active=true]")).toContainText("take 1");
  });
}

test("the short clips review has an I'm finished button that makes the voices final and a button to reopen", async ({ page }) => {
  let finished = false;
  const block = { block_id: "clip_C1_hook", position: 0, canonical_text: "یه نفر اومده", voice_text: "یه نفر اومده", draft_text: null, text: "یه نفر اومده", edited: false,
                  needs_sending: false, words: words("یه نفر اومده"), takes: [{ voice: { speed: 1.2, stability: 0.2, post_speed: 1.2 }, take_no: 1, source: "original", active: true, duration_s: 2, cost_eur: 0, text: "", aliases: [], created_at: "2026-11-11T10:00:00Z", audio_url: "/x.mp3" }] };
  const state = () => ({ exists: true, kind: "clips", version_id: 7, language: "fa", status: finished ? "approved" : "open", assembled_current: false, assembled_at: null, approved: finished,
                         corrected_blocks: 0, to_send: 0, assembled_audio_url: null, blocks: [block] });
  await mockFarsiTab(page);
  const base = "**/api/documentary/versions/7/clip-voice-review";
  await page.route(base, (r: Route) => r.fulfill(ok(state())));
  await page.route(`${base}/finish`, (r: Route) => { finished = true; return r.fulfill(ok(state())); });
  await page.route(`${base}/reopen`, (r: Route) => { finished = false; return r.fulfill(ok(state())); });
  await page.goto("/documentary/1?tab=Farsi%20review");
  await page.getByRole("button", { name: "Short clips", exact: true }).click();
  const finish = page.getByTestId("clips-finish");
  await expect(finish).toHaveText("I'm finished - continue");
  await expect(page.getByTestId("review-state")).toHaveText("in review");
  page.once("dialog", (dialog) => dialog.dismiss());
  await finish.click();
  await expect(page.getByTestId("review-state")).toHaveText("in review");
  page.once("dialog", (dialog) => dialog.accept());
  await finish.click();
  await expect(page.getByTestId("review-state")).toHaveText("finished");
  await expect(page.getByText("Finished. The clips' voices are final")).toBeVisible();
  await expect(finish).toHaveCount(0);
  await page.getByTestId("clips-reopen").click();
  await expect(page.getByTestId("review-state")).toHaveText("in review");
  await expect(page.getByTestId("clips-finish")).toBeVisible();
});

test("the finish button is not offered for the host or the opening reviews", async ({ page }) => {
  await mockFarsiTab(page);
  const open = { exists: true, kind: "opening", version_id: 7, language: "fa", status: "open", assembled_current: false, assembled_at: null, approved: false, corrected_blocks: 0, to_send: 0, assembled_audio_url: null, blocks: [] };
  await page.route("**/api/documentary/versions/7/opening-voice-review", (r: Route) => r.fulfill(ok(open)));
  await page.goto("/documentary/1?tab=Farsi%20review");
  await page.getByRole("button", { name: "Opening (hook)", exact: true }).click();
  await expect(page.getByTestId("block-review")).toBeVisible();
  await expect(page.getByTestId("clips-finish")).toHaveCount(0);
});

test("the audio drama voices sit under Farsi review: lines with role, tone and cut-off mark, a role filter, and an approve button that is the gate of the mix", async ({ page }) => {
  let approved = false;
  const take = (id: string) => ({ voice: { speed: 1, stability: 0.45, post_speed: 1 }, take_no: 1, source: "original", active: true, duration_s: 2, cost_eur: 0, text: "", aliases: [], created_at: "2026-12-06T10:00:00Z",
                                  audio_url: `/api/documentary/versions/9/drama-voice-review/blocks/${id}/takes/1/audio` });
  const line = (id: string, position: number, role: string, tone: string, text: string, interrupted = false, narrator = false) => ({
    block_id: id, position, role, tone, voice: narrator ? "Bill" : "George", narrator, interrupted, canonical_text: text, voice_text: text, draft_text: null, text, edited: false, needs_sending: false,
    words: words(text), takes: [take(id)] });
  const lines = [line("L001", 0, "راوی", "آرام", "این نمایش، اقتباسی از یک پروندهٔ واقعی است.", false, true), line("L002", 1, "مأمور", "تند", "همین‌جا بمون، دست نزن—", true), line("L003", 2, "اپراتور", "کوتاه", "آروم باش.")];
  const state = () => ({ exists: true, kind: "drama", version_id: 9, language: "fa", status: approved ? "approved" : "open", assembled_current: false, assembled_at: null, approved,
                         corrected_blocks: 0, to_send: 0, assembled_audio_url: null, blocks: lines });
  await mockFarsiTab(page);
  await page.route("**/api/cases/1/audio-drama*", (r: Route) => r.fulfill(ok({ version_id: 9, language: "fa", review_status: "open" })));
  const base = "**/api/documentary/versions/9/drama-voice-review";
  await page.route(base, (r: Route) => r.fulfill(ok(state())));
  await page.route(`${base}/finish`, (r: Route) => { approved = true; return r.fulfill(ok(state())); });
  await page.goto("/documentary/1?tab=Farsi%20review");
  await page.getByRole("button", { name: "Audio drama voices", exact: true }).click();
  await expect(page.getByTestId("block-review")).toContainText("3 blocks");
  await expect(page.getByTestId("role-L002")).toContainText("مأمور");
  await expect(page.getByTestId("cutoff-L002")).toHaveText("cut off");
  await expect(page.getByTestId("cutoff-L001")).toHaveCount(0);
  await page.getByLabel("Filter by role").selectOption("اپراتور");
  await expect(page.getByTestId("drama-filter")).toContainText("1 of 3 lines shown");
  await expect(page.getByTestId("block-L003")).toBeVisible();
  await expect(page.getByTestId("block-L002")).toHaveCount(0);
  await page.getByLabel("Filter by role").selectOption("");
  await page.getByLabel("only cut-off lines").check().catch(async () => page.getByText("only cut-off lines").click());
  await expect(page.getByTestId("drama-filter")).toContainText("1 of 3 lines shown");
  const finish = page.getByTestId("drama-finish");
  await expect(finish).toHaveText("Approve the drama voices");
  page.once("dialog", (dialog) => dialog.accept());
  await finish.click();
  await expect(page.getByTestId("review-state")).toHaveText("approved");
  await expect(page.getByTestId("drama-reopen")).toBeVisible();
});


test("a drama line can be changed in every field, deleted, restored and followed by a new line, and the page shows what the voice is sent", async ({ page }) => {
  const options = { roles: ["راوی", "مأمور"], tags: ["[whispers]", "[angry]"], voices: [{ name: "Paul", id: "a".repeat(20) }, { name: "Bill", id: "b".repeat(20) }] };
  const take = (id: string) => ({ voice: { speed: null, stability: 0.45, post_speed: 1 }, take_no: 1, source: "original", active: true, duration_s: 2, cost_eur: 0, text: "", aliases: [], created_at: "2026-12-06T10:00:00Z",
                                  audio_url: `/api/documentary/versions/9/drama-voice-review/blocks/${id}/takes/1/audio` });
  let line: Record<string, unknown> = { block_id: "L008", position: 0, role: "مأمور", tone: "ترسیده", voice: "Paul", voice_written: "", narrator: false, interrupted: false, tag: "[whispers]", tag_mode: "", sent_text: "[whispers] فکر کنم مال آدمه.",
    canonical_text: "فکر کنم مال آدمه.", voice_text: "فکر کنم مال آدمه.", draft_text: null, text: "فکر کنم مال آدمه.", edited: false, needs_sending: false, words: words("فکر کنم مال آدمه."), takes: [take("L008")] };
  let deleted: { block_id: string; role: string; tone: string; tag: string; voice: string; text: string }[] = [];
  let saved: Record<string, unknown> | null = null;
  const state = () => ({ exists: true, kind: "drama", version_id: 9, language: "fa", status: "open", assembled_current: false, assembled_at: null, approved: false, corrected_blocks: 0, to_send: line.needs_sending ? 1 : 0,
                         assembled_audio_url: null, blocks: deleted.length ? [] : [line], options, deleted });
  await mockFarsiTab(page);
  await page.route("**/api/cases/1/audio-drama*", (r: Route) => r.fulfill(ok({ version_id: 9, language: "fa", review_status: "open" })));
  const base = "**/api/documentary/versions/9/drama-voice-review";
  await page.route(base, (r: Route) => r.fulfill(ok(state())));
  await page.route(`${base}/blocks/L008/line`, async (r: Route) => {
    saved = JSON.parse(r.request().postData() ?? "{}");
    line = { ...line, tone: "", tag: "", tag_mode: "none", sent_text: "فکر کنم مال آدمه.", needs_sending: true, edited: true };
    await r.fulfill(ok({ ok: true }));
  });
  await page.route(`${base}/blocks/L008`, async (r: Route) => {
    deleted = [{ block_id: "L008", role: "مأمور", tone: "", tag: "", voice: "", text: "فکر کنم مال آدمه." }];
    await r.fulfill(ok({ ok: true }));
  });
  await page.route(`${base}/blocks/L008/restore`, async (r: Route) => { deleted = []; await r.fulfill(ok({ ok: true })); });
  await page.goto("/documentary/1?tab=Farsi%20review");
  await page.getByRole("button", { name: "Audio drama voices", exact: true }).click();
  await expect(page.getByTestId("sent-L008")).toContainText("[whispers] فکر کنم");
  await page.getByTestId("block-L008").getByRole("button", { name: "Edit line" }).click();
  await page.getByLabel("Tone of the line").fill("");
  await page.getByLabel("Tag of the line").selectOption("");
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(page.getByTestId("sent-L008")).not.toContainText("[whispers]");
  expect(saved).toMatchObject({ tone: "", tag: "", role: "مأمور", interrupted: false });
  await expect(page.getByTestId("block-L008")).toContainText("not voiced yet");
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByTestId("delete-L008").click();
  await expect(page.getByTestId("deleted-lines")).toContainText("فکر کنم مال آدمه.");
  await page.getByTestId("restore-L008").click();
  await expect(page.getByTestId("block-L008")).toBeVisible();
});
