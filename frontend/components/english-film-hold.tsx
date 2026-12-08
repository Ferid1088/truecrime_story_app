"use client";

import { useCallback, useEffect, useState } from "react";
import { Pause, Play } from "lucide-react";
import { api, type EnglishFilmHold } from "@/lib/api";

/** The owner's one-time hold after the English film: shown only while it is on, with the one button that releases it. */
export function EnglishFilmHoldBanner() {
  const [state, setState] = useState<EnglishFilmHold | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(() => api.englishFilmHold().then(setState).catch(() => setState(null)), []);
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 10000);
    return () => clearInterval(timer);
  }, [refresh]);
  if (!state?.holding) return null;
  const release = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.releaseEnglishFilmHold();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-1" data-testid="english-film-hold">
      <button
        type="button"
        onClick={() => void release()}
        disabled={busy}
        className="flex w-full items-center justify-between rounded-md border border-amber-500/60 bg-amber-500/10 px-2 py-1.5 text-left text-xs font-semibold text-amber-800 dark:text-amber-300"
        title={`English film of case ${state.case_id} finished ${state.held_at ?? ""}. Click to release: everything held goes on.`}
      >
        <span className="flex items-center gap-1.5"><Pause className="size-3.5" /> {state.message}</span>
        <span className="flex items-center gap-1">Release <Play className="size-3" /></span>
      </button>
      {error && <p className="px-2 text-[11px] text-rose-600">{error}</p>}
    </div>
  );
}
