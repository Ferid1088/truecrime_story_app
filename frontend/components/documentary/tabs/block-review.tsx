"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import { api, apiFileUrl } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { BlockReviewBlock, BlockReviewOverview, BlockReviewTake } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/state";
import { BlockCard } from "./block-card";
import { DeletedLines } from "./drama-line-tools";
import { reviewCalls, type ReviewKind } from "./block-calls";
import { ReplaceInBlocks } from "./block-replace";

const apiBase = (url: string) => apiFileUrl(url);

/** The hand review of a voiced narration: the blocks one after the other with their text and voice, played in a row from the first block (pause any time),
 *  corrected block by block (yellow block, red words), voiced again, ticked, assembled, approved. */
export function BlockReview({ versionId, kind = "narration" }: { versionId: number; kind?: ReviewKind }) {
  const calls = reviewCalls(kind);
  const host = kind !== "narration";          // the host's and the opening's reviews have nothing to assemble or approve
  const what = kind === "opening" ? "opening" : kind === "clips" ? "clips" : kind === "drama" ? "drama voices" : "host voice";
  const finishable = kind === "clips" || kind === "opening" || kind === "host" || kind === "drama";          // these reviews end with the owner's word: the clips' "I'm finished", the opening's and the host's "approved"
  const state = useApi(() => calls.get(versionId), [versionId, kind]);
  const [local, setReview] = useState<BlockReviewOverview | null>(null);          // what the person changed here; before that, what the server sent
  const review = local ?? (state.data?.exists ? state.data : null);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [index, setIndex] = useState<number | null>(null);
  const [paused, setPaused] = useState(true);
  const [takePlaying, setTakePlaying] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement>(null);

  const [role, setRole] = useState("");          // the drama's filter: one role only, or only the lines the next voice cuts off
  const [cutOffOnly, setCutOffOnly] = useState(false);
  const roles = useMemo(() => [...new Set((review?.blocks ?? []).map((b) => b.role).filter((r): r is string => !!r))], [review]);
  const blocks = useMemo(() => (review?.blocks ?? []).filter((b) => (!role || b.role === role) && (!cutOffOnly || b.interrupted)), [review, role, cutOffOnly]);
  const activeUrl = (b: BlockReviewBlock) => b.takes.find((t) => t.active)?.audio_url;

  const play = useCallback((i: number) => {
    const el = audio.current;
    const url = blocks[i] && activeUrl(blocks[i]);
    if (!el || !url) return;
    setTakePlaying(null);
    setIndex(i);
    el.src = apiBase(url);
    void el.play();
    setPaused(false);
    document.getElementById(`block-${blocks[i].block_id}`)?.scrollIntoView({ block: "nearest" });
  }, [blocks]);

  function playTake(t: BlockReviewTake, blockId: string) {
    const el = audio.current;
    if (!el) return;
    const id = `${blockId}:${t.take_no}`;
    if (takePlaying === id && !el.paused) { el.pause(); setTakePlaying(null); return; }
    setIndex(null);
    setTakePlaying(id);
    el.src = apiBase(t.audio_url);
    void el.play();
    setPaused(false);
  }

  function toggle() {
    const el = audio.current;
    if (!el) return;
    if (index === null) { play(0); return; }
    if (el.paused) { void el.play(); setPaused(false); } else { el.pause(); setPaused(true); }
  }

  function onEnded() {
    if (index !== null && index + 1 < blocks.length) play(index + 1);
    else { setIndex(null); setPaused(true); setTakePlaying(null); }
  }

  async function reload() {          // a drama's lines were changed, taken out, put back or added: the order and the ids come from the server
    setReview((await calls.get(versionId)) as BlockReviewOverview);
  }

  const replace = (b: BlockReviewBlock) => {
    if (!review) return;
    const all = review.blocks.map((x) => (x.block_id === b.block_id ? b : x));
    setReview({ ...review, blocks: all, approved: review.approved && !host, assembled_current: false, to_send: all.filter((x) => x.needs_sending).length, corrected_blocks: all.filter((x) => x.edited).length });
  };

  async function act<T extends BlockReviewOverview>(name: string, job: () => Promise<T>, done: (r: T) => string) {
    setBusy(name);
    setError(null);
    setNote(null);
    try {
      const r = await job();
      setReview(r);
      setNote(done(r));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  const header = useMemo(() => {
    if (!review) return null;
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={finishable ? (review.approved ? "success" : "warning") : host ? "outline" : review.approved ? "success" : "warning"} data-testid="review-state">{finishable ? (review.approved ? (kind === "clips" ? "finished" : "approved") : "in review") : host ? what : review.approved ? "approved" : review.assembled_current ? "assembled — not approved" : "in review"}</Badge>
        <span className="text-xs text-muted-foreground">{blocks.length} blocks · {review.corrected_blocks} corrected · {review.to_send} to send</span>
      </div>
    );
  }, [review, blocks.length, host, kind, what, finishable]);

  if (state.error) return <ErrorState message={state.error} onRetry={state.refetch} />;
  if (!state.data) return <Skeleton className="h-40 w-full" />;
  if (!review) {
    const can = !state.data.exists && state.data.can_open;
    return (
      <EmptyState
        title={host ? `No ${what} review yet` : "No voice review yet"}
        description={can ? (host ? `The ${what === "opening" ? "opening block has" : what === "clips" ? "clips have" : "host has"} a voice. Open the review to listen to each ${what === "opening" ? "part (the hook and the text after it)" : what === "clips" ? "part of each clip (hook, context, detail, reaction, invitation)" : "appearance"} and correct it by hand. Nothing is voiced or paid by opening it.` : "The narration is made. Open the review to listen to its blocks and correct them by hand. Nothing is voiced or paid by opening it.") : (kind === "clips" ? "The clips are not voiced yet." : host ? `This version has no ${what} yet.` : "The narration of this version is not made yet.")}
        action={can ? <Button onClick={() => act("open", () => calls.open(versionId), () => "Review opened.")} disabled={busy !== null}>{host ? `Open ${what} review` : "Open voice review"}</Button> : undefined}
      />
    );
  }

  return (
    <div className="space-y-3" data-testid="block-review">
      {header}
      <div className="sticky top-0 z-10 space-y-2 rounded-md border bg-background/95 p-3 backdrop-blur">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={toggle} aria-label={paused ? "Play from the first block" : "Pause"}>
            {paused ? <Play className="size-3.5" /> : <Pause className="size-3.5" />} {paused ? (index === null ? "Play all" : "Resume") : "Pause"}
          </Button>
          <Button size="sm" variant="secondary" disabled={busy !== null || review.to_send === 0}
            onClick={() => act("send", async () => { const r = await calls.sendAll(versionId); if (r.failed.length) setError(`${r.failed.length} block(s) failed: ${r.failed.map((f) => f.block_id).join(", ")}`); return r; }, (r) => `${r.sent.length} corrected block(s) voiced.`)}>
            {busy === "send" ? "Voicing…" : `Send ${review.to_send} corrected block${review.to_send === 1 ? "" : "s"} to ElevenLabs`}
          </Button>
          {finishable && (review.approved ? (
            <Button size="sm" variant="secondary" disabled={busy !== null} data-testid={`${kind}-reopen`}
              onClick={() => act("reopen", () => (kind === "opening" ? api.reopenOpeningReview(versionId) : kind === "host" ? api.reopenHostReview(versionId) : kind === "drama" ? api.reopenDramaReview(versionId) : api.reopenClipsReview(versionId)), () => (kind === "opening" ? "Reopened: the opening is in review again." : kind === "host" ? "Reopened: the host voice is in review again." : kind === "drama" ? "Reopened: the drama voices are in review again." : "Reopened: the clips are in review again."))}>
              {busy === "reopen" ? "Reopening…" : "Reopen the review"}
            </Button>
          ) : (
            <Button size="sm" disabled={busy !== null || review.to_send > 0} data-testid={`${kind}-finish`}
              title={review.to_send > 0 ? "Send the corrected blocks to ElevenLabs first" : undefined}
              onClick={() => {
                if (!window.confirm(kind === "drama" ? "Do you approve the drama voices? The takes you ticked are final and the drama may be mixed from them. Changing anything later reopens the review." : kind === "opening" ? "Do you approve the opening? Its voice and words are final from now on. Changing anything later reopens the review." : kind === "host" ? "Do you approve the host voice? Its words and voice are final from now on and the host videos are made from them. Changing anything later reopens the review." : "Are you finished with the clips? Their voices and words are final from now on, so the next steps may go on. Changing anything later reopens the review.")) return;
                void act("finish", () => (kind === "opening" ? api.finishOpeningReview(versionId) : kind === "host" ? api.finishHostReview(versionId) : kind === "drama" ? api.finishDramaReview(versionId) : api.finishClipsReview(versionId)), () => (kind === "opening" ? "Approved. The opening's voice and words are final." : kind === "host" ? "Approved. The host voice and words are final." : kind === "drama" ? "Approved. The drama voices are final; the drama may be mixed." : "Finished. The clips' voices are final; the next steps may go on."));
              }}>
              {busy === "finish" ? "Saving…" : kind === "opening" ? "Approve the opening" : kind === "host" ? "Approve the host voice" : kind === "drama" ? "Approve the drama voices" : "I'm finished - continue"}
            </Button>
          ))}
          {!host && (
            <>
              <Button size="sm" disabled={busy !== null || review.to_send > 0 || (review.approved && review.assembled_current)}
                title={review.to_send > 0 ? "Send the corrected blocks to ElevenLabs first" : undefined}
                onClick={() => {
                  if (!window.confirm("Approve this narration? The app assembles it from the ticked takes now (about 10 to 15 minutes, nothing is voiced or paid), makes it the film's narration and approves it, so the film may go on. The earlier narration is kept.")) return;
                  void act("approve", () => api.approveBlockReview(versionId), () => "Assembled from the ticked takes, made the film's narration and approved. The film may go on.");
                }}>
                {busy === "approve" ? "Assembling and approving… (about 10 to 15 minutes)" : "Approve this narration"}
              </Button>
              <Button size="sm" variant="secondary" disabled={busy !== null || review.to_send > 0}
                title="Only to listen first: it does not change the film's narration"
                onClick={() => act("assemble", () => api.assembleBlockReview(versionId), () => "Assembled from the ticked takes. Listen to it below; the film's narration is not changed until you approve.")}>
                {busy === "assemble" ? "Assembling…" : "Preview the assembled narration (optional)"}
              </Button>
            </>
          )}
        </div>
        {!host && review.assembled_audio_url && (
          <div className="text-xs text-muted-foreground">
            Assembled narration{review.assembled_current ? "" : " (out of date: ticked takes changed)"}:
            <audio controls preload="none" className="mt-1 w-full" src={apiBase(review.assembled_audio_url)} aria-label="Assembled narration" />
          </div>
        )}
        {note && <p role="status" className="text-sm text-emerald-700">{note}</p>}
        {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
        <p className="text-xs text-muted-foreground">
          {kind === "drama" ? "Every line of the drama is one block, in script order, with its own take: correct the words of a line and send only that line to ElevenLabs, or voice it again. A line marked \"cut off\" ends where the next voice comes in. The pauses between lines and scenes and the overlaps of the interruptions are added only when the drama is mixed. Approve the drama voices when you have listened to every line: the mix runs only on the takes you ticked." : kind === "clips" ? "A take you tick is that part's voice at once and its words are the clip's words. When you have listened to every clip, press \"I'm finished - continue\": the voices are then final. Approving the film's voice is done in Voice review only." : kind === "opening" ? "A take you tick is the opening's voice at once and the opening's audio is made again from it. When you have listened to both parts, press \"Approve the opening\". Approving the film's voice is done in Voice review only." : host ? "A take you tick is the host's voice at once and the avatar is made again from it. Approving the film's voice is done in Voice review only." : "No film is rendered before you approve the narration."}
        </p>
      </div>
      {kind === "drama" && (
        <div className="flex flex-wrap items-center gap-3 text-sm" data-testid="drama-filter">
          <label className="flex items-center gap-2">Role
            <select className="h-8 rounded-md border bg-background px-2" value={role} onChange={(e) => { setRole(e.target.value); setIndex(null); }} aria-label="Filter by role">
              <option value="">all roles</option>
              {roles.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={cutOffOnly} onChange={(e) => { setCutOffOnly(e.target.checked); setIndex(null); }} /> only cut-off lines</label>
          <span className="text-xs text-muted-foreground">{blocks.length} of {review.blocks.length} lines shown</span>
        </div>
      )}
      <ReplaceInBlocks versionId={versionId} kind={kind} language={review.language} onApplied={(r) => setReview(r)} />
      <audio ref={audio} preload="none" onEnded={onEnded} onPause={() => setPaused(true)} onPlay={() => setPaused(false)} aria-label="Block player" className="hidden" />
      <ol className="space-y-2" aria-label="Blocks in story order">
        {blocks.map((b, i) => (
          <BlockCard key={b.block_id} versionId={versionId} kind={kind} language={review.language} block={b} current={index === i} playingTake={takePlaying}
            onPlayBlock={() => play(i)} onPlayTake={(t) => playTake(t, b.block_id)} onChanged={replace} options={review.options} onReload={kind === "drama" ? () => void reload() : undefined}
            onRemoved={kind === "narration" ? async () => { setReview(await api.removeBlock(versionId, b.block_id)); setIndex(null); setPaused(true); } : undefined} />
        ))}
      </ol>
      {kind === "drama" && <DeletedLines versionId={versionId} deleted={review.deleted ?? []} language={review.language} onRestored={() => void reload()} />}
    </div>
  );
}
