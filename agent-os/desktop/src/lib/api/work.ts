import { getRuntimeConnection } from "../tauri/runtime";

export type JiraStatusCategory = "todo" | "in_progress" | "done";

export interface JiraIssue {
  key: string;
  title: string;
  status: string;
  statusCategory: JiraStatusCategory;
  priority: string | null;
  issueType: string | null;
  project: string | null;
  sprint: string | null;
  updated: string | null;
  url: string | null;
}

export type JiraConnectionStatus =
  "not_connected" | "connected" | "needs_reauth";

export interface JiraWork {
  status: JiraConnectionStatus;
  account: string | null;
  site: string | null;
  items: JiraIssue[];
  syncedAt: string | null;
  error: string | null;
}

export interface WorkSnapshot {
  jira: JiraWork;
}

export const emptyWork: WorkSnapshot = {
  jira: {
    status: "not_connected",
    account: null,
    site: null,
    items: [],
    syncedAt: null,
    error: null,
  },
};

async function serviceFetch(
  path: string,
  init?: RequestInit,
): Promise<Response | null> {
  const connection = await getRuntimeConnection();
  if (!connection.ready || !connection.baseUrl || !connection.token) {
    return null;
  }

  return fetch(`${connection.baseUrl}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${connection.token}`,
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
}

/// Returns `null` when the sidecar is unavailable so callers keep what they show.
export async function loadWork(): Promise<WorkSnapshot | null> {
  const response = await serviceFetch("/v1/work");
  if (!response?.ok) {
    return null;
  }
  return (await response.json()) as WorkSnapshot;
}

export async function refreshWorkRemote(): Promise<WorkSnapshot | null> {
  const response = await serviceFetch("/v1/work/refresh", { method: "POST" });
  if (!response?.ok) {
    return null;
  }
  return (await response.json()) as WorkSnapshot;
}
