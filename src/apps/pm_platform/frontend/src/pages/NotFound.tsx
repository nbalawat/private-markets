import { Link } from "react-router-dom";
import { Compass } from "lucide-react";
import { useSession } from "@/app/session";
import { Button, Card, EmptyState } from "@/components/ui";

export default function NotFound() {
  const { side } = useSession();
  return (
    <Card>
      <EmptyState
        icon={Compass}
        title="This page doesn't exist"
        body="The link may be out of date. Press ⌘K to search for a fund, borrower, investor or page."
        action={
          <Link to={side === "gp" ? "/gp/briefing" : "/lp/briefing"}>
            <Button variant="primary">Go to briefing</Button>
          </Link>
        }
      />
    </Card>
  );
}
