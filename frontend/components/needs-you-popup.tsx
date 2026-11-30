"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { OctagonAlert, X } from "lucide-react";
import { orchestratorApi, type AutopilotNeed } from "@/lib/api";
import { Button, buttonVariants } from "@/components/ui/button";

/** One task that waits for the owner: what it is, why the run needs the owner for it, and the page where it is done. */
export interface WaitingTask {
  key: string;
  runId: number;
  caseId: number;
  caseTitle: string;
  language: string | null;
  what: string;
  why: string;
  href: string;
  label: string;
}

interface Place { why: string; href: (caseId: number, runId: number, need: AutopilotNeed) => string; label: string }

const FALLBACK: Place = {
  why: "The run cannot go on by itself until you have looked at this.",
  href: (_caseId, runId) => `/autopilot/${runId}`,
  label: "Open the run",
};

const tab = (caseId: number, name: string) => `/documentary/${caseId}?tab=${encodeURIComponent(name)}`;
const says = (need: AutopilotNeed, ...marks: string[]) => marks.some((mark) => need.message.includes(mark));

/** A stopped film is sent to the page its own stop reason names: the pictures to look at, the narration to listen to. */
const STOPPED_FILM: Place = {
  why: "The film stopped on a step that waits for you, and goes on after you have done it.",
  href: (caseId, runId, need) =>
    says(need, "AwaitingPictureReview", "Review pictures") ? `/documentary/${caseId}/review`
      : says(need, "AwaitingVoiceReview") ? tab(caseId, need.language === "fa" ? "Farsi review" : "Voice Review")
      : `/autopilot/${runId}`,
  label: "Open the page to work on",
};

/** Per kind of need: the reason the app stops for the owner, and the page where the owner works on it. */
const PLACES: Record<string, Place> = {
  film_stopped: STOPPED_FILM,
  approve_short_voices: { why: "A Short is filmed only after you have approved its voice.", href: (caseId) => tab(caseId, "Farsi review"), label: "Open the Farsi review" },
  short_failed: { why: "A Short could not be made; look at the reason and make it again.", href: (caseId) => tab(caseId, "Short clips & covers"), label: "Open the Shorts" },
  visual_approval: {
    why: "The pictures and videos of the film changed after your last approval, so the approval no longer matches. No film is directed or rendered, in any language, before you approve them.",
    href: (caseId) => `/documentary/${caseId}/review`, label: "Open Review pictures",
  },
  film_review: {
    why: "This film is finished, and its language is set to wait for your approval of the render.",
    href: (caseId) => `/documentary/${caseId}?tab=${encodeURIComponent("Visual Planner")}`, label: "Open the film review",
  },
  text_not_approved: {
    why: "The final text is not approved yet, so no film of this language can start.",
    href: (caseId) => `/documentary/${caseId}?tab=Texts`, label: "Open the texts",
  },
  approve_avatar: {
    why: "The host's look has to be approved by you before the host's videos are made.",
    href: (caseId) => `/documentary/${caseId}?tab=Host`, label: "Open the host",
  },
  choose_outfit: {
    why: "A language needs an outfit before its final film can be made.",
    href: (caseId) => `/cases/${caseId}`, label: "Open the case",
  },
  budget: {
    why: "The case reached its cost cap, so nothing paid runs any more.",
    href: () => "/costs", label: "Open the costs",
  },
};

export function tasksOf(runs: { id: number; case: { id: number; title: string }; needs_you: AutopilotNeed[] }[]): WaitingTask[] {
  return runs.flatMap((run) => run.needs_you.filter((need) => need.blocking).map((need) => {
    const place = PLACES[need.kind] ?? FALLBACK;
    return { key: `${run.id}:${need.key}`, runId: run.id, caseId: run.case.id, caseTitle: run.case.title, language: need.language,
             what: need.message, why: place.why, href: place.href(run.case.id, run.id, need), label: place.label };
  }));
}

const SEEN_KEY = "needs-you-later";
function readLater(): string[] {
  try { const parsed = JSON.parse(window.sessionStorage.getItem(SEEN_KEY) ?? "[]"); return Array.isArray(parsed) ? parsed : []; } catch { return []; }
}
function writeLater(keys: string[]) {
  try { window.sessionStorage.setItem(SEEN_KEY, JSON.stringify(keys)); } catch { /* not kept */ }
}

/** A small window in the corner whenever a run waits for the owner: what is needed, why, and one button to the page where it is done. "Later" hides that one task until the page is reloaded. */
export function NeedsYouPopup() {
  const [tasks, setTasks] = useState<WaitingTask[]>([]);
  const [later, setLater] = useState<string[]>([]);
  useEffect(() => setLater(readLater()), []);
  const refresh = useCallback(() => orchestratorApi.view().then((view) => setTasks(tasksOf(view.runs))).catch(() => undefined), []);
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 10000);
    return () => clearInterval(timer);
  }, [refresh]);

  const open = tasks.filter((task) => !later.includes(task.key));
  const task = open[0];
  if (!task) return null;
  const hide = () => { const next = [...later, task.key]; setLater(next); writeLater(next); };
  return (
    <aside role="alertdialog" aria-label="A run waits for you" data-testid="needs-you-popup"
      className="fixed bottom-4 right-4 z-50 w-[22rem] max-w-[calc(100vw-2rem)] space-y-2 rounded-lg border border-amber-500/60 bg-card p-4 text-sm shadow-xl">
      <div className="flex items-start justify-between gap-2">
        <p className="flex items-center gap-2 font-semibold"><OctagonAlert className="size-4 text-amber-600" aria-hidden /> Needs you: {task.caseTitle}</p>
        <button type="button" onClick={hide} aria-label="Later" className="text-muted-foreground hover:text-foreground"><X className="size-4" /></button>
      </div>
      <p><span className="font-medium">What: </span>{task.language && <span className="font-medium">{task.language.toUpperCase()}: </span>}{task.what}</p>
      <p className="text-muted-foreground"><span className="font-medium">Why: </span>{task.why}</p>
      <div className="flex items-center justify-between gap-2 pt-1">
        <Link href={task.href} className={buttonVariants({ size: "sm" })}>{task.label}</Link>
        <Button type="button" size="sm" variant="ghost" onClick={hide}>Later</Button>
        {open.length > 1 && <span className="text-xs text-muted-foreground">+{open.length - 1} more</span>}
      </div>
    </aside>
  );
}
