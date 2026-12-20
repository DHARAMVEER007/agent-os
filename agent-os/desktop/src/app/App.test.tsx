import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  countUnread,
  mockNotifications,
  selectRead,
} from "../features/notifications/mockNotifications";
import { App } from "./App";

const {
  invoke,
  listen,
  onFocusChanged,
  startDragging,
  loadConnectedAccounts,
  startOutlookConnect,
  disconnectOutlookRemote,
  startJiraConnect,
  disconnectJiraRemote,
  loadWork,
  refreshWorkRemote,
} = vi.hoisted(() => ({
  invoke: vi.fn().mockResolvedValue(undefined),
  listen: vi.fn().mockResolvedValue(() => {}),
  onFocusChanged: vi.fn().mockResolvedValue(() => {}),
  startDragging: vi.fn().mockResolvedValue(undefined),
  loadConnectedAccounts: vi.fn().mockResolvedValue({}),
  startOutlookConnect: vi.fn(),
  disconnectOutlookRemote: vi.fn().mockResolvedValue(true),
  startJiraConnect: vi.fn(),
  disconnectJiraRemote: vi.fn().mockResolvedValue(true),
  loadWork: vi.fn().mockResolvedValue(null),
  refreshWorkRemote: vi.fn().mockResolvedValue(null),
}));

vi.mock("@tauri-apps/api/core", () => ({ invoke }));

vi.mock("@tauri-apps/api/event", () => ({ listen }));

vi.mock("@tauri-apps/api/window", () => ({
  getCurrentWindow: () => ({ onFocusChanged, startDragging }),
}));

vi.mock("../lib/api/accounts", () => ({
  loadConnectedAccounts,
  startOutlookConnect,
  disconnectOutlookRemote,
  startJiraConnect,
  disconnectJiraRemote,
}));

vi.mock("../lib/api/work", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api/work")>();
  return { ...actual, loadWork, refreshWorkRemote };
});

vi.mock("../lib/api/notifications", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("../lib/api/notifications")>();
  return {
    ...actual,
    loadNotifications: vi.fn().mockResolvedValue(mockNotifications),
    subscribeToNotificationEvents: () => () => {},
  };
});

const unreadCount = countUnread(mockNotifications);
const readCount = selectRead(mockNotifications).length;
const agentName = "Rajveer";
const openWidgetName = `Open ${agentName} — ${unreadCount} unread notifications`;
const panelName = `${agentName} assistant panel`;
const collapseLabel = `Collapse ${agentName}`;

function openPanel() {
  const widget = screen.getByRole("button", { name: openWidgetName });

  fireEvent.mouseDown(widget, { button: 0, clientX: 100, clientY: 100 });
  fireEvent.mouseUp(window, { clientX: 100, clientY: 100 });
  fireEvent.click(widget);
}

describe("App", () => {
  beforeEach(() => {
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      configurable: true,
      value: {},
    });
    invoke.mockReset();
    invoke.mockImplementation(async (command: string) => {
      if (command === "get_runtime_status") {
        return {
          application: "Ready",
          native_shell: "Tauri connected",
          background_service: "Ready",
        };
      }

      if (command === "get_runtime_connection") {
        return { baseUrl: "", ready: false, token: null };
      }

      return undefined;
    });
    listen.mockReset();
    listen.mockResolvedValue(() => {});
    onFocusChanged.mockReset();
    onFocusChanged.mockResolvedValue(() => {});
    startDragging.mockClear();
    loadConnectedAccounts.mockReset();
    loadConnectedAccounts.mockResolvedValue({});
    startOutlookConnect.mockReset();
    disconnectOutlookRemote.mockReset();
    disconnectOutlookRemote.mockResolvedValue(true);
    startJiraConnect.mockReset();
    disconnectJiraRemote.mockReset();
    disconnectJiraRemote.mockResolvedValue(true);
    loadWork.mockReset();
    loadWork.mockResolvedValue(null);
    refreshWorkRemote.mockReset();
    refreshWorkRemote.mockResolvedValue(null);
  });

  it("[critical] renders the collapsed widget with an unread badge", () => {
    render(<App />);

    const widget = screen.getByRole("button", { name: openWidgetName });

    expect(widget.querySelector("img")).toHaveAttribute("src", "/chatbot.png");
    expect(widget).toHaveTextContent(String(unreadCount));
  });

  it("[critical] expands to the mock panel and resizes the native window", async () => {
    render(<App />);

    openPanel();

    expect(
      await screen.findByRole("main", { name: panelName }),
    ).toBeInTheDocument();
    expect(screen.getByText("Reply ready for review")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: agentName }),
    ).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith("set_widget_expanded", {
      expanded: true,
    });
  });

  it("[critical] lists only the notifications that still need attention", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    expect(screen.getAllByRole("listitem")).toHaveLength(unreadCount);
    expect(screen.getByText(`${unreadCount} new`)).toBeInTheDocument();
  });

  it("[critical] opens reply approval instead of dismissing the card", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(
      screen.getByRole("button", { name: /Reply ready for review/ }),
    );

    expect(
      await screen.findByRole("heading", {
        name: "I am going to send this reply",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("maya@company.com")).toBeInTheDocument();
    expect(screen.getByText(/Thursday works on my side/)).toBeInTheDocument();
    expect(screen.queryByText(`${unreadCount} new`)).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Yes, send" }),
    ).toBeInTheDocument();
  });

  it("[critical] returns unread when Back is pressed from approval", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(
      screen.getByRole("button", { name: /Reply ready for review/ }),
    );
    await screen.findByRole("heading", {
      name: "I am going to send this reply",
    });

    fireEvent.click(screen.getByRole("button", { name: "Back" }));

    expect(
      await screen.findByRole("button", { name: /Reply ready for review/ }),
    ).toBeInTheDocument();
    expect(screen.getByText(`${unreadCount} new`)).toBeInTheDocument();
  });

  it("[critical] removes the reply after Yes, send", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(
      screen.getByRole("button", { name: /Reply ready for review/ }),
    );
    await screen.findByRole("heading", {
      name: "I am going to send this reply",
    });

    fireEvent.click(screen.getByRole("button", { name: "Yes, send" }));

    expect(
      await screen.findByText(`${unreadCount - 1} new`),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Reply ready for review/ }),
    ).not.toBeInTheDocument();
  });

  it("lets the user edit the draft before confirming", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(
      screen.getByRole("button", { name: /Reply ready for review/ }),
    );
    await screen.findByRole("heading", {
      name: "I am going to send this reply",
    });

    fireEvent.click(screen.getByRole("button", { name: "Edit reply" }));
    fireEvent.change(screen.getByLabelText("Reply subject"), {
      target: { value: "Re: Revised demo plan" },
    });
    fireEvent.change(screen.getByLabelText("Reply body"), {
      target: { value: "Updated draft body" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save and review" }));

    expect(screen.getByText("Re: Revised demo plan")).toBeInTheDocument();
    expect(screen.getByText("Updated draft body")).toBeInTheDocument();
    expect(
      screen.getByText("Draft updated. Confirm before sending."),
    ).toBeInTheDocument();
  });

  it("[critical] removes an info notification from the list once it is read", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(
      screen.getByRole("button", { name: /Invoice needs approval/ }),
    );

    const markReadBtn = screen.getByRole("button", { name: "Mark as read" });
    expect(markReadBtn).toBeInTheDocument();

    fireEvent.click(markReadBtn);

    expect(
      screen.queryByText("Invoice needs approval"),
    ).not.toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(unreadCount - 1);
    expect(screen.getByText(`${unreadCount - 1} new`)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: collapseLabel }));

    expect(
      await screen.findByRole("button", {
        name: `Open ${agentName} — ${unreadCount - 1} unread notifications`,
      }),
    ).toBeInTheDocument();
  });

  it("marks previous notification as read when clicking another notification", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(
      screen.getByRole("button", { name: /Invoice needs approval/ }),
    );
    expect(
      screen.getByRole("button", { name: "Mark as read" }),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /Meeting starts in 20 minutes/ }),
    );

    expect(
      screen.queryByText("Invoice needs approval"),
    ).not.toBeInTheDocument();
    expect(screen.getByText(`${unreadCount - 1} new`)).toBeInTheDocument();
  });
  it("[critical] empties the list and clears the badge when everything is read", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(screen.getByRole("button", { name: "Mark all read" }));

    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.getByText(/You are all caught up/)).toBeInTheDocument();
    expect(screen.getByText("All caught up")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: collapseLabel }));

    expect(
      await screen.findByRole("button", { name: `Open ${agentName}` }),
    ).toBeInTheDocument();
  });

  it("keeps read notifications reachable behind the read view", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(
      screen.getByRole("button", { name: `Show ${readCount} read` }),
    );

    expect(screen.getAllByRole("listitem")).toHaveLength(readCount);
    expect(screen.getByText("Already read")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Back" }));

    expect(screen.getAllByRole("listitem")).toHaveLength(unreadCount);
  });

  it("collapses from the panel control", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(screen.getByRole("button", { name: collapseLabel }));

    expect(
      await screen.findByRole("button", { name: openWidgetName }),
    ).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith("set_widget_expanded", {
      expanded: false,
    });
  });

  it("collapses the expanded panel when Escape is pressed", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.keyDown(window, { key: "Escape" });

    expect(
      await screen.findByRole("button", { name: openWidgetName }),
    ).toBeInTheDocument();
  });

  it("drags the window from the panel header", async () => {
    render(<App />);

    openPanel();
    const panel = await screen.findByRole("main", {
      name: panelName,
    });

    fireEvent.mouseDown(panel.querySelector(".panel-header") as HTMLElement, {
      button: 0,
    });

    expect(startDragging).toHaveBeenCalledOnce();
  });

  it("[critical] opens Settings with account cards and connects Outlook", async () => {
    startOutlookConnect.mockImplementation(async () => {
      loadConnectedAccounts.mockResolvedValue({
        outlook: {
          email: "you@company.com",
          connectedAt: "Just now",
        },
      });
      return {
        authorizeUrl:
          "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=test",
        state: "oauth-state",
        redirectUri: "http://127.0.0.1:8741/oauth/microsoft/callback",
      };
    });

    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));

    expect(
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Microsoft Outlook")).toBeInTheDocument();
    expect(screen.getByText("Microsoft Teams")).toBeInTheDocument();
    expect(screen.getAllByText("Coming soon").length).toBeGreaterThan(0);

    // Outlook is first in the catalog; Jira has its own Connect button.
    fireEvent.click(screen.getAllByRole("button", { name: "Connect" })[0]);

    expect(
      await screen.findByRole("heading", { name: "Connect your mailbox" }),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Continue with Microsoft" }),
    );

    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("open_external_url", {
        url: "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=test",
      });
      expect(screen.getByText("Connected")).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Signed in as you@company.com/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Disconnect" }),
    ).toBeInTheDocument();
  });

  it("opens Settings when the tray asks for it", async () => {
    listen.mockImplementation(async (event: string, handler: () => void) => {
      if (event === "open-settings") {
        handler();
      }

      return () => {};
    });

    render(<App />);

    expect(
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith("set_widget_expanded", {
      expanded: true,
    });
  });

  it("collapses the panel when the window loses focus", async () => {
    let focusHandler: ((event: { payload: boolean }) => void) | undefined;

    onFocusChanged.mockImplementation(async (handler) => {
      focusHandler = handler;
      return () => {};
    });

    render(<App />);
    openPanel();
    await screen.findByRole("main", { name: panelName });

    focusHandler?.({ payload: false });

    expect(
      await screen.findByRole("button", { name: openWidgetName }),
    ).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith("set_widget_expanded", {
      expanded: false,
    });
  });

  it("toggles a notification preference from Settings", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));

    const quietHours = await screen.findByRole("switch", {
      name: "Quiet hours",
    });

    expect(quietHours).not.toBeChecked();
    fireEvent.click(quietHours);
    expect(quietHours).toBeChecked();
  });

  it("shows runtime status in Settings About", async () => {
    render(<App />);
    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));

    expect(
      await screen.findByRole("heading", { name: "Runtime status" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Background service")).toBeInTheDocument();
    expect(screen.getByText("Native shell")).toBeInTheDocument();
    expect(screen.getByText("Tauri connected")).toBeInTheDocument();
  });

  it("asks to connect Jira in the Ask tab when Jira is not connected", async () => {
    render(<App />);

    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(
      await screen.findByRole("heading", { name: `Ask ${agentName}` }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Connect Jira" }));
    expect(
      await screen.findByRole("heading", { name: "Settings" }),
    ).toBeInTheDocument();
  });

  it("[critical] shows synced Jira issues in the Ask tab and opens them", async () => {
    loadWork.mockResolvedValue({
      jira: {
        status: "connected",
        account: "you@company.com",
        site: "https://example.atlassian.net",
        syncedAt: new Date().toISOString(),
        error: null,
        items: [
          {
            key: "PROJ-1",
            title: "Fix the scan",
            status: "In Progress",
            statusCategory: "in_progress",
            priority: "High",
            issueType: "Bug",
            project: "PROJ",
            sprint: "Sprint 12",
            updated: null,
            url: "https://example.atlassian.net/browse/PROJ-1",
          },
        ],
      },
    });

    render(<App />);
    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    const issue = await screen.findByRole("button", {
      name: "Open PROJ-1 in Jira: Fix the scan",
    });
    expect(screen.getByText("1 open")).toBeInTheDocument();
    fireEvent.click(issue);

    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("open_external_url", {
        url: "https://example.atlassian.net/browse/PROJ-1",
      });
    });
  });

  it("[critical] connects Jira from Settings through browser sign-in", async () => {
    startJiraConnect.mockImplementation(async () => {
      loadConnectedAccounts.mockResolvedValue({
        jira: { email: "you@company.com", connectedAt: "Just now" },
      });
      return { authorizeUrl: "https://mcp.atlassian.com/v1/authorize?x=1" };
    });

    render(<App />);
    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    await screen.findByRole("heading", { name: "Settings" });

    fireEvent.click(screen.getAllByRole("button", { name: "Connect" })[1]);

    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("open_external_url", {
        url: "https://mcp.atlassian.com/v1/authorize?x=1",
      });
      expect(
        screen.getByText("Signed in as you@company.com"),
      ).toBeInTheDocument();
    });
  });

  it("shows the Jira connect error from the sidecar", async () => {
    startJiraConnect.mockRejectedValue(new Error("Atlassian is unreachable"));

    render(<App />);
    openPanel();
    await screen.findByRole("main", { name: panelName });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    await screen.findByRole("heading", { name: "Settings" });

    fireEvent.click(screen.getAllByRole("button", { name: "Connect" })[1]);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Atlassian is unreachable",
    );
  });
});
