import { TicketIcon } from "../../components/icons";
import type { JiraIssue, JiraWork } from "../../lib/api/work";
import { formatSyncedAt } from "./formatSyncedAt";

interface WorkSummaryProps {
  jira: JiraWork;
  isRefreshing: boolean;
  onConnectJira: () => void;
  onOpenUrl: (url: string) => void;
  onRefresh: () => void;
}

const GROUPS: { category: JiraIssue["statusCategory"]; label: string }[] = [
  { category: "in_progress", label: "In progress" },
  { category: "todo", label: "To do" },
  { category: "done", label: "Done" },
];

function IssueRow({
  issue,
  onOpenUrl,
}: {
  issue: JiraIssue;
  onOpenUrl: (url: string) => void;
}) {
  const meta = [issue.issueType, issue.priority, issue.sprint]
    .filter(Boolean)
    .join(" · ");
  const content = (
    <>
      <span className="work-item__key">{issue.key}</span>
      <span className="work-item__title">{issue.title}</span>
      <span className="work-item__meta">
        <span
          className={`work-item__status work-item__status--${issue.statusCategory}`}
        >
          {issue.status}
        </span>
        {meta ? <span>{meta}</span> : null}
      </span>
    </>
  );

  return (
    <li>
      {issue.url ? (
        <button
          aria-label={`Open ${issue.key} in Jira: ${issue.title}`}
          className="work-item"
          onClick={() => onOpenUrl(issue.url as string)}
          type="button"
        >
          {content}
        </button>
      ) : (
        <div className="work-item">{content}</div>
      )}
    </li>
  );
}

export function WorkSummary({
  jira,
  isRefreshing,
  onConnectJira,
  onOpenUrl,
  onRefresh,
}: WorkSummaryProps) {
  const isConnected = jira.status === "connected";
  const needsReauth = jira.status === "needs_reauth";

  return (
    <section className="work-section" aria-labelledby="jira-work-title">
      <div className="section-heading">
        <h2 className="section-title" id="jira-work-title">
          <span className="section-badge" aria-hidden="true">
            <TicketIcon className="glyph" />
          </span>
          Jira
          {isConnected ? (
            <span className="work-count">{jira.items.length} open</span>
          ) : null}
        </h2>
        {isConnected ? (
          <button
            className="text-button"
            disabled={isRefreshing}
            onClick={onRefresh}
            type="button"
          >
            {isRefreshing ? "Refreshing…" : "Refresh"}
          </button>
        ) : null}
      </div>

      {!isConnected ? (
        <div className="work-empty">
          <p>
            {needsReauth
              ? "Your Atlassian sign-in expired."
              : "Connect Jira to see the issues assigned to you."}
          </p>
          <button
            className="secondary-button"
            onClick={onConnectJira}
            type="button"
          >
            {needsReauth ? "Reconnect Jira" : "Connect Jira"}
          </button>
        </div>
      ) : (
        <>
          <p className="work-sync">
            {formatSyncedAt(jira.syncedAt)}
            {jira.error ? (
              <span className="work-sync__error" role="status">
                {" "}
                · {jira.error}
              </span>
            ) : null}
          </p>
          {jira.items.length === 0 ? (
            <p className="empty-state">
              {jira.syncedAt
                ? "No open issues assigned to you."
                : "Loading your issues…"}
            </p>
          ) : (
            GROUPS.map(({ category, label }) => {
              const issues = jira.items.filter(
                (issue) => issue.statusCategory === category,
              );
              if (issues.length === 0) {
                return null;
              }
              return (
                <div className="work-group" key={category}>
                  <h3 className="work-group__title">
                    {label} <span>{issues.length}</span>
                  </h3>
                  <ul className="work-list">
                    {issues.map((issue) => (
                      <IssueRow
                        issue={issue}
                        key={issue.key}
                        onOpenUrl={onOpenUrl}
                      />
                    ))}
                  </ul>
                </div>
              );
            })
          )}
        </>
      )}
    </section>
  );
}
