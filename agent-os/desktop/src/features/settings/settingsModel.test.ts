import { describe, expect, it } from "vitest";

import {
  accountCatalog,
  initialConnectedAccounts,
  initialDesktopPreferences,
  initialEmailFilterSettings,
  initialNotificationPreferences,
} from "./settingsModel";

// Edge categories for settings model helpers:
//   - Null/undefined: N/A — catalog and defaults are constants.
//   - Empty collection: covered by initialConnectedAccounts being empty.
//   - Error path: N/A — pure fixtures with no failure mode.
//   - External failure: covered by Outlook OAuth API client + sidecar.
//   - Concurrency: N/A — React state owns mutations.
//   - Boundary arithmetic: N/A — no numeric ranges.
//   - Tenant isolation: N/A — single-user desktop shell.
//   - Encoding/locale: N/A — fixed English copy for now.
//   - Idempotency: N/A — connect is owned by the sidecar OAuth session.

describe("settingsModel", () => {
  it("[critical] exposes Outlook and Jira as the only connectable accounts for now", () => {
    const connectable = accountCatalog
      .filter((account) => account.availability === "available")
      .map((account) => account.id);
    const others = accountCatalog.filter(
      (account) => !["outlook", "jira"].includes(account.id),
    );

    expect(connectable).toEqual(["outlook", "jira"]);
    expect(
      others.every((account) => account.availability === "comingSoon"),
    ).toBe(true);
  });

  it("starts with no connected accounts", () => {
    expect(initialConnectedAccounts).toEqual({});
  });

  it("defaults desktop always-on-top on and launch-at-login off", () => {
    expect(initialDesktopPreferences).toEqual({
      launchAtLogin: false,
      alwaysOnTop: true,
    });
  });

  it("defaults badge sources on and quiet hours off", () => {
    expect(initialNotificationPreferences.quietHours).toBe(false);
    expect(initialNotificationPreferences.badgeForEmail).toBe(true);
    expect(initialNotificationPreferences.osNotifications).toBe(false);
  });

  it("defaults email filtering to focused_clean with automated suppression enabled", () => {
    expect(initialEmailFilterSettings).toEqual({
      filterMode: "focused_clean",
      ignoreNoreply: true,
      ignoreNewsletters: true,
      requireDirectTo: false,
      onlyUnread: false,
      vipSenders: [],
      blockedSenders: [],
    });
  });
});
