import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { JiraIssue, JiraWork } from "../../lib/api/work";
import { formatSyncedAt } from "./formatSyncedAt";
import { WorkSummary } from "./WorkSummary";

function issue(
  key: string,
  statusCategory: JiraIssue["statusCategory"],
): JiraIssue {
  return {
    key,
    title: `Title ${key}`,
    status: statusCategory === "in_progress" ? "In Progress" : "To Do",
    statusCategory,
    priority: "High",
    issueType: "Bug",
    project: "PROJ",
    sprint: "Sprint 12",
    updated: null,
    url: `https://example.atlassian.net/browse/${key}`,
  };
}

function connected(
  items: JiraIssue[],
  extra: Partial<JiraWork> = {},
): JiraWork {
  return {
    status: "connected",
    account: "you@company.com",
    site: "https://example.atlassian.net",
    items,
    syncedAt: new Date().toISOString(),
    error: null,
    ...extra,
  };
}

function renderSummary(jira: JiraWork, overrides = {}) {
  const props = {
    isRefreshing: false,
    onConnectJira: vi.fn(),
    onOpenUrl: vi.fn(),
    onRefresh: vi.fn(),
    ...overrides,
  };
  render(<WorkSummary jira={jira} {...props} />);
  return props;
}

describe("WorkSummary", () => {
  it("[critical] groups issues with in-progress before to-do", () => {
    renderSummary(
      connected([issue("A-1", "todo"), issue("A-2", "in_progress")]),
    );

    const groups = screen.getAllByRole("heading", { level: 3 });
    expect(groups.map((g) => g.textContent)).toEqual([
      "In progress 1",
      "To do 1",
    ]);
    expect(screen.getByText("2 open")).toBeInTheDocument();
    expect(screen.getAllByText("Bug · High · Sprint 12")).toHaveLength(2);
  });

  it("opens an issue and refreshes on request", () => {
    const props = renderSummary(connected([issue("A-1", "todo")]));

    fireEvent.click(
      screen.getByRole("button", { name: "Open A-1 in Jira: Title A-1" }),
    );
    expect(props.onOpenUrl).toHaveBeenCalledWith(
      "https://example.atlassian.net/browse/A-1",
    );

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(props.onRefresh).toHaveBeenCalledOnce();
  });

  it("disables refresh while a refresh runs", () => {
    renderSummary(connected([]), { isRefreshing: true });
    expect(screen.getByRole("button", { name: "Refreshing…" })).toBeDisabled();
    expect(
      screen.getByText("No open issues assigned to you."),
    ).toBeInTheDocument();
  });

  it("keeps the last list visible next to a sync error", () => {
    renderSummary(
      connected([issue("A-1", "todo")], { error: "Could not reach Jira." }),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Could not reach Jira.",
    );
    expect(screen.getByText("Title A-1")).toBeInTheDocument();
  });

  it("offers connect when not connected and reconnect when sign-in expired", () => {
    const props = renderSummary({ ...connected([]), status: "not_connected" });
    fireEvent.click(screen.getByRole("button", { name: "Connect Jira" }));
    expect(props.onConnectJira).toHaveBeenCalledOnce();
  });

  it("asks to reconnect when the sign-in expired", () => {
    renderSummary({
      ...connected([issue("A-1", "todo")]),
      status: "needs_reauth",
    });
    expect(
      screen.getByText("Your Atlassian sign-in expired."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reconnect Jira" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Title A-1")).not.toBeInTheDocument();
  });
});

describe("formatSyncedAt", () => {
  const now = new Date("2026-12-20T12:00:00Z");

  it.each([
    [null, "Not synced yet"],
    ["garbage", "Not synced yet"],
    ["2026-12-20T11:59:45Z", "Synced just now"],
    ["2026-12-20T11:55:00Z", "Synced 5 min ago"],
    ["2026-12-20T09:00:00Z", "Synced 3 h ago"],
  ])("formats %s as %s", (iso, expected) => {
    expect(formatSyncedAt(iso, now)).toBe(expected);
  });
});
