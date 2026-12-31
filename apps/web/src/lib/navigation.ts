/** Where to go after signing in. Only paths of this site, so links cannot lead elsewhere. */
export function safeNext(value: string | null): string {
  if (!value) return "/projects";
  try {
    const url = new URL(value, "http://this-site.invalid");
    const local = url.origin === "http://this-site.invalid" && !url.pathname.startsWith("//");
    return local ? url.pathname + url.search : "/projects";
  } catch {
    return "/projects";
  }
}
