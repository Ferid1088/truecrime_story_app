"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Search, Wand2 } from "lucide-react";
import { apiFileUrl, titleReviewApi, textReviewApi, type TitleCover, type TitlePhoto, type TitleReview, type TitleReviewState, type TextReviewItem } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { InlineAlert } from "@/components/documentary/shared";
import { PhotoPicker } from "./photo-picker";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const STATE: Record<TitleReviewState, { label: string; variant: "success" | "warning" | "default" }> = {
  approved: { label: "Approved", variant: "success" },
  changed: { label: "Changed after approval", variant: "warning" },
  waiting: { label: "Waiting for review", variant: "default" },
};

/** The title review: the last cases on the left, one case's English film title, cover texts and Short texts on the right. After the owner approves, every other language is written from his English texts. */
export function TitleReviewPage() {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query), 250);
    return () => clearTimeout(timer);
  }, [query]);
  const [tick, setTick] = useState(0);
  const { data: list, error: listError } = useApi(() => titleReviewApi.cases(search), [search, tick], { keepPrevious: true });
  const [picked, setPicked] = useState<number | null>(null);
  const cases = list?.cases ?? [];
  const selected = picked ?? cases[0]?.id ?? null;
  const saves = useRef(new Map<string, () => Promise<boolean>>());
  const registerSave = useCallback((id: string, flush: (() => Promise<boolean>) | null) => {
    if (flush) saves.current.set(id, flush); else saves.current.delete(id);
  }, []);
  const flushSaves = useCallback(async () => (await Promise.all([...saves.current.values()].map((flush) => flush()))).every(Boolean), []);
  const pickCase = async (id: number) => {
    if (id === selected) return;
    if (await flushSaves()) setPicked(id);
  };
  return (
    <div data-testid="title-review">
      <PageHeader title="Title Review" description="Review the English titles, cover texts and photographs of a case. Every other language writes its own titles and cover texts from the English ones only after you approve them." />
      <div className="grid gap-5 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <nav aria-label="Cases" className="space-y-2 lg:sticky lg:top-4 lg:self-start">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="Search cases"
              placeholder="Search a case name"
              value={query}
              onChange={(e) => { if (picked === null && selected !== null) setPicked(selected); setQuery(e.target.value); }}
              className="h-8 w-full rounded-md border border-border bg-transparent pl-8 pr-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
            />
          </div>
          <p className="px-1 text-[11px] uppercase tracking-wide text-muted-foreground">{search.trim() ? "Search results" : "Last five and pinned cases"}</p>
          {listError && !list && <InlineAlert tone="error">{listError}</InlineAlert>}
          {!list && !listError && <Skeleton className="h-40 w-full" />}
          {list && cases.length === 0 && <p className="px-1 text-sm text-muted-foreground">No case with English texts{search.trim() ? " matches" : " yet"}.</p>}
          <ul className="space-y-1.5">
            {cases.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  onClick={() => void pickCase(c.id)}
                  aria-current={selected === c.id}
                  className={cn("w-full cursor-pointer rounded-md border px-3 py-2 text-left text-sm transition-colors hover:bg-muted", selected === c.id ? "border-primary bg-muted" : "border-border")}
                >
                  <span className="block font-medium leading-snug">{c.title}</span>
                  <span className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                    <span>Case {c.id}</span>
                    <Badge variant={STATE[c.review].variant}>{STATE[c.review].label}</Badge>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </nav>
        <main>{selected === null ? <p className="text-sm text-muted-foreground">Select a case on the left.</p> : <CasePanel key={selected} caseId={selected} onChanged={() => setTick((t) => t + 1)} registerSave={registerSave} flushSaves={flushSaves} />}</main>
      </div>
    </div>
  );
}

function CasePanel({ caseId, onChanged, registerSave, flushSaves }: { caseId: number; onChanged: () => void; registerSave: (id: string, flush: (() => Promise<boolean>) | null) => void; flushSaves: () => Promise<boolean> }) {
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const { data, error, refetch } = useApi(() => titleReviewApi.review(caseId), [caseId, tick], { keepPrevious: true });
  const running = data?.propagation.state === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setTick((t) => t + 1), 4000);
    return () => clearInterval(timer);
  }, [running]);
  const reload = () => { setTick((t) => t + 1); onChanged(); };
  const act = async (work: () => Promise<string>) => {
    setBusy(true); setNote(null);
    try { setNote({ tone: "ok", text: await work() }); } catch (e) { setNote({ tone: "bad", text: message(e) }); } finally { setBusy(false); reload(); }
  };
  if (error && !data) return <InlineAlert tone="error">{error} <button className="underline" onClick={refetch}>Retry</button></InlineAlert>;
  if (!data) return <Skeleton className="h-96 w-full" />;
  const missing = data.covers.flatMap((c) => [c.title, c.cover_text]).filter((i): i is TextReviewItem => i !== null && i.theme !== "ok");
  const enforce = () => act(async () => {
    if (!await flushSaves()) throw new Error("Save the current draft before checking and rewriting.");
    const r = await textReviewApi.enforce(caseId, data.language);
    return `Checked ${r.judged} texts: ${r.refused} refused, ${r.rewritten.length} rewritten${r.failed.length ? `, still failing: ${r.failed.join(", ")}` : ""}.`;
  });
  const approve = () => act(async () => {
    if (!await flushSaves()) throw new Error("Save the current draft before approving.");
    const r = await titleReviewApi.approve(caseId);
    return `Approved. ${r.covers ? `${r.covers.made} English covers made${r.covers.skipped.length ? `, ${r.covers.skipped.length} skipped` : ""}.` : "The English covers wait for photographs."} The other languages are being written from your texts.`;
  });
  const choosePhoto = (cover: TitleCover, assetId: number | null) => act(async () => {
    const next = Object.fromEntries(data.covers.filter((c) => c.photo_asset_id !== null && c.key !== cover.key).map((c) => [c.key, c.photo_asset_id as number]));
    if (assetId !== null) next[cover.key] = assetId;
    await titleReviewApi.photos(caseId, next);
    return `${cover.label}: photograph ${assetId === null ? "removed" : "chosen"}.`;
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold leading-snug">{data.case.title}</h2>
          <p className="mt-0.5 flex items-center gap-2 text-sm text-muted-foreground">
            Case {data.case.id} · {data.case.status}
            <Badge variant={STATE[data.review].variant}>{STATE[data.review].label}</Badge>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={() => void enforce()} disabled={busy} title="Judge every text against the theme rule and write the refused ones again"><Wand2 /> Check and rewrite</Button>
          <Button onClick={() => void approve()} disabled={busy || missing.length > 0 || data.review === "approved"} title={missing.length ? "Every text must pass the theme rule first" : undefined}><Check /> Approved</Button>
        </div>
      </div>
      {note && <InlineAlert tone={note.tone === "ok" ? "warning" : "error"}>{note.text}</InlineAlert>}
      {missing.length > 0 && <InlineAlert tone="warning">Not ready to approve: {missing.map((i) => i.label).join(", ")} {missing.length === 1 ? "is" : "are"} empty, refused or not checked. Write it yourself or press “Check and rewrite”.</InlineAlert>}
      <div className="space-y-4">
        {data.covers.map((cover) => (
          <CoverCard key={`${caseId}:${cover.key}`} caseId={caseId} language={data.language} cover={cover} photos={data.photos} busy={busy} onPhoto={(id) => void choosePhoto(cover, id)} onSaved={(text) => { setNote({ tone: "ok", text }); reload(); }} onFailed={(text) => setNote({ tone: "bad", text })} registerSave={registerSave} />
        ))}
      </div>
      <PropagationCard propagation={data.propagation} />
    </div>
  );
}

function CoverCard({ caseId, language, cover, photos, busy, onPhoto, onSaved, onFailed, registerSave }: { caseId: number; language: string; cover: TitleCover; photos: TitlePhoto[]; busy: boolean; onPhoto: (id: number | null) => void; onSaved: (text: string) => void; onFailed: (text: string) => void; registerSave: (id: string, flush: (() => Promise<boolean>) | null) => void }) {
  const photo = photos.find((p) => p.asset_id === cover.photo_asset_id) ?? null;
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
        <CardTitle className="text-sm">{cover.label}</CardTitle>
        <PhotoPicker label={cover.label} photos={photos} value={cover.photo_asset_id} disabled={busy} onChange={onPhoto} />
      </CardHeader>
      <CardContent className="grid gap-4 md:grid-cols-[minmax(0,1fr)_9rem]">
        <div className="space-y-3">
          <TextField caseId={caseId} language={language} item={cover.title} label={cover.key === "long" ? "Film title" : "Short title"} onSaved={onSaved} onFailed={onFailed} registerSave={registerSave} />
          <TextField caseId={caseId} language={language} item={cover.cover_text} label="Cover text" onSaved={onSaved} onFailed={onFailed} registerSave={registerSave} />
        </div>
        <div className="flex items-start justify-center">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {photo ? <img src={apiFileUrl(photo.image_url)} alt={`Photograph ${photo.code} of ${photo.person}`} className="max-h-44 rounded-md border border-border object-cover" /> : <div className="flex h-32 w-full items-center justify-center rounded-md border border-dashed border-border text-xs text-muted-foreground">No photograph chosen</div>}
        </div>
      </CardContent>
    </Card>
  );
}

/** Save edits while typing and flush the last change before another case opens. */
function TextField({ caseId, language, item, label, onSaved, onFailed, registerSave }: { caseId: number; language: string; item: TextReviewItem | null; label: string; onSaved: (text: string) => void; onFailed: (text: string) => void; registerSave: (id: string, flush: (() => Promise<boolean>) | null) => void }) {
  const [value, setValue] = useState(item?.text ?? "");
  const [saveState, setSaveState] = useState<"editing" | "saving" | "saved" | "failed" | null>(null);
  const latest = useRef(value);
  const saved = useRef(item?.text ?? "");
  const queue = useRef<Promise<boolean>>(Promise.resolve(true));
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fieldId = `${caseId}:${item?.kind}:${item?.key}`;
  useEffect(() => {
    if (item && latest.current === saved.current) {
      latest.current = item.text;
      saved.current = item.text;
      // The server can update this text after a rewrite; preserve any newer local draft.
      setValue(item.text);
    }
  }, [item]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (latest.current !== saved.current) { event.preventDefault(); event.returnValue = ""; }
    };
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); if (timer.current) clearTimeout(timer.current); };
  }, []);
  const save = (next = latest.current): Promise<boolean> => {
    if (timer.current) clearTimeout(timer.current);
    const work = queue.current.then(async () => {
      if (next === saved.current) return true;
      if (!next.trim()) { setSaveState("failed"); onFailed(`${label}: enter text before switching cases.`); return false; }
      setSaveState("saving");
      try {
        await textReviewApi.edit(caseId, language, item!.kind, item!.key, next, item!.kind === "film_title");
        saved.current = next;
        if (latest.current === next) setSaveState("saved");
        onSaved(`${label} saved. Review warnings do not remove your draft.`);
        return true;
      } catch (e) {
        setSaveState("failed");
        onFailed(`${label}: ${message(e)}`);
        return false;
      }
    });
    queue.current = work;
    return work;
  };
  useEffect(() => {
    if (!item) return;
    registerSave(fieldId, () => save());
    return () => registerSave(fieldId, null);
  });
  if (item === null) return <p className="text-sm text-muted-foreground">{label}: there is no text for this place yet.</p>;
  const change = (next: string) => {
    latest.current = next;
    setValue(next);
    setSaveState("editing");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { void save(next); }, 600);
  };
  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2 text-xs font-medium">
        <span>{label}</span>
        {item.theme === "ok" ? <Badge variant="success">On theme</Badge> : <Badge variant="warning">{item.theme === "refused" ? "Refused" : item.theme === "empty" ? "Empty" : "Not checked"}</Badge>}
      </div>
      <Textarea lang={language} rows={2} value={value} onChange={(e) => change(e.target.value)} onBlur={() => void save()} className="text-base leading-relaxed" aria-label={label} />
      {saveState && <p className="mt-1 text-xs text-muted-foreground" role="status">{saveState === "editing" ? "Editing…" : saveState === "saving" ? "Saving…" : saveState === "saved" ? "Saved" : "Save failed. Your text remains here."}</p>}
      {item.proposed && item.proposed !== value && (
        <p className="mt-1 text-xs text-muted-foreground">
          Suggested: <span lang={language} className="text-foreground">{item.proposed}</span>{" "}
          <button type="button" className="underline" onClick={() => { const proposed = item.proposed ?? ""; latest.current = proposed; setValue(proposed); void save(proposed); }}>Use this</button>
        </p>
      )}
      {item.theme !== "ok" && item.withheld && <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">Withheld: {item.withheld}</p>}
    </div>
  );
}

function PropagationCard({ propagation }: { propagation: TitleReview["propagation"] }) {
  if (propagation.state === "idle") return null;
  const states: Record<string, string> = { running: "Writing the other languages from your English texts…", done: "The other languages are written.", done_with_errors: "The other languages are written, with some problems." };
  return (
    <Card>
      <CardHeader className="space-y-0"><CardTitle className="text-sm">{states[propagation.state] ?? propagation.state}</CardTitle></CardHeader>
      <CardContent className="space-y-2 text-sm">
        {propagation.languages && <p className="text-muted-foreground">Done {propagation.done?.length ?? 0} of {propagation.languages.length}: {(propagation.done ?? []).map((l) => `${l.toUpperCase()} (${propagation.written?.[l] ?? 0})`).join(", ") || "none yet"}</p>}
        {(propagation.locked ?? []).length > 0 && (
          <div>
            <p className="font-medium">Film titles proposed (the published title is locked):</p>
            <ul className="list-disc pl-5 text-muted-foreground">{propagation.locked!.map((t, i) => <li key={i}>{t.language.toUpperCase()}: {t.proposed}</li>)}</ul>
          </div>
        )}
        {(propagation.refused ?? []).length > 0 && (
          <div>
            <p className="font-medium">Refused by the theme rule:</p>
            <ul className="list-disc pl-5 text-muted-foreground">{propagation.refused!.map((t, i) => <li key={i}>{t.language.toUpperCase()} {t.text}: {t.why}</li>)}</ul>
          </div>
        )}
        {(propagation.failed ?? []).length > 0 && (
          <div>
            <p className="font-medium text-rose-700 dark:text-rose-400">Problems:</p>
            <ul className="list-disc pl-5 text-muted-foreground">{propagation.failed!.map((t, i) => <li key={i}>{t.language.toUpperCase()}{t.text ? ` ${t.text}` : ""}: {t.why}</li>)}</ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
