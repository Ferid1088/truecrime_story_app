"use client";

import { useEffect, useState } from "react";
import { api, apiFileUrl } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { VisualAsset } from "@/lib/types";
import { Card } from "@/components/ui/card";
import { InlineAlert } from "../shared";

/** The owner's own photos: offered in the review's Not sure list for his decision. The app cannot name a person from a face, so the owner says
 * which persons of the case each photo shows; the photo is then offered for them. */
export function OwnerPhotos({ caseId, tick }: { caseId: number; tick: number }) {
  const photos = useApi(() => api.listVisuals(caseId, {}), [caseId, tick]);
  const [persons, setPersons] = useState<{ key: string; name: string }[]>([]);
  const [saved, setSaved] = useState<Record<number, string[]>>({});
  const [state, setState] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.casePersons(caseId).then(setPersons).catch(() => setPersons([]));
  }, [caseId]);

  const mine = (photos.data ?? []).filter((a: VisualAsset) => a.owner_photo === true);
  if (mine.length === 0) return null;

  async function toggle(asset: VisualAsset, key: string, on: boolean) {
    const current = saved[asset.id] ?? asset.owner_people ?? [];
    const next = on ? [...current, key] : current.filter((k) => k !== key);
    setSaved((s) => ({ ...s, [asset.id]: next }));
    setError(null);
    setState((st) => ({ ...st, [asset.id]: "Saving…" }));
    try {
      const done = await api.setPhotoPeople(caseId, asset.id, next);
      setState((st) => ({
        ...st,
        [asset.id]: done.offered_for > 0 ? `Saved — offered for ${done.offered_for} places in the film, decide in Not sure` : "Saved — no one ticked yet",
      }));
    } catch (err) {
      setState((st) => ({ ...st, [asset.id]: "Not saved" }));
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <Card className="space-y-3 p-4">
      <div>
        <h3 className="text-sm font-semibold">Your photos ({mine.length})</h3>
        <p className="text-xs text-muted-foreground">
          Approved and kept approved. Tick who is on each photo: every tick is saved at once (there is no Save button) and the photo is approved for those persons in the film.
        </p>
      </div>
      {error && <InlineAlert tone="error">{error}</InlineAlert>}
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {mine.map((a) => {
          const chosen = saved[a.id] ?? a.owner_people ?? [];
          return (
            <li key={a.id} className="flex gap-3 rounded border p-2">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={apiFileUrl(a.thumbnail_url)} alt={a.title ?? a.asset_id} className="h-24 w-24 rounded object-cover" />
              <div className="min-w-0 flex-1 space-y-1">
                <p className="truncate text-xs font-medium">{a.title ?? a.asset_id}</p>
                <div className="flex flex-wrap gap-x-3 gap-y-0.5">
                  {persons.map((p) => (
                    <label key={p.key} className="flex items-center gap-1 text-xs">
                      <input type="checkbox" checked={chosen.includes(p.key)} onChange={(e) => toggle(a, p.key, e.target.checked)} />
                      {p.name}
                    </label>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground" aria-live="polite">
                  {state[a.id] ?? (chosen.length ? "Saved" : "Tick who is on this photo")}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
