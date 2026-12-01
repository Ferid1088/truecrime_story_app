"use client";

import { useEffect, useState } from "react";
import { Check, Search, Wand2 } from "lucide-react";
import { apiFileUrl, persianReviewApi, textReviewApi, type PersianCover, type PersianPhoto, type PersianReview, type PersianReviewState, type TextReviewItem } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { InlineAlert } from "@/components/documentary/shared";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const TITLE_LOCKED = "explicit title revision";

const STATE: Record<PersianReviewState, { label: string; variant: "success" | "warning" | "default" }> = {
  approved: { label: "Approved", variant: "success" },
  changed: { label: "Changed after approval", variant: "warning" },
  waiting: { label: "Waiting for review", variant: "default" },
};

/** The Persian review: the last cases on the left, one case's Persian film title, cover texts and Short texts on the right. After the owner approves, every other language is written from his Persian texts. */
export function PersianReviewPage() {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query), 250);
    return () => clearTimeout(timer);
  }, [query]);
  const [tick, setTick] = useState(0);
  const { data: list, error: listError } = useApi(() => persianReviewApi.cases(search), [search, tick], { keepPrevious: true });
  const [picked, setPicked] = useState<number | null>(null);
  const cases = list?.cases ?? [];
  const selected = picked ?? cases[0]?.id ?? null;
  return (
    <div data-testid="persian-review">
      <PageHeader title="Persian Review" description="Review the Persian titles, cover texts and photographs of a case. When you approve, every other language is written from your Persian texts." />
      <div className="grid gap-5 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <nav aria-label="Cases" className="space-y-2 lg:sticky lg:top-4 lg:self-start">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="Search cases"
              placeholder="Search a case name"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="h-8 w-full rounded-md border border-border bg-transparent pl-8 pr-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
            />
          </div>
          <p className="px-1 text-[11px] uppercase tracking-wide text-muted-foreground">{search.trim() ? "Search results" : "Last five cases"}</p>
          {listError && !list && <InlineAlert tone="error">{listError}</InlineAlert>}
          {!list && !listError && <Skeleton className="h-40 w-full" />}
          {list && cases.length === 0 && <p className="px-1 text-sm text-muted-foreground">No case with Persian texts{search.trim() ? " matches" : " yet"}.</p>}
          <ul className="space-y-1.5">
            {cases.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  onClick={() => setPicked(c.id)}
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
        <main>{selected === null ? <p className="text-sm text-muted-foreground">Select a case on the left.</p> : <CasePanel key={selected} caseId={selected} onChanged={() => setTick((t) => t + 1)} />}</main>
      </div>
    </div>
  );
}

function CasePanel({ caseId, onChanged }: { caseId: number; onChanged: () => void }) {
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const { data, error, refetch } = useApi(() => persianReviewApi.review(caseId), [caseId, tick], { keepPrevious: true });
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
    const r = await textReviewApi.enforce(caseId, "fa");
    return `Checked ${r.judged} texts: ${r.refused} refused, ${r.rewritten.length} rewritten${r.failed.length ? `, still failing: ${r.failed.join(", ")}` : ""}.`;
  });
  const approve = () => act(async () => {
    const r = await persianReviewApi.approve(caseId);
    return `Approved. ${r.covers ? `${r.covers.made} Persian covers made${r.covers.skipped.length ? `, ${r.covers.skipped.length} skipped` : ""}.` : "The Persian covers wait for photographs."} The other languages are being written from your texts.`;
  });
  const choosePhoto = (cover: PersianCover, assetId: number | null) => act(async () => {
    const next = Object.fromEntries(data.covers.filter((c) => c.photo_asset_id !== null && c.key !== cover.key).map((c) => [c.key, c.photo_asset_id as number]));
    if (assetId !== null) next[cover.key] = assetId;
    await persianReviewApi.photos(caseId, next);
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
          <CoverCard key={`${caseId}:${cover.key}`} caseId={caseId} cover={cover} photos={data.photos} busy={busy} onPhoto={(id) => void choosePhoto(cover, id)} onSaved={(text) => { setNote({ tone: "ok", text }); reload(); }} onFailed={(text) => setNote({ tone: "bad", text })} />
        ))}
      </div>
      <PropagationCard propagation={data.propagation} />
    </div>
  );
}

function CoverCard({ caseId, cover, photos, busy, onPhoto, onSaved, onFailed }: { caseId: number; cover: PersianCover; photos: PersianPhoto[]; busy: boolean; onPhoto: (id: number | null) => void; onSaved: (text: string) => void; onFailed: (text: string) => void }) {
  const photo = photos.find((p) => p.asset_id === cover.photo_asset_id) ?? null;
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
        <CardTitle className="text-sm">{cover.label}</CardTitle>
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          Photograph
          <div className="w-56">
            <Select aria-label={`${cover.label} photograph`} value={cover.photo_asset_id ?? ""} disabled={busy} onChange={(e) => onPhoto(e.target.value === "" ? null : Number(e.target.value))}>
              <option value="">No photograph</option>
              {photos.map((p) => <option key={p.asset_id} value={p.asset_id}>{p.person} · {p.code} · {p.width}×{p.height}{p.face_ok ? "" : " · face rule not met"}</option>)}
            </Select>
          </div>
        </label>
      </CardHeader>
      <CardContent className="grid gap-4 md:grid-cols-[minmax(0,1fr)_9rem]">
        <div className="space-y-3">
          <TextField caseId={caseId} item={cover.title} label={cover.key === "long" ? "Film title" : "Short title"} onSaved={onSaved} onFailed={onFailed} />
          <TextField caseId={caseId} item={cover.cover_text} label="Cover text" onSaved={onSaved} onFailed={onFailed} />
        </div>
        <div className="flex items-start justify-center">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {photo ? <img src={apiFileUrl(photo.image_url)} alt={`Photograph ${photo.code} of ${photo.person}`} className="max-h-44 rounded-md border border-border object-cover" /> : <div className="flex h-32 w-full items-center justify-center rounded-md border border-dashed border-border text-xs text-muted-foreground">No photograph chosen</div>}
        </div>
      </CardContent>
    </Card>
  );
}

/** One Persian text: saved on the server when the owner leaves the box. A refused or empty text shows why it is withheld. */
function TextField({ caseId, item, label, onSaved, onFailed }: { caseId: number; item: TextReviewItem | null; label: string; onSaved: (text: string) => void; onFailed: (text: string) => void }) {
  const [value, setValue] = useState(item?.text ?? "");
  const [locked, setLocked] = useState(false);
  if (item === null) return <p className="text-sm text-muted-foreground">{label}: there is no text for this place yet.</p>;
  const save = async (revise: boolean, text = value) => {
    if (text.trim() === "" || text === item.text) return;
    try {
      await textReviewApi.edit(caseId, "fa", item.kind, item.key, text, revise);
      setLocked(false);
      onSaved(`${label} saved.`);
    } catch (e) {
      const text = message(e);
      if (text.includes(TITLE_LOCKED)) setLocked(true); else onFailed(`${label}: ${text}`);
    }
  };
  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2 text-xs font-medium">
        <span>{label}</span>
        {item.theme === "ok" ? <Badge variant="success">On theme</Badge> : <Badge variant="warning">{item.theme === "refused" ? "Refused" : item.theme === "empty" ? "Empty" : "Not checked"}</Badge>}
      </div>
      <Textarea dir="rtl" lang="fa" rows={2} value={value} onChange={(e) => setValue(e.target.value)} onBlur={() => void save(false)} className="text-right text-base leading-relaxed" aria-label={label} />
      {item.proposed && item.proposed !== value && (
        <p className="mt-1 text-xs text-muted-foreground">
          Suggested: <span dir="rtl" lang="fa" className="text-foreground">{item.proposed}</span>{" "}
          <button type="button" className="underline" onClick={() => { setValue(item.proposed ?? ""); void save(false, item.proposed ?? ""); }}>Use this</button>
        </p>
      )}
      {item.theme !== "ok" && item.withheld && <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">Withheld: {item.withheld}</p>}
      {locked && (
        <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
          This film is already published, so its title changes only through an explicit revision.{" "}
          <button type="button" className="underline" onClick={() => void save(true)}>Revise the published title</button>
        </p>
      )}
    </div>
  );
}

function PropagationCard({ propagation }: { propagation: PersianReview["propagation"] }) {
  if (propagation.state === "idle") return null;
  const states: Record<string, string> = { running: "Writing the other languages from your Persian texts…", done: "The other languages are written.", done_with_errors: "The other languages are written, with some problems." };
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
