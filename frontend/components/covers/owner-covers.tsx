"use client";

import { useState } from "react";
import { api, apiFileUrl, ApiError } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { formatDateTime, langLabel } from "@/lib/format";
import type { OwnerCoverKey, OwnerCoverSlot, SuppliedCover } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/state";
import { Skeleton } from "@/components/ui/skeleton";

const FORMAT_HINT: Record<OwnerCoverSlot["aspect"], string> = {
  "16:9": "16:9, at least 1280x720, saved as JPEG up to 2 MB. PNG or JPEG is accepted; nothing is cropped or stretched.",
  "9:16": "9:16, at least 720x1280, up to 8 MB. PNG or JPEG is accepted; nothing is cropped or stretched.",
};

function youtubeLine(result: SuppliedCover["youtube"]): string | null {
  if (!result) return null;
  if (result.replaced) return `The thumbnail on YouTube was replaced (publication ${result.publication_id}).`;
  return `The thumbnail on YouTube was not replaced${result.reason ? `: ${result.reason}` : "."}`;
}

/** One cover: the one handed over, its details, and the control that hands over a new one. */
function CoverRow({ caseId, language, slot, onSupplied }: { caseId: number; language: string; slot: OwnerCoverSlot; onSupplied: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [replaceOnYoutube, setReplaceOnYoutube] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const testId = `owner-cover-${language}-${slot.key}`;
  const approved = slot.approved;

  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setProblem(null);
    setDone(null);
    try {
      const result = await api.supplyCover(caseId, language, slot.key, file, replaceOnYoutube);
      setDone(`Cover saved as version ${result.cover.version}.${youtubeLine(result.youtube) ? ` ${youtubeLine(result.youtube)}` : ""}`);
      setFile(null);
      setInputKey((k) => k + 1);
      onSupplied();
    } catch (e) {
      setProblem(e instanceof ApiError || e instanceof Error ? e.message : "The cover was not saved.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-start gap-4 rounded border border-border p-3 text-sm" data-testid={testId}>
      <div className="space-y-1">
        <p className="font-medium">{slot.label} <span className="font-normal text-muted-foreground">({slot.aspect})</span></p>
        {approved ? (
          // eslint-disable-next-line @next/next/no-img-element -- served by our own API
          <img src={apiFileUrl(approved.image_url)} alt={`${slot.label} cover in ${langLabel(language)}`} data-testid={`${testId}-image`}
            className={slot.aspect === "16:9" ? "aspect-video w-64 rounded border border-border object-cover" : "aspect-[9/16] w-32 rounded border border-border object-cover"} />
        ) : (
          <div className={`${slot.aspect === "16:9" ? "aspect-video w-64" : "aspect-[9/16] w-32"} rounded border border-dashed border-border`} />
        )}
      </div>
      <div className="min-w-64 max-w-xl flex-1 space-y-2">
        {approved ? (
          <p className="text-xs text-muted-foreground" data-testid={`${testId}-details`}>
            <Badge variant="success">in use</Badge> {approved.width}x{approved.height} · version {approved.version} ({slot.versions} stored) · approved by {approved.approved_by ?? "unknown"}{approved.approved_at ? ` on ${formatDateTime(approved.approved_at)}` : ""}
          </p>
        ) : (
          <p className="text-xs text-amber-700 dark:text-amber-400" data-testid={`${testId}-missing`}>No cover handed over yet: a publication of this video waits for it.</p>
        )}
        <p className="text-xs text-muted-foreground">{FORMAT_HINT[slot.aspect]}</p>
        <div className="flex flex-wrap items-center gap-2">
          <input key={inputKey} type="file" accept="image/png,image/jpeg" aria-label={`${slot.label} cover file`} data-testid={`${testId}-file`}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-xs" />
          <Button type="button" size="sm" disabled={!file || busy} data-testid={`${testId}-upload`} onClick={() => void upload()}>{busy ? "Uploading…" : "Upload cover"}</Button>
        </div>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={replaceOnYoutube} onChange={(e) => setReplaceOnYoutube(e.target.checked)} data-testid={`${testId}-youtube`} />
          Also replace the thumbnail on YouTube if the video is already published
        </label>
        {problem && <p role="alert" className="text-xs text-rose-700 dark:text-rose-400" data-testid={`${testId}-error`}>{problem}</p>}
        {done && <p role="status" className="text-xs text-emerald-700 dark:text-emerald-400" data-testid={`${testId}-done`}>{done}</p>}
      </div>
    </div>
  );
}

/** The covers the owner handed over for one language: shown, checked by the app on upload, and replaced by uploading a new one. `keys` limits the rows (one row on a publication). */
export function OwnerCovers({ caseId, language, keys, refreshKey = 0, onChanged }: { caseId: number; language: string; keys?: OwnerCoverKey[]; refreshKey?: number; onChanged?: () => void }) {
  const [tick, setTick] = useState(0);
  const { data, error, refetch } = useApi(() => api.ownerCovers(caseId), [caseId, refreshKey, tick], { keepPrevious: true });
  if (error && !data) return <ErrorState message={error} onRetry={refetch} />;
  if (!data) return <Skeleton className="h-24 w-full" />;
  const slots = (data.languages.find((l) => l.language === language)?.covers ?? []).filter((c) => !keys || keys.includes(c.key));
  return (
    <div className="space-y-2" data-testid={`owner-covers-${language}`}>
      {slots.length === 0 && <p className="text-sm text-muted-foreground">This language has no covers to hand over.</p>}
      {slots.map((slot) => (
        <CoverRow key={slot.key} caseId={caseId} language={language} slot={slot} onSupplied={() => { setTick((t) => t + 1); onChanged?.(); }} />
      ))}
    </div>
  );
}
