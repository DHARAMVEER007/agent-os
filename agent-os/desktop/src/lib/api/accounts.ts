import { getRuntimeConnection } from "../tauri/runtime";
import type {
  AccountId,
  ConnectedAccount,
} from "../../features/settings/settingsModel";

export interface ServiceAccount {
  provider: string;
  email: string;
  status: string;
  connectedAt: string;
  updatedAt: string;
}

interface AccountsResponse {
  accounts: ServiceAccount[];
}

export interface OutlookConnectStart {
  authorizeUrl: string;
  state: string;
  redirectUri: string;
}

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

function formatConnectedAt(iso: string | undefined): string | undefined {
  if (!iso) {
    return undefined;
  }

  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) {
    return iso;
  }

  return new Date(parsed).toLocaleString();
}

export function accountsToConnectedMap(
  accounts: ServiceAccount[],
): Partial<Record<AccountId, ConnectedAccount>> {
  const next: Partial<Record<AccountId, ConnectedAccount>> = {};
  for (const account of accounts) {
    if (account.provider === "outlook" && account.status === "connected") {
      next.outlook = {
        email: account.email,
        connectedAt: formatConnectedAt(account.connectedAt),
      };
    }
  }
  return next;
}

export async function loadConnectedAccounts(): Promise<
  Partial<Record<AccountId, ConnectedAccount>>
> {
  const response = await serviceFetch("/v1/accounts");
  if (!response?.ok) {
    return {};
  }

  const payload = (await response.json()) as AccountsResponse;
  return accountsToConnectedMap(payload.accounts);
}

export async function startOutlookConnect(): Promise<OutlookConnectStart> {
  const response = await serviceFetch("/v1/accounts/outlook/connect", {
    method: "POST",
  });

  if (!response) {
    throw new Error(
      "Background service is not ready. Wait for the sidecar, then try again.",
    );
  }

  if (response.status === 503) {
    let detail =
      "AGENTOS_MS_CLIENT_ID is not set. Register an Entra app and export the Application (client) ID.";
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) {
        detail = payload.detail;
      }
    } catch {
      // Keep the default message when the body is not JSON.
    }
    throw new Error(detail);
  }

  if (!response.ok) {
    throw new Error(`Could not start Outlook connect (${response.status})`);
  }

  return (await response.json()) as OutlookConnectStart;
}

export async function disconnectOutlookRemote(): Promise<boolean> {
  const response = await serviceFetch("/v1/accounts/outlook", {
    method: "DELETE",
  });
  return Boolean(response?.ok);
}
