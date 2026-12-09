"use client";

import { useState } from "react";
import { apiFileUrl, mvpApi, type FilmItem } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const GROUPS = [
  { key: "videos", label: "Videos", note: "Every video and moment clip that can be in a film, with the video it was cut from." },
  { key: "photos", label: "Pictures", note: "Every approved picture that can be in a film." },
  { key: "reconstructions", label: "Made by the app", note: "Pictures the app generated itself from documented details. They are never evidence and carry a label on screen." },
] as const;

function seconds(item: FilmItem): string | null {
  if (item.clip_start == null || item.clip_end == null) return item.duration_seconds ? `${item.duration_seconds.toFixed(0)} s` : null;
  return `${item.clip_start.toFixed(1)}-${item.clip_end.toFixed(1)} s`;
}

function ItemRow({ item }: { item: FilmItem }) {
  const refused = item.film_state.startsWith("refused");
  return (
    <li className={`flex gap-3 rounded border p-2 text-xs ${item.unseen ? "border-amber-500" : refused ? "border-rose-500" : "border-border"}`} data-testid="film-item" data-asset={item.asset_code}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={apiFileUrl(item.thumb_url)} alt="" className="h-16 w-28 shrink-0 rounded bg-muted object-cover" />
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{item.title ?? item.asset_code}</span>
          <code className="text-muted-foreground">{item.asset_code}</code>
          {seconds(item) && <span className="text-muted-foreground">{seconds(item)}</span>}
          <Badge variant={item.unseen ? "warning" : refused ? "danger" : "success"}>{item.film_state}</Badge>
        </div>
        {item.kind === "reconstruction" && item.reconstruction ? (
          <p>
            <Badge variant="default">{item.reconstruction.label ?? item.reconstruction.transparency_class}</Badge> category {item.reconstruction.category} · {item.description}
          </p>
        ) : (
          <p>
            Source: {item.parent_code ? <>video <strong>{item.source_title}</strong> ({item.parent_code}) </> : null}
            {item.source_url ? <a href={item.source_url} target="_blank" rel="noreferrer" className="underline">{item.source_name ?? item.source_url}</a> : (item.source_name ?? "unknown")}
            {" · rights "}<strong>{item.rights.replaceAll("_", " ")}</strong>{item.licence ? ` · licence ${item.licence}` : ""} · verification {item.verification}
          </p>
        )}
        {item.relevance && (
          <p className={item.relevance.provably_about_the_case ? "text-emerald-700" : "text-rose-700"}>
            {item.relevance.provably_about_the_case ? "Provably about the case: " : "Not provably about the case: "}{item.relevance.why}
          </p>
        )}
        {item.film_state_reason && <p className="text-muted-foreground">{item.film_state_reason}</p>}
        {item.moments.length > 0 && (
          <ul className="list-inside list-disc text-muted-foreground">
            {item.moments.slice(0, 3).map((m) => (
              <li key={m.requirement}>Story moment {m.beat_id}: {m.beat || m.need} {m.need && m.beat ? `(${m.need})` : ""}</li>
            ))}
            {item.moment_count > 3 && <li>and {item.moment_count - 3} more</li>}
          </ul>
        )}
      </div>
    </li>
  );
}

/** Everything that can be in the film, in three separate groups, with what was added since the owner's approval marked. */
export function FilmItemsPanel({ caseId }: { caseId: number }) {
  const { data, refetch } = useApi(() => mvpApi.filmItems(caseId), [caseId], { keepPrevious: true });
  const [group, setGroup] = useState<(typeof GROUPS)[number]["key"]>("videos");
  const [busy, setBusy] = useState(false);
  if (!data || data.state === "none") return null;
  const items = data[group];
  const unseen = data.unseen.length;
  const approve = async () => {
    setBusy(true);
    try { await mvpApi.approveVisualPackage(caseId); } finally { setBusy(false); void refetch(); }
  };
  return (
    <section className="mb-3 rounded border border-border p-3" data-testid="film-items">
      <h2 className="text-sm font-semibold">Everything that can be in the film</h2>
      {unseen > 0 && (
        <div role="alert" className="mt-2 flex flex-wrap items-center gap-3 rounded border border-amber-500 bg-amber-500/10 p-2 text-sm" data-testid="film-items-unseen">
          <span><strong>{unseen} item{unseen === 1 ? "" : "s"} added since your approval</strong> ({data.unseen.join(", ")}). They stay out of every film until you approve them; they are marked below.</span>
          <Button type="button" size="sm" disabled={busy} onClick={() => void approve()} data-testid="film-items-approve">Approve these {unseen} items</Button>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-2" data-testid="film-items-groups">
        {GROUPS.map((g) => (
          <Button key={g.key} type="button" size="sm" variant={group === g.key ? "default" : "outline"} onClick={() => setGroup(g.key)}>
            {g.label} ({data[g.key].length})
          </Button>
        ))}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">{GROUPS.find((g) => g.key === group)?.note}</p>
      {items.length === 0 ? <p className="mt-2 text-xs text-muted-foreground">Nothing in this group can be in the film right now.</p> : (
        <ul className="mt-2 max-h-96 space-y-2 overflow-y-auto pr-1" aria-label={GROUPS.find((g) => g.key === group)?.label}>
          {items.map((item) => <ItemRow key={item.asset_id} item={item} />)}
        </ul>
      )}
    </section>
  );
}
