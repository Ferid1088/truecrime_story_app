"use client";

import { useEffect } from "react";
import { langLabel } from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/state";
import { BlockReview } from "./block-review";
import { LanguagePicker, type LanguageTabProps } from "../shared";

/** The owner's voice review of every language: listen to the narration block by block, correct a block and rebuild it. */
export function VoiceReviewTab({ settings, overview, language, onLanguageChange }: LanguageTabProps) {
  const versionId = overview.languages[language]?.version_id ?? null;

  // The Monitoring shortcut names the language whose narration waits for the voice review (asked for once).
  useEffect(() => {
    try {
      const wanted = window.sessionStorage.getItem("voice-review-language");
      if (wanted) {
        window.sessionStorage.removeItem("voice-review-language");
        onLanguageChange(wanted);
      }
    } catch { /* the tab keeps its language */ }
  }, [onLanguageChange]);

  // The tab opens on the language that has a narration to listen to.
  const fallback = versionId == null ? settings.languages.find((l) => overview.languages[l] != null) : undefined;
  useEffect(() => {
    if (fallback) onLanguageChange(fallback);
  }, [fallback, onLanguageChange]);

  return (
    <div className="space-y-4">
      <LanguagePicker languages={settings.languages} value={language} onChange={onLanguageChange} isAvailable={(l) => overview.languages[l] != null} />
      <Card>
        <CardHeader>
          <CardTitle>Voice review — {langLabel(language)}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {versionId != null ? (
            <BlockReview key={versionId} versionId={versionId} />
          ) : (
            <EmptyState title="No narration yet" description="The voice review opens when this language has a narration." />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
