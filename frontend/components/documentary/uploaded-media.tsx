"use client";

import { useEffect } from "react";
import { apiFileUrl, mvpApi } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge } from "@/components/ui/badge";

const WORKING = "being cut by meaning";

/** What the owner added to the case, shown the moment it is uploaded and whatever the planner has matched so far: the picture or video, and what the app did with it. */
export function UploadedMedia({ caseId, refreshKey }: { caseId: number; refreshKey: number }) {
  const { data, refetch } = useApi(() => mvpApi.uploads(caseId), [caseId, refreshKey], { keepPrevious: true });
  const working = (data ?? []).some((u) => u.state === WORKING);
  useEffect(() => {
    if (!working) return;
    const timer = window.setInterval(refetch, 5000);
    return () => window.clearInterval(timer);
  }, [working, refetch]);
  if (!data || data.length === 0) return null;
  return (
    <section className="mb-3 rounded border border-border p-3" data-testid="uploaded-media">
      <h2 className="mb-2 text-sm font-medium">Added by you ({data.length})</h2>
      <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
        {data.map((u) => (
          <li key={u.id} className="flex gap-2 rounded border border-border p-2 text-xs" data-testid="uploaded-media-item">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={apiFileUrl(u.thumbnail_url)} alt={u.title ?? u.asset_code} className="h-14 w-20 shrink-0 rounded object-cover" />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <Badge variant={u.kind === "video" ? "default" : "success"}>{u.kind}</Badge>
                <span className="truncate font-medium" dir="auto">{u.title ?? u.asset_code}</span>
              </div>
              <p className="mt-1 text-muted-foreground">{u.state}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
