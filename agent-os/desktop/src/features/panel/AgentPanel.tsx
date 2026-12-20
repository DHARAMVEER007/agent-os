import type { MouseEvent as ReactMouseEvent } from "react";
import { useState } from "react";

import {
  BellIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  GearIcon,
  GridIcon,
  MinusIcon,
  SparkleIcon,
} from "../../components/icons";
import { startWindowDrag } from "../../lib/tauri/widgetWindow";
import { ApprovalScreen } from "../approvals/ApprovalScreen";
import { WorkSummary } from "../ask/WorkSummary";
import type { WorkSnapshot } from "../../lib/api/work";
import { emptyWork } from "../../lib/api/work";
import { iconFor, toneFor } from "../notifications/appearance";
import type {
  AgentNotification,
  ReplyDraft,
} from "../notifications/mockNotifications";
import {
  requiresReplyApproval,
  selectRead,
  selectUnread,
} from "../notifications/mockNotifications";
import { SettingsPanel } from "../settings/SettingsPanel";
import type {
  AccountId,
  ConnectedAccount,
  DesktopPreferences,
  EmailFilterSettings,
  NotificationPreferences,
} from "../settings/settingsModel";

export type PanelTab = "activity" | "ask" | "settings";

interface AgentPanelProps {
  activeTab: PanelTab;
  agentName: string;
  connectedAccounts: Partial<Record<AccountId, ConnectedAccount>>;
  desktopPreferences: DesktopPreferences;
  emailFilterSettings?: EmailFilterSettings;
  isRefreshingWork?: boolean;
  jiraError?: string | null;
  notificationPreferences: NotificationPreferences;
  notifications: AgentNotification[];
  onCollapse: () => void;
  onConnectJira?: () => void | Promise<void>;
  onConnectOutlook: () => void | Promise<void>;
  onDesktopChange: (next: DesktopPreferences) => void;
  onDisconnectJira?: () => void;
  onDisconnectOutlook: () => void;
  onEmailFilterChange?: (next: EmailFilterSettings) => void;
  onClearRead: () => void;
  onMarkAllRead: () => void;
  onMarkRead: (id: number) => void;
  onNotificationChange: (next: NotificationPreferences) => void;
  onOpenUrl?: (url: string) => void;
  onRefreshWork?: () => void;
  onSaveReplyDraft: (
    id: number,
    draft: Pick<ReplyDraft, "subject" | "draftBody">,
  ) => void;
  onTabChange: (tab: PanelTab) => void;
  outlookError?: string | null;
  productVersion: string;
  unreadCount: number;
  work?: WorkSnapshot;
}

export function AgentPanel({
  activeTab,
  agentName,
  connectedAccounts,
  desktopPreferences,
  emailFilterSettings,
  isRefreshingWork = false,
  jiraError = null,
  notificationPreferences,
  notifications,
  onCollapse,
  onConnectJira,
  onConnectOutlook,
  onDesktopChange,
  onDisconnectJira,
  onDisconnectOutlook,
  onEmailFilterChange,
  onClearRead,
  onMarkAllRead,
  onMarkRead,
  onNotificationChange,
  onOpenUrl = () => {},
  onRefreshWork = () => {},
  onSaveReplyDraft,
  onTabChange,
  outlookError = null,
  productVersion,
  unreadCount,
  work = emptyWork,
}: AgentPanelProps) {
  const [isShowingRead, setIsShowingRead] = useState(false);
  const [approvalId, setApprovalId] = useState<number | null>(null);
  const [inspectedId, setInspectedId] = useState<number | null>(null);

  const read = selectRead(notifications);
  const visible = isShowingRead ? read : selectUnread(notifications);
  const approvalCandidate =
    approvalId === null
      ? undefined
      : notifications.find((notification) => notification.id === approvalId);
  const approvalNotification =
    approvalCandidate && requiresReplyApproval(approvalCandidate)
      ? approvalCandidate
      : undefined;

  function dragFromHeader(event: ReactMouseEvent<HTMLElement>) {
    if (event.button === 0) {
      startWindowDrag();
    }
  }

  function handleNotificationClick(notification: AgentNotification) {
    if (inspectedId === notification.id) {
      setInspectedId(null);
      return;
    }

    // If another notification was previously inspected and unread, mark it as read!
    // This triggers the Outlook read sync as well.
    if (inspectedId !== null) {
      const prev = notifications.find((n) => n.id === inspectedId);
      if (prev && !prev.isRead) {
        onMarkRead(prev.id);
      }
    }

    if (requiresReplyApproval(notification)) {
      setInspectedId(null);
      setApprovalId(notification.id);
      return;
    }

    setInspectedId(notification.id);
  }

  function handleMarkInspectedRead(id: number) {
    onMarkRead(id);
    setInspectedId(null);
  }

  function finishApproval(id: number) {
    onMarkRead(id);
    setApprovalId(null);
    setInspectedId(null);
  }

  return (
    <main className="agent-panel" aria-label={`${agentName} assistant panel`}>
      <header className="panel-header" onMouseDown={dragFromHeader}>
        <div className="panel-identity">
          <img
            alt=""
            className="panel-robot"
            draggable={false}
            src="/chatbot.png"
          />
          <div>
            <p className="panel-eyebrow">Desktop companion</p>
            <h1>{agentName}</h1>
          </div>
        </div>
        <button
          aria-label={`Collapse ${agentName}`}
          className="icon-button"
          onClick={onCollapse}
          onMouseDown={(event) => event.stopPropagation()}
          type="button"
        >
          <MinusIcon className="glyph" />
        </button>
      </header>

      {activeTab === "activity" &&
        (approvalNotification ? (
          <ApprovalScreen
            agentName={agentName}
            notification={approvalNotification}
            onApprove={() => finishApproval(approvalNotification.id)}
            onBack={() => setApprovalId(null)}
            onReject={() => finishApproval(approvalNotification.id)}
            onSaveEdit={(draft) =>
              onSaveReplyDraft(approvalNotification.id, draft)
            }
          />
        ) : (
          <>
            <section className="panel-intro" aria-labelledby="greeting">
              <div>
                <p className="panel-eyebrow">Good afternoon</p>
                <h2 id="greeting">What needs your attention</h2>
              </div>
              <span className="status-pill">
                {unreadCount > 0 ? `${unreadCount} new` : "All caught up"}
              </span>
            </section>

            <section
              className="notifications"
              aria-labelledby="notifications-title"
            >
              <div className="section-heading">
                <h2 className="section-title" id="notifications-title">
                  <span className="section-badge" aria-hidden="true">
                    <BellIcon className="glyph" />
                  </span>
                  {isShowingRead ? "Already read" : "Needs attention"}
                </h2>
                {isShowingRead ? (
                  <span className="section-heading__actions">
                    <button
                      className="text-button"
                      onClick={() => {
                        setInspectedId(null);
                        setIsShowingRead(false);
                      }}
                      type="button"
                    >
                      Back
                    </button>
                    {read.length > 0 ? (
                      <button
                        className="text-button"
                        onClick={() => {
                          setInspectedId(null);
                          onClearRead();
                        }}
                        type="button"
                      >
                        Clear read
                      </button>
                    ) : null}
                  </span>
                ) : (
                  <button
                    className="text-button"
                    disabled={unreadCount === 0}
                    onClick={() => {
                      setInspectedId(null);
                      onMarkAllRead();
                    }}
                    type="button"
                  >
                    Mark all read
                  </button>
                )}
              </div>

              {visible.length === 0 ? (
                <p className="empty-state">
                  {isShowingRead
                    ? "Nothing has been read yet."
                    : "You are all caught up. New activity will appear here."}
                </p>
              ) : (
                <ul className="notification-list">
                  {visible.map((notification) => {
                    const SourceIcon = iconFor(notification.source);
                    const isInspected = inspectedId === notification.id;

                    return (
                      <li key={notification.id}>
                        <div
                          aria-expanded={isInspected}
                          className={`notification-card tone-${toneFor(notification)}${
                            notification.isRead
                              ? " notification-card--read"
                              : ""
                          }${isInspected ? " notification-card--inspected" : ""}`}
                          onClick={() => handleNotificationClick(notification)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              handleNotificationClick(notification);
                            }
                          }}
                          role="button"
                          tabIndex={0}
                        >
                          <span
                            className="notification-icon"
                            aria-hidden="true"
                          >
                            <SourceIcon className="glyph" />
                          </span>
                          <span className="notification-copy">
                            <span className="notification-source">
                              {notification.source}
                            </span>
                            <span className="notification-title">
                              {notification.title}
                            </span>
                            <span className="notification-detail">
                              {notification.detail}
                            </span>
                          </span>
                          <span className="notification-side">
                            <time>{notification.time}</time>
                            {!notification.isRead && (
                              <span
                                className="notification-dot"
                                aria-hidden="true"
                              />
                            )}
                          </span>
                          {isInspected && (
                            <div className="notification-actions">
                              {requiresReplyApproval(notification) && (
                                <button
                                  className="primary-button notification-action-btn"
                                  onClick={(event) => {
                                    event.stopPropagation();
                                    setInspectedId(null);
                                    setApprovalId(notification.id);
                                  }}
                                  type="button"
                                >
                                  Review draft
                                </button>
                              )}
                              {!notification.isRead ? (
                                <button
                                  className="text-button notification-action-btn"
                                  onClick={(event) => {
                                    event.stopPropagation();
                                    handleMarkInspectedRead(notification.id);
                                  }}
                                  type="button"
                                >
                                  Mark as read
                                </button>
                              ) : (
                                <button
                                  className="text-button notification-action-btn"
                                  onClick={(event) => {
                                    event.stopPropagation();
                                    setInspectedId(null);
                                  }}
                                  type="button"
                                >
                                  Close
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {(isShowingRead || read.length > 0) && (
              <div className="panel-footer">
                <button
                  className="pill-button"
                  onClick={() => {
                    setInspectedId(null);
                    setIsShowingRead(!isShowingRead);
                  }}
                  type="button"
                >
                  {isShowingRead ? "Hide read" : `Show ${read.length} read`}
                  {isShowingRead ? (
                    <ChevronUpIcon className="glyph" />
                  ) : (
                    <ChevronDownIcon className="glyph" />
                  )}
                </button>
              </div>
            )}
          </>
        ))}

      {activeTab === "ask" && (
        <section className="ask-panel" aria-labelledby="ask-title">
          <div className="panel-intro">
            <div>
              <p className="panel-eyebrow">Conversation</p>
              <h2 id="ask-title">Ask {agentName}</h2>
            </div>
          </div>
          <div className="ask-scroll">
            <WorkSummary
              isRefreshing={isRefreshingWork}
              jira={work.jira}
              onConnectJira={() => onTabChange("settings")}
              onOpenUrl={onOpenUrl}
              onRefresh={onRefreshWork}
            />
            <p className="empty-state">
              Chat with {agentName} about this work arrives in a later update.
            </p>
          </div>
        </section>
      )}

      {activeTab === "settings" && (
        <SettingsPanel
          agentName={agentName}
          connectedAccounts={connectedAccounts}
          desktopPreferences={desktopPreferences}
          emailFilterSettings={emailFilterSettings}
          notificationPreferences={notificationPreferences}
          jiraError={jiraError}
          onConnectJira={onConnectJira}
          onConnectOutlook={onConnectOutlook}
          onDesktopChange={onDesktopChange}
          onDisconnectJira={onDisconnectJira}
          onDisconnectOutlook={onDisconnectOutlook}
          onEmailFilterChange={onEmailFilterChange}
          onNotificationChange={onNotificationChange}
          outlookError={outlookError}
          productVersion={productVersion}
        />
      )}

      <nav className="panel-nav" aria-label={`${agentName} sections`}>
        <button
          aria-current={activeTab === "activity" ? "page" : undefined}
          className={
            activeTab === "activity" ? "nav-item nav-item--active" : "nav-item"
          }
          onClick={() => onTabChange("activity")}
          type="button"
        >
          <GridIcon className="glyph" />
          Activity
        </button>
        <button
          aria-current={activeTab === "ask" ? "page" : undefined}
          className={
            activeTab === "ask" ? "nav-item nav-item--active" : "nav-item"
          }
          onClick={() => onTabChange("ask")}
          type="button"
        >
          <SparkleIcon className="glyph" />
          Ask
        </button>
        <button
          aria-current={activeTab === "settings" ? "page" : undefined}
          className={
            activeTab === "settings" ? "nav-item nav-item--active" : "nav-item"
          }
          onClick={() => onTabChange("settings")}
          type="button"
        >
          <GearIcon className="glyph" />
          Settings
        </button>
      </nav>
    </main>
  );
}
