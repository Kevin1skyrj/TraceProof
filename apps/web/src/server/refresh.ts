export type RefreshResult<T> =
  { state: "renewed"; tokens: T } | { state: "ended" } | { state: "unavailable" };

const KEEP_MS = 30_000;

/**
 * Refresh tokens work once, and using one twice ends the session. A page sends many requests
 * at the same time, so they must share one renewal. The result is kept for a while because
 * requests already on their way still carry the old cookie.
 *
 * This is per process. Several web servers need sticky sessions.
 */
export function createRefresher<T>(
  renew: (token: string, address: string | null) => Promise<RefreshResult<T>>,
  keepMs = KEEP_MS,
): (token: string, address?: string | null) => Promise<RefreshResult<T>> {
  const pending = new Map<string, Promise<RefreshResult<T>>>();
  return (token, address = null) => {
    const known = pending.get(token);
    if (known) return known;
    const started = renew(token, address).catch((): RefreshResult<T> => ({ state: "unavailable" }));
    pending.set(token, started);
    void started.then((result) => {
      if (result.state === "unavailable") pending.delete(token);
      else setTimeout(() => pending.delete(token), keepMs).unref?.();
    });
    return started;
  };
}
