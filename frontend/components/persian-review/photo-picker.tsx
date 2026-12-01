"use client";

import { useEffect, useRef, useState } from "react";
import { ImageOff } from "lucide-react";
import { apiFileUrl, type PersianPhoto } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Chooses one of the case's approved photographs by looking at it: the button shows the chosen one, and opens a grid of every photograph with its picture. */
export function PhotoPicker({ label, photos, value, disabled, onChange }: { label: string; photos: PersianPhoto[]; value: number | null; disabled: boolean; onChange: (assetId: number | null) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [open]);
  const chosen = photos.find((p) => p.asset_id === value) ?? null;
  const pick = (assetId: number | null) => { setOpen(false); if (assetId !== value) onChange(assetId); };
  return (
    <div ref={box} className="relative">
      <button
        type="button"
        aria-label={`${label} photograph`}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
        className="flex cursor-pointer items-center gap-2 rounded-md border border-border px-2 py-1 text-xs transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
      >
        {chosen ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={apiFileUrl(chosen.image_url)} alt="" className="h-10 w-8 rounded-sm object-cover" />
        ) : (
          <span className="flex h-10 w-8 items-center justify-center rounded-sm border border-dashed border-border text-muted-foreground"><ImageOff className="size-4" /></span>
        )}
        <span className="text-left">{chosen ? <>{chosen.person}<span className="block text-muted-foreground">{chosen.code}</span></> : "No photograph"}</span>
      </button>
      {open && (
        <div role="listbox" aria-label={`${label} photographs`} className="absolute right-0 z-30 mt-1 grid max-h-[28rem] w-[36rem] max-w-[85vw] grid-cols-3 gap-2 overflow-y-auto rounded-md border border-border bg-background p-2 shadow-lg sm:grid-cols-4">
          <button type="button" role="option" aria-selected={value === null} onClick={() => pick(null)} className={cn("flex cursor-pointer flex-col items-center justify-center gap-1 rounded-md border p-2 text-xs hover:bg-muted", value === null ? "border-primary" : "border-border")}>
            <ImageOff className="size-6 text-muted-foreground" />
            No photograph
          </button>
          {photos.map((p) => (
            <button key={p.asset_id} type="button" role="option" aria-selected={p.asset_id === value} onClick={() => pick(p.asset_id)} className={cn("cursor-pointer rounded-md border p-1 text-left hover:bg-muted", p.asset_id === value ? "border-primary ring-2 ring-primary/40" : "border-border")}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={apiFileUrl(p.image_url)} alt={`${p.person} ${p.code}`} loading="lazy" className="aspect-[4/5] w-full rounded-sm bg-muted object-cover" />
              <span className="mt-1 block text-[11px] leading-tight">{p.person}</span>
              <span className="block text-[10px] leading-tight text-muted-foreground">{p.code} · {p.width}×{p.height}</span>
              {!p.face_ok && <span className="block text-[10px] leading-tight text-amber-700 dark:text-amber-400">face rule not met</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
