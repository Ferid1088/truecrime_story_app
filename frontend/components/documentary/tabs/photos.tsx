"use client";

import { useEffect, useState } from "react";
import { apiFileUrl, coverPhotosApi, coverShapesApi } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState } from "@/components/state";
import { Skeleton } from "@/components/ui/skeleton";
import { InlineAlert, type LanguageTabProps } from "../shared";

/** The covers of a film: the film's own and the five Shorts'. */
const SLOTS = ["long", "C1", "C2", "C3", "C4", "C5"] as const;
const SLOT_LABEL: Record<string, string> = { long: "Film cover", C1: "Short 1", C2: "Short 2", C3: "Short 3", C4: "Short 4", C5: "Short 5" };
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** The photographs of the people of the case (the victim first): each needs the owner's approval before a cover may show it; one of them can be made the film's cover photograph. */
export function PhotosTab({ caseId, language, refreshKey }: LanguageTabProps) {
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const { data, error, loading, refetch } = useApi(() => coverShapesApi.overview(caseId, language, "long"), [caseId, language, refreshKey, tick], { keepPrevious: true });
  const finished = useApi(() => coverPhotosApi.status(caseId), [caseId, tick], { keepPrevious: true });
  /** The photograph the owner picks for each cover (the film's and the five Shorts'): one photograph per cover, nothing is picked for him. */
  const [assignment, setAssignment] = useState<Record<string, number>>({});
  const [seeded, setSeeded] = useState(false);
  useEffect(() => { if (!seeded && finished.data) { setAssignment(finished.data.assignment ?? {}); setSeeded(true); } }, [finished.data, seeded]);
  if (error && !data) return <ErrorState message={error} onRetry={refetch} />;
  if (!data) return <Skeleton className="h-40 w-full" />;
  const act = async (work: () => Promise<string>) => {
    setBusy(true); setNote(null);
    try { setNote({ tone: "ok", text: await work() }); } catch (e) { setNote({ tone: "bad", text: message(e) }); } finally { setBusy(false); setTick((t) => t + 1); }
  };
  const person = data.people[0];
  const everyPhoto = data.people.flatMap((p) => p.photos);
  const unchecked = everyPhoto.filter((p) => p.authorized && !p.face);
  const photoOf = (id: number | undefined) => everyPhoto.find((p) => p.asset_id === id);
  /** Ticking a cover on a photograph gives that cover this photograph (it leaves the one it had); ticking it again takes it away. */
  const toggle = (slot: string, id: number) => setAssignment((old) => {
    const next = { ...old };
    if (next[slot] === id) delete next[slot]; else next[slot] = id;
    return next;
  });
  const chosenCount = Object.keys(assignment).length;
  /** Photographs ticked although they do not meet the face rule: the owner's own decision, sent with the request. */
  const overrides = [...new Set(Object.values(assignment))].filter((id) => !photoOf(id)?.face?.ok);
  return (
    <div className="space-y-4" data-testid="photos-tab">
      <InlineAlert tone="warning">{data.rights_note}</InlineAlert>
      {note && (note.tone === "ok" ? <p className="text-sm text-emerald-600 dark:text-emerald-400">{note.text}</p> : <InlineAlert tone="error">{note.text}</InlineAlert>)}
      <Card>
        <CardContent className="flex flex-wrap items-center gap-3 pt-4 text-sm" data-testid="photos-finished">
          {finished.data?.finished ? (
            <>
              <Badge variant="success">finished</Badge>
              <span>You chose the photographs of {Object.keys(finished.data.assignment ?? {}).length} covers.</span>
              <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void act(async () => { await coverPhotosApi.withdraw(caseId); return "The photographs are open again."; })}>Open again</Button>
            </>
          ) : (
            <>
              <Badge variant="warning">not finished</Badge>
              <span>Rule: a cover photograph shows exactly one face, and it is a woman&apos;s. Under each photograph tick the covers it is used for (the film, Short 1 to 5): one photograph per cover. A photograph that breaks the rule can still be ticked: that is then your decision. {chosenCount} of {SLOTS.length} covers have a photograph.</span>
              <Button type="button" size="sm" variant="outline" disabled={busy || unchecked.length === 0} onClick={() => void act(async () => { const r = await coverPhotosApi.check(caseId); return `Checked ${r.photos.length} photographs: ${r.photos.filter((x) => x.ok).length} pass the face rule.`; })}>Check the photographs{unchecked.length > 0 ? ` (${unchecked.length} not checked)` : ""}</Button>
              <Button type="button" size="sm" disabled={busy || chosenCount === 0} onClick={() => void act(async () => { const r = await coverPhotosApi.finish(caseId, assignment, overrides); return `Finished: ${r.made ?? 0} covers made${r.skipped?.length ? `, ${r.skipped.length} skipped` : ""}.`; })}>Make the covers with these photographs</Button>
            </>
          )}
        </CardContent>
      </Card>
      {data.people.length === 0 && <EmptyState title="No photographs of people yet" description="The story has no photograph of a person." />}
      {data.people.map((p) => (
        <Card key={p.entity_key}>
          <CardHeader><CardTitle>{p.name} <span className="text-sm font-normal text-muted-foreground">· {p.photos.filter((x) => x.authorized).length} of {p.photos.length} approved</span></CardTitle></CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-3">
              {p.photos.map((ph) => (
                <figure key={ph.asset_id} className="w-44 space-y-1 text-xs" data-testid={`photo-${ph.asset_id}`}>
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by our own API */}
                  <img src={apiFileUrl(ph.image_url)} alt={`${p.name} ${ph.code}`} className="aspect-[4/5] w-full rounded border border-border object-cover" loading="lazy" />
                  <figcaption className="space-y-1">
                    <Badge variant={ph.authorized ? "success" : "warning"}>{ph.authorized ? "approved" : "not approved"}</Badge>{" "}
                    {ph.face ? <Badge variant={ph.face.ok ? "success" : "danger"} data-testid={`face-${ph.asset_id}`}>{ph.face.ok ? "one woman's face" : `not allowed: ${ph.face.faces} face(s), ${ph.face.face_is}`}</Badge> : <Badge variant="warning">face not checked</Badge>}
                    {ph.face && !ph.face.ok && <span className="block text-muted-foreground">{ph.face.why} Ticking a cover below uses it anyway (your decision).</span>}
                    <span className="block text-muted-foreground">{ph.code} · {ph.width}×{ph.height} · {ph.source ?? "unknown source"}</span>
                    {!ph.authorized && ph.rights_status === "editorial_review_required" && (
                      <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void act(async () => { await coverShapesApi.approveEditorial(ph.asset_id, "owner"); return `Photograph ${ph.code} approved by the owner.`; })}>Approve this photograph</Button>
                    )}
                    {ph.authorized && (
                      <div className="grid grid-cols-2 gap-x-2 gap-y-1" data-testid={`covers-of-${ph.asset_id}`}>
                        {SLOTS.map((slot) => (
                          <label key={slot} className="flex items-center gap-1">
                            <input type="checkbox" checked={assignment[slot] === ph.asset_id} onChange={() => toggle(slot, ph.asset_id)} data-testid={`choose-${slot}-${ph.asset_id}`} />
                            <span>{SLOT_LABEL[slot]}</span>
                          </label>
                        ))}
                      </div>
                    )}
                  </figcaption>
                </figure>
              ))}
            </div>
          </CardContent>
        </Card>
      ))}
      {everyPhoto.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Photograph of each cover</CardTitle></CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-3" data-testid="photo-slots">
              {SLOTS.map((slot) => { const ph = photoOf(assignment[slot]); return (
                <figure key={slot} className="w-24 space-y-1 text-xs">
                  {ph ? (
                    // eslint-disable-next-line @next/next/no-img-element -- served by our own API
                    <img src={apiFileUrl(ph.image_url)} alt={`${SLOT_LABEL[slot]}: ${ph.code}`} className="aspect-[4/5] w-full rounded border border-border object-cover" loading="lazy" />
                  ) : <div className="flex aspect-[4/5] w-full items-center justify-center rounded border border-dashed border-border text-muted-foreground">none</div>}
                  <figcaption className="text-muted-foreground">{SLOT_LABEL[slot]}{ph ? ` · ${ph.code}` : " · no photograph: no cover"}</figcaption>
                </figure>
              ); })}
            </div>
            <p className="mt-2 text-xs text-muted-foreground">A photograph that breaks the face rule is used only because you ticked it. A cover without a photograph is not made.</p>
          </CardContent>
        </Card>
      )}
      {loading && <p className="text-xs text-muted-foreground">Refreshing…</p>}
    </div>
  );
}
