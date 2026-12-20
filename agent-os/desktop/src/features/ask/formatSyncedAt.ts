export function formatSyncedAt(iso: string | null, now = new Date()): string {
  if (!iso) {
    return "Not synced yet";
  }
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) {
    return "Not synced yet";
  }
  const minutes = Math.round((now.getTime() - parsed) / 60000);
  if (minutes < 1) {
    return "Synced just now";
  }
  if (minutes < 60) {
    return `Synced ${minutes} min ago`;
  }
  const hours = Math.round(minutes / 60);
  return `Synced ${hours} h ago`;
}
