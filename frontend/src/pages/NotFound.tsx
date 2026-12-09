import { Link } from "react-router";
import { Page } from "@/layout/Page";
import { EmptyState } from "@/components/ui/States";

export function NotFound() {
  return (
    <Page title="Not found">
      <EmptyState
        title="There is nothing at this address"
        description="The page may have moved, or the incident key may be mistyped."
        action={<Link to="/" className="text-signal underline-offset-2 hover:underline">Go to the Command Center</Link>}
      />
    </Page>
  );
}
