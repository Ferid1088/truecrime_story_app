"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiError, autopilot2Api, type Autopilot2Check, type Autopilot2Submit } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { PageHeader } from "@/components/page-header";

const VARIANT = { done: "success", running: "default", waiting: "warning", pending: "outline" } as const;

export function Autopilot2Page() {
  const config = useApi(() => autopilot2Api.config(), []);
  const cases = useApi(() => autopilot2Api.cases(), [], { keepPrevious: true });
  const [title, setTitle] = useState("");
  const [status, setStatus] = useState("SOLVED");
  const [location, setLocation] = useState("");
  const [date, setDate] = useState("");
  const [people, setPeople] = useState("");
  const [story, setStory] = useState("");
  const [sources, setSources] = useState("");
  const [minutes, setMinutes] = useState("");
  const [variant, setVariant] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checked, setChecked] = useState<Autopilot2Check | null>(null);

  const body = (): Autopilot2Submit => ({
    title, resolution_status: status, story, sources,
    location: location.trim() || null, incident_date: date.trim() || null,
    people: people.split(",").map((p) => p.trim()).filter(Boolean),
    film_max_minutes: minutes.trim() ? Number(minutes) : null, film_variant: variant ?? config.data?.default_film_variant ?? null, start: true,
  });

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try { await action(); } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); } finally { setBusy(false); }
  }

  const check = () => run(async () => setChecked(await autopilot2Api.check(body())));
  const start = () => run(async () => {
    await autopilot2Api.submit(body());
    setChecked(null);
    setStory("");
    setSources("");
    setTitle("");
    cases.refetch();
  });

  return (
    <div className="space-y-6">
      <PageHeader title="Autopilot2" description="Your English final story is trusted as it is: no research, story writing or fact check. The app searches pictures and videos (in your links and by itself), shows them to you for review, then writes the spoken text and continues as the Autopilot does." />
      <Card>
        <CardHeader><CardTitle>New case from your story</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <div className="grid gap-3 md:grid-cols-2">
            <label className="space-y-1">Case title (for example &quot;Murder of Jane Doe&quot;)
              <Input value={title} onChange={(e) => setTitle(e.target.value)} data-testid="ap2-title" /></label>
            <label className="space-y-1">Resolution
              <select className="flex h-9 w-full rounded-md border border-border bg-transparent px-3 text-sm" value={status} onChange={(e) => setStatus(e.target.value)} data-testid="ap2-status">
                {(config.data?.resolution_statuses ?? ["SOLVED", "UNSOLVED"]).map((s) => <option key={s} value={s}>{s}</option>)}
              </select></label>
            <label className="space-y-1">Location (optional)<Input value={location} onChange={(e) => setLocation(e.target.value)} /></label>
            <label className="space-y-1">Incident date (optional)<Input value={date} onChange={(e) => setDate(e.target.value)} placeholder="YYYY-MM-DD" /></label>
            <label className="space-y-1">People (optional, comma separated)<Input value={people} onChange={(e) => setPeople(e.target.value)} /></label>
            <label className="space-y-1">Longest film in minutes (optional, default {config.data?.default_film_max_minutes ?? "from config"})
              <Input value={minutes} onChange={(e) => setMinutes(e.target.value)} inputMode="decimal" /></label>
            <fieldset className="space-y-1 md:col-span-2" data-testid="ap2-variant">Film variant
              {(config.data?.film_variants ?? []).map((v) => (
                <label key={v.key} className="flex items-start gap-2">
                  <input type="radio" name="film-variant" value={v.key} checked={(variant ?? config.data?.default_film_variant) === v.key} onChange={() => setVariant(v.key)} />
                  <span><strong>{v.label}</strong>: {v.description}</span>
                </label>
              ))}
            </fieldset>
          </div>
          <label className="block space-y-1">English final story (paste; at least {config.data?.min_words ?? 1000} words)
            <Textarea className="min-h-96" value={story} onChange={(e) => setStory(e.target.value)} data-testid="ap2-story" /></label>
          <label className="block space-y-1">Sources for pictures and videos (optional, one link per line; optionally &quot;photo | link&quot;, categories: {(config.data?.source_categories ?? []).join(", ")})
            <Textarea className="min-h-28" value={sources} onChange={(e) => setSources(e.target.value)} data-testid="ap2-sources" /></label>
          {error && <p className="text-destructive" role="alert" data-testid="ap2-error">{error}</p>}
          {checked && (
            <div className="rounded border border-border p-2" data-testid="ap2-check">
              Story: {checked.story.words} words, {checked.story.paragraphs} paragraphs, about {checked.story.minutes_speech_only} minutes of speech. {checked.sources.length} source link(s) read.
              {checked.story.discouraged_words.length > 0 && (
                <p className="text-warning">Discouraged words in the story (reported, never changed): {checked.story.discouraged_words.join(", ")}</p>
              )}
            </div>
          )}
          <div className="flex gap-2">
            <Button variant="outline" onClick={check} loading={busy} disabled={busy || !story.trim()}>Check</Button>
            <Button onClick={start} loading={busy} disabled={busy || !title.trim() || !story.trim()} data-testid="ap2-start">Start</Button>
          </div>
        </CardContent>
      </Card>

      <div className="space-y-3">
        <h2 className="text-lg font-medium">Autopilot2 cases</h2>
        {cases.data && cases.data.cases.length === 0 && <p className="text-sm text-muted-foreground">No case yet.</p>}
        {cases.data?.cases.map((c) => (
          <Card key={c.case.id}>
            <CardContent className="space-y-2 pt-4 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{c.case.title} <Badge variant="outline">{c.case.resolution_status}</Badge></span>
                <span className="flex gap-3">
                  <Link className="underline" href={c.links.pictures_review}>Picture review</Link>
                  <Link className="underline" href={c.links.title_review}>Title review</Link>
                  <Link className="underline" href={c.links.case}>Case</Link>
                </span>
              </div>
              {c.run?.needs_you.filter((n) => n.blocking).map((n) => <p key={n.message} className="text-warning">Needs you: {n.message}</p>)}
              <ul className="space-y-1">
                {c.phases.map((p) => (
                  <li key={p.key} className="flex flex-wrap items-center gap-2">
                    <Badge variant={VARIANT[p.status]}>{p.status}</Badge><span>{p.label}</span>
                    {p.detail && <span className="text-xs text-muted-foreground">{p.detail}</span>}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
