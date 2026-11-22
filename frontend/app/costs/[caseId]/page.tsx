import { PageHeader } from "@/components/page-header";
import { CostsHub } from "@/components/costs/hub";

export default async function CaseCostsPage({ params }: PageProps<"/costs/[caseId]">) {
  const { caseId } = await params;
  const id = Number(caseId);
  if (!Number.isInteger(id) || id <= 0) {
    return <p className="text-sm text-muted-foreground">Invalid case id.</p>;
  }
  return (
    <div>
      <PageHeader title="Costs" description="The money really spent: over all cases or for one case, by vendor, phase and language. Compare cases side by side." />
      <CostsHub initialCase={id} />
    </div>
  );
}
