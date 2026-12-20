"""Unit tests for the Outlook email filter and smart triage engine."""

from __future__ import annotations

import unittest

from agentos.integrations.microsoft.filter import (
    EmailFilterSettings,
    detect_actionability,
    evaluate_email,
    is_automated_sender,
    sender_matches_list,
)


class EmailFilterTests(unittest.TestCase):
    def test_is_automated_sender(self) -> None:
        self.assertTrue(is_automated_sender("no-reply@github.com", "GitHub"))
        self.assertTrue(is_automated_sender("noreply@company.com", "Company Admin"))
        self.assertTrue(is_automated_sender("notifications@service.com", "Service"))
        self.assertTrue(is_automated_sender("billing@vendor.com", "Vendor Billing"))
        self.assertTrue(is_automated_sender("user@company.com", "Do Not Reply - System"))
        self.assertFalse(is_automated_sender("alice@mywork.com", "Alice Smith"))

    def test_sender_matches_list(self) -> None:
        vip_list = ("boss@company.com", "@keyclient.com")
        self.assertTrue(sender_matches_list("boss@company.com", vip_list))
        self.assertTrue(sender_matches_list("BOss@Company.com", vip_list))
        self.assertTrue(sender_matches_list("alice@keyclient.com", vip_list))
        self.assertFalse(sender_matches_list("someone@other.com", vip_list))

    def test_detect_actionability(self) -> None:
        p1, a1 = detect_actionability("Quick question regarding tomorrow", "Can we meet at 3pm?")
        self.assertEqual(p1, "high")
        self.assertEqual(a1, "needs_reply")

        p2, a2 = detect_actionability("Design document update", "I have updated the document with comments.")
        self.assertEqual(p2, "normal")
        self.assertEqual(a2, "informational")

    def test_evaluate_email_rejects_drafts(self) -> None:
        settings = EmailFilterSettings()
        result = evaluate_email(
            {"subject": "Test", "isDraft": True},
            settings,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "rejected:is_draft")

    def test_evaluate_email_all_mode_accepts_everything(self) -> None:
        settings = EmailFilterSettings(filter_mode="all")
        result = evaluate_email(
            {
                "subject": "Automated alert",
                "senderAddress": "noreply@alert.com",
                "inferenceClassification": "other",
                "hasUnsubscribe": True,
            },
            settings,
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.reason, "accepted:all_mode")

    def test_evaluate_email_rejects_blocked_sender(self) -> None:
        settings = EmailFilterSettings(blocked_senders=("spammer@spam.com", "@annoying.com"))
        result = evaluate_email(
            {"subject": "Buy now", "senderAddress": "spammer@spam.com"},
            settings,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "rejected:blocked_sender")

        result_domain = evaluate_email(
            {"subject": "Hello", "senderAddress": "promo@annoying.com"},
            settings,
        )
        self.assertFalse(result_domain.accepted)
        self.assertEqual(result_domain.reason, "rejected:blocked_sender")

    def test_evaluate_email_vip_sender_override(self) -> None:
        settings = EmailFilterSettings(vip_senders=("ceo@company.com",))
        result = evaluate_email(
            {
                "subject": "Update",
                "senderAddress": "ceo@company.com",
                "inferenceClassification": "other",  # even if classified as other
            },
            settings,
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.priority, "high")
        self.assertEqual(result.reason, "accepted:vip_sender")

    def test_evaluate_email_rejects_noreply(self) -> None:
        settings = EmailFilterSettings(ignore_noreply=True)
        result = evaluate_email(
            {
                "subject": "Notification",
                "senderAddress": "no-reply@github.com",
                "inferenceClassification": "focused",
            },
            settings,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "rejected:automated_sender")

    def test_evaluate_email_rejects_newsletter_header(self) -> None:
        settings = EmailFilterSettings(ignore_newsletters=True)
        result = evaluate_email(
            {
                "subject": "Weekly Tech Digest",
                "senderAddress": "editor@news.com",
                "inferenceClassification": "focused",
                "hasUnsubscribe": True,
            },
            settings,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "rejected:newsletter_or_bulk")

    def test_evaluate_email_rejects_other_inbox(self) -> None:
        settings = EmailFilterSettings(filter_mode="focused_clean")
        result = evaluate_email(
            {
                "subject": "Discount Coupon",
                "senderAddress": "store@shop.com",
                "inferenceClassification": "other",
            },
            settings,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "rejected:other_inbox")

    def test_evaluate_email_high_signal_requires_direct_to(self) -> None:
        settings = EmailFilterSettings(filter_mode="high_signal")
        # User is not in toRecipients (e.g. mass list or CC only)
        result_cc = evaluate_email(
            {
                "subject": "All team announcement",
                "senderAddress": "colleague@company.com",
                "inferenceClassification": "focused",
                "toRecipients": ["team-all@company.com"],
            },
            settings,
            user_email="me@company.com",
        )
        self.assertFalse(result_cc.accepted)
        self.assertEqual(result_cc.reason, "rejected:not_direct_recipient")

        # User is directly in To:
        result_direct = evaluate_email(
            {
                "subject": "Review request",
                "senderAddress": "colleague@company.com",
                "inferenceClassification": "focused",
                "toRecipients": ["me@company.com"],
            },
            settings,
            user_email="me@company.com",
        )
        self.assertTrue(result_direct.accepted)
        self.assertEqual(result_direct.reason, "accepted:focused_email")

    def test_evaluate_email_accepted_normal_focused(self) -> None:
        settings = EmailFilterSettings(filter_mode="focused_clean")
        result = evaluate_email(
            {
                "subject": "Q3 Planning meeting",
                "preview": "Can we meet tomorrow at 10am?",
                "senderAddress": "sarah@company.com",
                "inferenceClassification": "focused",
                "toRecipients": ["me@company.com"],
            },
            settings,
            user_email="me@company.com",
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.priority, "high")
        self.assertEqual(result.action_hint, "needs_reply")


if __name__ == "__main__":
    unittest.main()
