import { useCallback, useEffect, useRef, useState } from "react";

import {
  countUnread,
  markAllRead,
  markRead,
  mockNotifications,
  updateReplyDraft,
} from "../features/notifications/mockNotifications";
import type {
  AgentNotification,
  ReplyDraft,
} from "../features/notifications/mockNotifications";
import type { PanelTab } from "../features/panel/AgentPanel";
import { AgentPanel } from "../features/panel/AgentPanel";
import {
  initialConnectedAccounts,
  initialDesktopPreferences,
  initialEmailFilterSettings,
  initialNotificationPreferences,
} from "../features/settings/settingsModel";
import type {
  AccountId,
  ConnectedAccount,
  DesktopPreferences,
  EmailFilterSettings,
  NotificationPreferences,
} from "../features/settings/settingsModel";
import { FloatingWidget } from "../features/widget/FloatingWidget";
import {
  disconnectJiraRemote,
  disconnectOutlookRemote,
  loadConnectedAccounts,
  startJiraConnect,
  startOutlookConnect,
} from "../lib/api/accounts";
import {
  clearReadNotificationsRemote,
  loadNotifications,
  markAllNotificationsReadRemote,
  markNotificationReadRemote,
  saveReplyDraftRemote,
  subscribeToNotificationEvents,
} from "../lib/api/notifications";
import {
  loadEmailFilterSettings,
  saveEmailFilterSettingsRemote,
} from "../lib/api/settings";
import type { WorkSnapshot } from "../lib/api/work";
import { emptyWork, loadWork, refreshWorkRemote } from "../lib/api/work";
import { openExternalUrl } from "../lib/tauri/runtime";
import {
  onOpenSettingsRequest,
  onWindowBlur,
  setWidgetExpanded,
} from "../lib/tauri/widgetWindow";

/// The assistant the user talks to. AgentOS stays the name of the product and
/// the application bundle.
const AGENT_NAME = "Rajveer";
const PRODUCT_VERSION = "0.1.0";

const ACCOUNT_EVENT_TYPES = new Set([
  "account.connected",
  "account.disconnected",
  "service.ready",
]);

const WORK_EVENT_TYPES = new Set([
  "work.updated",
  "account.connected",
  "account.disconnected",
  "service.ready",
]);

/// Browser sign-in can take a while; poll accounts this long before giving up.
const SIGN_IN_POLL_ATTEMPTS = 90;
const SIGN_IN_POLL_MS = 2000;

export function App() {
  const [isExpanded, setIsExpanded] = useState(false);
  const [activeTab, setActiveTab] = useState<PanelTab>("activity");
  const [notifications, setNotifications] =
    useState<AgentNotification[]>(mockNotifications);
  const [connectedAccounts, setConnectedAccounts] = useState(
    initialConnectedAccounts,
  );
  const [outlookError, setOutlookError] = useState<string | null>(null);
  const [notificationPreferences, setNotificationPreferences] = useState(
    initialNotificationPreferences,
  );
  const [desktopPreferences, setDesktopPreferences] = useState(
    initialDesktopPreferences,
  );
  const [emailFilterSettings, setEmailFilterSettings] =
    useState<EmailFilterSettings>(initialEmailFilterSettings);
  const [work, setWork] = useState<WorkSnapshot>(emptyWork);
  const [isRefreshingWork, setIsRefreshingWork] = useState(false);
  const [jiraError, setJiraError] = useState<string | null>(null);
  const jiraErrorRef = useRef<string | null>(null);
  const unreadCount = countUnread(notifications);

  const refreshAccounts = useCallback(async () => {
    const accounts = await loadConnectedAccounts();
    setConnectedAccounts(accounts);
  }, []);

  useEffect(() => {
    let cancelled = false;

    void loadNotifications().then((items) => {
      if (!cancelled) {
        setNotifications(items);
      }
    });

    void loadConnectedAccounts().then((accounts) => {
      if (!cancelled) {
        setConnectedAccounts(accounts);
      }
    });

    void loadWork().then((snapshot) => {
      if (!cancelled && snapshot) {
        setWork(snapshot);
      }
    });

    void loadEmailFilterSettings().then((filterSettings) => {
      if (!cancelled) {
        setEmailFilterSettings(filterSettings);
      }
    });

    const unsubscribe = subscribeToNotificationEvents((event) => {
      if (ACCOUNT_EVENT_TYPES.has(event.type)) {
        void loadConnectedAccounts().then((accounts) => {
          if (!cancelled) {
            setConnectedAccounts(accounts);
            if (event.type === "account.connected") {
              setOutlookError(null);
            }
          }
        });
      }

      if (event.type === "account.error" && event.provider === "jira") {
        const message =
          typeof event.message === "string"
            ? event.message
            : "Jira connection failed.";
        jiraErrorRef.current = message;
        setJiraError(message);
      }

      if (
        event.type === "account.connected" &&
        event.provider === "jira" &&
        !cancelled
      ) {
        jiraErrorRef.current = null;
        setJiraError(null);
      }

      if (WORK_EVENT_TYPES.has(event.type)) {
        void loadWork().then((snapshot) => {
          if (!cancelled && snapshot) {
            setWork(snapshot);
          }
        });
      }

      if (event.type === "settings.updated" && "emailFilter" in event) {
        const payload = event as { emailFilter?: Partial<EmailFilterSettings> };
        if (payload.emailFilter) {
          setEmailFilterSettings((current) => ({
            ...current,
            ...payload.emailFilter,
          }));
        }
      }

      if (
        event.type === "notification.created" ||
        event.type === "notification.updated" ||
        event.type === "unread_count.changed" ||
        event.type === "service.ready"
      ) {
        void loadNotifications().then((items) => {
          if (!cancelled) {
            setNotifications(items);
          }
        });
      }
    });

    return () => {
      cancelled = true;
      unsubscribe();
    };
  }, []);

  const changeExpandedState = useCallback(async (expanded: boolean) => {
    await setWidgetExpanded(expanded);
    setIsExpanded(expanded);
  }, []);

  const openSettingsTab = useCallback(async () => {
    await setWidgetExpanded(true);
    setIsExpanded(true);
    setActiveTab("settings");
  }, []);

  useEffect(() => {
    if (!isExpanded) {
      return;
    }

    function collapseOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        void changeExpandedState(false);
      }
    }

    window.addEventListener("keydown", collapseOnEscape);
    return () => window.removeEventListener("keydown", collapseOnEscape);
  }, [changeExpandedState, isExpanded]);

  useEffect(() => {
    if (!isExpanded) {
      return;
    }

    let disposed = false;
    let unsubscribe = () => {};

    void onWindowBlur(() => {
      void changeExpandedState(false);
    }).then((stop) => {
      if (disposed) {
        stop();
        return;
      }

      unsubscribe = stop;
    });

    return () => {
      disposed = true;
      unsubscribe();
    };
  }, [changeExpandedState, isExpanded]);

  useEffect(() => {
    let disposed = false;
    let unsubscribe = () => {};

    void onOpenSettingsRequest(() => {
      void openSettingsTab();
    }).then((stop) => {
      if (disposed) {
        stop();
        return;
      }

      unsubscribe = stop;
    });

    return () => {
      disposed = true;
      unsubscribe();
    };
  }, [openSettingsTab]);

  async function handleConnectOutlook() {
    setOutlookError(null);
    try {
      const started = await startOutlookConnect();
      await openExternalUrl(started.authorizeUrl);

      const immediate = await loadConnectedAccounts();
      if (immediate.outlook) {
        setConnectedAccounts(immediate);
        setOutlookError(null);
        return;
      }

      for (let attempt = 0; attempt < 45; attempt += 1) {
        await new Promise((resolve) => {
          window.setTimeout(resolve, 2000);
        });
        const accounts = await loadConnectedAccounts();
        if (accounts.outlook) {
          setConnectedAccounts(accounts);
          setOutlookError(null);
          return;
        }
      }
    } catch (error) {
      const message =
        error instanceof Error
          ? error.message
          : "Could not start Outlook connection.";
      setOutlookError(message);
      throw error;
    }
  }

  async function handleDisconnectOutlook() {
    setOutlookError(null);
    setConnectedAccounts((current) => {
      const next: Partial<Record<AccountId, ConnectedAccount>> = {
        ...current,
      };
      delete next.outlook;
      return next;
    });
    const ok = await disconnectOutlookRemote();
    if (!ok) {
      await refreshAccounts();
      setOutlookError("Could not disconnect Outlook. Try again.");
      return;
    }
    await refreshAccounts();
  }

  async function handleConnectJira() {
    setJiraError(null);
    jiraErrorRef.current = null;
    try {
      const started = await startJiraConnect();
      await openExternalUrl(started.authorizeUrl);

      for (let attempt = 0; attempt < SIGN_IN_POLL_ATTEMPTS; attempt += 1) {
        const accounts = await loadConnectedAccounts();
        if (accounts.jira) {
          setConnectedAccounts(accounts);
          setJiraError(null);
          return;
        }
        if (jiraErrorRef.current) {
          return;
        }
        await new Promise((resolve) => {
          window.setTimeout(resolve, SIGN_IN_POLL_MS);
        });
      }
      setJiraError("Jira sign-in did not finish. Try Connect again.");
    } catch (error) {
      const message =
        error instanceof Error
          ? error.message
          : "Could not start Jira connection.";
      setJiraError(message);
      throw error;
    }
  }

  async function handleDisconnectJira() {
    setJiraError(null);
    setConnectedAccounts((current) => {
      const next: Partial<Record<AccountId, ConnectedAccount>> = {
        ...current,
      };
      delete next.jira;
      return next;
    });
    setWork(emptyWork);
    const ok = await disconnectJiraRemote();
    if (!ok) {
      setJiraError("Could not disconnect Jira. Try again.");
    }
    await refreshAccounts();
  }

  async function handleRefreshWork() {
    setIsRefreshingWork(true);
    try {
      const snapshot = await refreshWorkRemote();
      if (snapshot) {
        setWork(snapshot);
      }
    } finally {
      setIsRefreshingWork(false);
    }
  }

  async function handleMarkRead(id: number) {
    setNotifications((current) => markRead(current, id));
    const remote = await markNotificationReadRemote(id);
    if (remote) {
      setNotifications(remote);
    }
  }

  async function handleMarkAllRead() {
    setNotifications(markAllRead);
    const remote = await markAllNotificationsReadRemote();
    if (remote) {
      setNotifications(remote);
    }
  }

  async function handleClearRead() {
    setNotifications((current) => current.filter((item) => !item.isRead));
    const remote = await clearReadNotificationsRemote();
    if (remote) {
      setNotifications(remote);
    }
  }

  async function handleSaveReplyDraft(
    id: number,
    draft: Pick<ReplyDraft, "subject" | "draftBody">,
  ) {
    setNotifications((current) => updateReplyDraft(current, id, draft));
    const remote = await saveReplyDraftRemote(id, draft);
    if (remote) {
      setNotifications(remote);
    }
  }

  async function handleEmailFilterChange(next: EmailFilterSettings) {
    setEmailFilterSettings(next);
    const remote = await saveEmailFilterSettingsRemote(next);
    if (remote) {
      setEmailFilterSettings(remote);
    }
  }

  if (isExpanded) {
    return (
      <AgentPanel
        activeTab={activeTab}
        agentName={AGENT_NAME}
        connectedAccounts={connectedAccounts}
        desktopPreferences={desktopPreferences}
        emailFilterSettings={emailFilterSettings}
        isRefreshingWork={isRefreshingWork}
        jiraError={jiraError}
        notificationPreferences={notificationPreferences}
        notifications={notifications}
        onCollapse={() => void changeExpandedState(false)}
        onConnectJira={() => handleConnectJira()}
        onConnectOutlook={() => handleConnectOutlook()}
        onDesktopChange={(next: DesktopPreferences) =>
          setDesktopPreferences(next)
        }
        onDisconnectJira={() => void handleDisconnectJira()}
        onDisconnectOutlook={() => void handleDisconnectOutlook()}
        onEmailFilterChange={(next) => void handleEmailFilterChange(next)}
        onClearRead={() => void handleClearRead()}
        onMarkAllRead={() => void handleMarkAllRead()}
        onMarkRead={(id) => void handleMarkRead(id)}
        onNotificationChange={(next: NotificationPreferences) =>
          setNotificationPreferences(next)
        }
        onOpenUrl={(url) => void openExternalUrl(url)}
        onRefreshWork={() => void handleRefreshWork()}
        onSaveReplyDraft={(id, draft) => void handleSaveReplyDraft(id, draft)}
        onTabChange={setActiveTab}
        outlookError={outlookError}
        productVersion={PRODUCT_VERSION}
        unreadCount={unreadCount}
        work={work}
      />
    );
  }

  return (
    <FloatingWidget
      agentName={AGENT_NAME}
      onOpen={() => void changeExpandedState(true)}
      unreadCount={unreadCount}
    />
  );
}
