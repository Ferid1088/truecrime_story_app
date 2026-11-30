"use client";

import { useState } from "react";
import { api, apiFileUrl, type ShortVoiceWaiting } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState } from "@/components/state";
import { Skeleton } from "@/components/ui/skeleton";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** The Shorts of the language that are written and voiced and wait for the owner: correct the words, listen, then approve the voice (the Short is filmed) or have it written and voiced again. */
export function ShortVoiceApproval({ caseId, language, refreshKey }: { caseId: number; language: string; refreshKey: number }) {
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, { hook?: string; body?: string }>>({});
  const { data, error, refetch } = useApi(() => api.shortVoicesWaiting(caseId, language), [caseId, language, refreshKey, tick], { keepPrevious: true });
  const act = async (work: () => Promise<string>) => {
    setBusy(true); setNote(null);
    try { setNote(await work()); } catch (e) { setNote(`Not saved: ${message(e)}`); } finally { setBusy(false); setTick((t) => t + 1); }
  };
  const decide = (item: ShortVoiceWaiting, decision: "approve" | "rewrite") => act(async () => {
    await api.decideShortVoice(caseId, item.queue_id, decision);
    return decision === "approve" ? `Short ${item.clip_key} is filmed with this voice.` : `Short ${item.clip_key} is written and voiced again.`;
  });
  const saveWords = (item: ShortVoiceWaiting, hook: string, body: string) => act(async () => {
    await api.editShortWords(caseId, item.queue_id, { hook, body });
    setDrafts(({ [String(item.queue_id)]: _gone, ...rest }) => rest);
    return `Short ${item.clip_key}: your words are voiced exactly as written; the new voice waits for you here.`;
  });
  if (error && !data) return <ErrorState message={error} onRetry={refetch} />;
  if (!data) return <Skeleton className="h-40 w-full" />;
  return (
    <div className="space-y-3" data-testid="short-voice-approval">
      <p className="text-sm text-muted-foreground">A Short of this language is filmed only after you have approved its voice here. Correct the words if you want: they are voiced exactly as you write them (the invitation at the end is the channel&apos;s own).</p>
      {note && <p className="text-sm text-emerald-600 dark:text-emerald-400" role="status">{note}</p>}
      {data.length === 0 && <EmptyState title="No Short voice waits for you" description="A new Short appears here as soon as it is written and voiced." />}
      {data.map((item) => {
        const draft = drafts[String(item.queue_id)] ?? {};
        const hook = draft.hook ?? item.hook, body = draft.body ?? item.body;
        const changed = hook !== item.hook || body !== item.body;
        const set = (part: "hook" | "body", value: string) => setDrafts({ ...drafts, [String(item.queue_id)]: { ...draft, [part]: value } });
        return (
          <div key={item.queue_id} className="space-y-2 rounded border border-border p-3" data-testid={`short-voice-${item.clip_key}`}>
            <p className="text-sm font-medium">Short {item.clip_key}{item.seconds != null ? ` · ${item.seconds.toFixed(1)} s` : ""}</p>
            {item.error && <p className="rounded border border-amber-500/50 bg-amber-500/10 p-2 text-xs text-amber-700 dark:text-amber-300">Your words could not be voiced: {item.error}</p>}
            <label className="text-xs font-medium text-muted-foreground" htmlFor={`hook-${item.queue_id}`}>Hook</label>
            <textarea id={`hook-${item.queue_id}`} dir="rtl" rows={2} value={hook} onChange={(e) => set("hook", e.target.value)} className="min-h-10 w-full rounded border border-border bg-background p-2 text-sm" />
            <label className="text-xs font-medium text-muted-foreground" htmlFor={`body-${item.queue_id}`}>Body</label>
            <textarea id={`body-${item.queue_id}`} dir="rtl" rows={4} value={body} onChange={(e) => set("body", e.target.value)} className="min-h-10 w-full rounded border border-border bg-background p-2 text-sm" />
            <p dir="rtl" className="text-xs text-muted-foreground">{item.cta}</p>
            {item.audio && <audio controls preload="none" src={`${apiFileUrl(item.audio)}?v=${item.seconds ?? 0}`} className="w-full max-w-xl" />}
            <div className="flex flex-wrap gap-2">
              <Button type="button" size="sm" disabled={busy || !changed || !hook.trim() || !body.trim()} onClick={() => void saveWords(item, hook, body)}>Save my words and voice them</Button>
              {item.audio && <Button type="button" size="sm" disabled={busy || changed} onClick={() => void decide(item, "approve")}>Approve this voice: film the Short</Button>}
              {item.audio && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void decide(item, "rewrite")}>Write and voice it again</Button>}
            </div>
          </div>
        );
      })}
    </div>
  );
}
