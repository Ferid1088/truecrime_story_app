"use client";

import { langLabel } from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { OwnerCovers } from "@/components/covers/owner-covers";
import { LanguagePicker, type LanguageTabProps } from "../shared";

/** The covers of one language, in two views: the film's cover (`film`) or the covers of the two Shorts (`shorts`). The owner makes the finished pictures and hands them over here. */
export function CoversTab({ caseId, settings, language, onLanguageChange, refreshKey, which }: LanguageTabProps & { which: "film" | "shorts" }) {
  return (
    <div className="space-y-4">
      <LanguagePicker languages={settings.languages} value={language} onChange={onLanguageChange} />
      <Card>
        <CardHeader>
          <CardTitle>{which === "film" ? "Film cover" : "Short covers"} — {langLabel(language)}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p className="text-muted-foreground">
            The app makes no covers: you make the finished pictures and hand them over here. The app checks the shape and size, stores the picture and uses it for the publication.
          </p>
          <OwnerCovers caseId={caseId} language={language} keys={which === "film" ? ["long"] : ["C1", "C2"]} refreshKey={refreshKey} />
        </CardContent>
      </Card>
    </div>
  );
}
