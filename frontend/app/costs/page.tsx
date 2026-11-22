import { PageHeader } from "@/components/page-header";
import { CostsHub } from "@/components/costs/hub";

export default function CostsPage() {
  return (
    <div>
      <PageHeader title="Costs" description="The money really spent: over all cases or for one case, by vendor, phase and language. Compare cases side by side." />
      <CostsHub />
    </div>
  );
}
