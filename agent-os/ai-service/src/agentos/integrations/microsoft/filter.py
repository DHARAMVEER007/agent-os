"""Email filter and smart triage engine for Outlook incoming messages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Automated sender prefixes
AUTOMATED_SENDER_PREFIXES = (
    "no-reply@",
    "noreply@",
    "donotreply@",
    "do-not-reply@",
    "mailer-daemon@",
    "postmaster@",
    "notifications@",
    "notification@",
    "alerts@",
    "alert@",
    "updates@",
    "newsletter@",
    "marketing@",
    "promo@",
    "billing@",
    "receipts@",
    "digest@",
    "support@",
    "info@",
)

# Automated sender name keywords
AUTOMATED_NAME_KEYWORDS = (
    "no reply",
    "do not reply",
    "notification",
    "automated",
    "newsletter",
    "mailer daemon",
)

# Keywords suggesting actionability or replies
ACTION_KEYWORDS = (
    "can we meet",
    "can you review",
    "please review",
    "review requested",
    "let me know",
    "quick question",
    "schedule a",
    "approval needed",
    "needs approval",
    "action required",
    "what do you think",
    "when are you free",
)


@dataclass(frozen=True)
class EmailFilterSettings:
    """User-configurable settings for email filtering and triage."""

    filter_mode: str = "focused_clean"  # "focused_clean", "high_signal", "vip_only", "all"
    ignore_noreply: bool = True
    ignore_newsletters: bool = True
    require_direct_to: bool = False
    only_unread: bool = False
    vip_senders: tuple[str, ...] = field(default_factory=tuple)
    blocked_senders: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EmailFilterSettings:
        vip = tuple(
            str(x).strip().lower()
            for x in data.get("vipSenders", data.get("vip_senders", []))
            if str(x).strip()
        )
        blocked = tuple(
            str(x).strip().lower()
            for x in data.get("blockedSenders", data.get("blocked_senders", []))
            if str(x).strip()
        )
        return cls(
            filter_mode=str(
                data.get("filterMode", data.get("filter_mode", "focused_clean"))
            ),
            ignore_noreply=bool(
                data.get("ignoreNoreply", data.get("ignore_noreply", True))
            ),
            ignore_newsletters=bool(
                data.get("ignoreNewsletters", data.get("ignore_newsletters", True))
            ),
            require_direct_to=bool(
                data.get("requireDirectTo", data.get("require_direct_to", False))
            ),
            only_unread=bool(
                data.get("onlyUnread", data.get("only_unread", False))
            ),
            vip_senders=vip,
            blocked_senders=blocked,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "filterMode": self.filter_mode,
            "ignoreNoreply": self.ignore_noreply,
            "ignoreNewsletters": self.ignore_newsletters,
            "requireDirectTo": self.require_direct_to,
            "onlyUnread": self.only_unread,
            "vipSenders": list(self.vip_senders),
            "blockedSenders": list(self.blocked_senders),
        }


@dataclass(frozen=True)
class EmailFilterResult:
    """Evaluation result for an email message."""

    accepted: bool
    reason: str
    priority: str = "normal"  # "high", "normal", "low"
    action_hint: str = "none"  # "needs_reply", "informational", "none"


def is_automated_sender(sender_address: str, sender_name: str) -> bool:
    """Detect if the sender is an automated robot, bot, or broadcast sender."""
    address_lower = sender_address.strip().lower()
    for prefix in AUTOMATED_SENDER_PREFIXES:
        if address_lower.startswith(prefix):
            return True

    name_lower = sender_name.strip().lower()
    for keyword in AUTOMATED_NAME_KEYWORDS:
        if keyword in name_lower:
            return True

    return False


def sender_matches_list(sender_address: str, target_list: tuple[str, ...]) -> bool:
    """Match sender against exact email addresses or domain wildcards (@domain.com)."""
    address_lower = sender_address.strip().lower()
    for item in target_list:
        pattern = item.strip().lower()
        if not pattern:
            continue
        if pattern.startswith("@"):
            if address_lower.endswith(pattern):
                return True
        elif address_lower == pattern:
            return True
    return False


def detect_actionability(subject: str, preview: str) -> tuple[str, str]:
    """Detect if the email appears actionable or asks a question."""
    content = f"{subject} {preview}".lower()

    if "?" in content or any(kw in content for kw in ACTION_KEYWORDS):
        return ("high", "needs_reply")

    return ("normal", "informational")


def evaluate_email(
    message: dict[str, Any],
    settings: EmailFilterSettings,
    user_email: str | None = None,
) -> EmailFilterResult:
    """Evaluate whether an Outlook email should trigger a desktop notification."""
    sender_address = str(message.get("senderAddress") or "").strip().lower()
    sender_name = str(message.get("senderName") or "").strip()
    subject = str(message.get("subject") or "")
    preview = str(message.get("preview") or "")
    is_draft = bool(message.get("isDraft"))
    is_read = bool(message.get("isRead"))
    importance = str(message.get("importance") or "normal").lower()
    inference_classification = str(
        message.get("inferenceClassification") or "focused"
    ).lower()
    to_recipients = [r.lower() for r in message.get("toRecipients") or []]
    has_unsubscribe = bool(message.get("hasUnsubscribe"))
    is_auto_submitted = bool(message.get("isAutoSubmitted"))

    # Never surface drafts
    if is_draft:
        return EmailFilterResult(accepted=False, reason="rejected:is_draft")

    # Mode: all (unfiltered, except drafts)
    if settings.filter_mode == "all":
        priority, action_hint = detect_actionability(subject, preview)
        if importance == "high":
            priority = "high"
        return EmailFilterResult(
            accepted=True,
            reason="accepted:all_mode",
            priority=priority,
            action_hint=action_hint,
        )

    # Check Blocklist first
    if sender_matches_list(sender_address, settings.blocked_senders):
        return EmailFilterResult(accepted=False, reason="rejected:blocked_sender")

    # Check VIP / Whitelist - VIP always accepted with high priority
    if sender_matches_list(sender_address, settings.vip_senders):
        _, action_hint = detect_actionability(subject, preview)
        return EmailFilterResult(
            accepted=True,
            reason="accepted:vip_sender",
            priority="high",
            action_hint=action_hint,
        )

    # Check unread requirement
    if settings.only_unread and is_read:
        return EmailFilterResult(accepted=False, reason="rejected:already_read")

    # Check automated / no-reply senders
    if settings.ignore_noreply and is_automated_sender(sender_address, sender_name):
        return EmailFilterResult(accepted=False, reason="rejected:automated_sender")

    # Check newsletters and mass mailings
    if settings.ignore_newsletters and (has_unsubscribe or is_auto_submitted):
        return EmailFilterResult(accepted=False, reason="rejected:newsletter_or_bulk")

    # Check VIP-only mode
    if settings.filter_mode == "vip_only":
        if importance == "high":
            return EmailFilterResult(
                accepted=True,
                reason="accepted:high_importance_override",
                priority="high",
            )
        return EmailFilterResult(accepted=False, reason="rejected:not_vip")

    # Check Focused vs Other (for "focused_clean" and "high_signal")
    if settings.filter_mode in {"focused_clean", "high_signal"}:
        if inference_classification == "other" and importance != "high":
            return EmailFilterResult(accepted=False, reason="rejected:other_inbox")

    # Check Direct recipient requirement (user must be in To:)
    is_direct_to = False
    if user_email:
        user_email_clean = user_email.strip().lower()
        is_direct_to = user_email_clean in to_recipients

    if settings.require_direct_to or settings.filter_mode == "high_signal":
        if user_email and not is_direct_to and importance != "high":
            return EmailFilterResult(
                accepted=False,
                reason="rejected:not_direct_recipient",
            )

    # Passed all filters
    priority, action_hint = detect_actionability(subject, preview)
    if importance == "high":
        priority = "high"

    return EmailFilterResult(
        accepted=True,
        reason="accepted:focused_email",
        priority=priority,
        action_hint=action_hint,
    )
