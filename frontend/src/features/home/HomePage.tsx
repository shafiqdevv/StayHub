import { useQuery } from "@tanstack/react-query";
import { getHealth } from "../../shared/api/client";

export function HomePage() {
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: getHealth,
    staleTime: 30_000,
  });

  return (
    <section className="surface">
      <p className="eyebrow">France first, with a global outlook</p>
      <h1>Welcome to StayHub</h1>
      <p>
        StayHub is preparing an accommodation marketplace for guests,
        individual hosts, and professional accommodation businesses.
      </p>

      <div className="status-panel" aria-live="polite">
        <h2>Project foundation</h2>
        {healthQuery.isPending && <p>Checking backend availability...</p>}
        {healthQuery.isError && (
          <p role="status">The backend health check is unavailable.</p>
        )}
        {healthQuery.isSuccess && (
          <p role="status">Backend status: {healthQuery.data.status}</p>
        )}
      </div>
    </section>
  );
}
