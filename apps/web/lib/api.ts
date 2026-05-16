/** Typed wrapper around the FastAPI `/healthz` route. */

export type Health = {
  status: "ok" | "degraded";
  db: "ok" | "unreachable";
};

export async function fetchHealth(baseUrl: string): Promise<Health> {
  const response = await fetch(`${baseUrl}/healthz`);
  if (!response.ok) {
    throw new Error(`/healthz returned ${response.status}`);
  }
  return (await response.json()) as Health;
}
