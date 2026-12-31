import { useEffect, useState } from "react";
import { fetchProviders } from "./api";

// Whether this provider takes messages into a running turn. Assumed not until the server says so.
export function useCanSteer(provider: string): boolean {
  const [canSteer, setCanSteer] = useState(false);
  useEffect(() => {
    let live = true;
    setCanSteer(false);
    fetchProviders()
      .then((r) => live && setCanSteer(!!r.providers.find((p) => p.id === provider)?.capabilities?.steer))
      .catch(() => undefined);
    return () => { live = false; };
  }, [provider]);
  return canSteer;
}
