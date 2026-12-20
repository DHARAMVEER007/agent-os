import type { EmailFilterSettings } from "../../features/settings/settingsModel";
import { initialEmailFilterSettings } from "../../features/settings/settingsModel";
import { getRuntimeConnection } from "../tauri/runtime";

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

export async function loadEmailFilterSettings(): Promise<EmailFilterSettings> {
  const response = await serviceFetch("/v1/settings");
  if (!response || !response.ok) {
    return initialEmailFilterSettings;
  }

  try {
    const payload = (await response.json()) as {
      emailFilter?: Partial<EmailFilterSettings>;
    };
    if (payload.emailFilter) {
      return {
        ...initialEmailFilterSettings,
        ...payload.emailFilter,
      };
    }
  } catch {
    // Fall back to default settings on JSON error
  }

  return initialEmailFilterSettings;
}

export async function saveEmailFilterSettingsRemote(
  settings: EmailFilterSettings,
): Promise<EmailFilterSettings | null> {
  const response = await serviceFetch("/v1/settings", {
    method: "PUT",
    body: JSON.stringify({
      emailFilter: settings,
    }),
  });

  if (!response || !response.ok) {
    return null;
  }

  try {
    const payload = (await response.json()) as {
      emailFilter?: EmailFilterSettings;
    };
    return payload.emailFilter ?? settings;
  } catch {
    return settings;
  }
}
