"""Tests for participants, attachments, action items, deadlines, and questions."""

from __future__ import annotations

from email.message import EmailMessage

from mbox_thread_digest.extractor import (
    extract_action_items,
    extract_attachments,
    extract_participants,
    extract_questions,
)
from mbox_thread_digest.parser import parse_email_message
from mbox_thread_digest.threading import build_threads


def _parsed(
    *,
    mid: str,
    sender: str,
    to: str,
    date: str,
    body: str,
    subject: str = "Release Readiness",
    in_reply_to: str | None = None,
    references: str | None = None,
    cc: str | None = None,
):
    msg = EmailMessage()
    msg["Message-ID"] = mid
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Date"] = date
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    return parse_email_message(msg)


def test_extract_action_items_owners_and_deadlines() -> None:
    m1 = _parsed(
        mid="<a1@example.com>",
        sender="Nadia <nadia@example.com>",
        to="Sam <sam@example.com>",
        date="Mon, 11 May 2026 09:00:00 +0000",
        body=(
            "ACTION: Rotate the staging signing keys by 2026-05-15.\n"
            "- Please share the load-test benchmark report before Friday.\n"
            "I will update the runbook by EOD.\n"
            "Assigned to Priya: verify TLS certificate renewal within 24 hours.\n"
        ),
    )

    items, deadlines = extract_action_items([m1])
    assert len(items) == 4
    assert len(deadlines) == 4

    by_text = {item.text: item for item in items}
    assert any(item.deadline == "2026-05-15" for item in items)
    assert any(item.deadline == "Friday" and item.owner == "Sam" for item in items)
    assert any(item.deadline == "EOD" and item.owner == "Nadia" for item in items)
    assert any(item.owner == "Priya" and item.deadline == "within 24 hours" for item in items)
    assert len(by_text) == 4


def test_extract_questions_distinguishes_resolved_and_unresolved() -> None:
    m1 = _parsed(
        mid="<q1@example.com>",
        sender="Elena <elena@example.com>",
        to="Devon <devon@example.com>",
        date="Tue, 12 May 2026 09:00:00 +0000",
        body=(
            "How are you?\n"
            "Should we enable Brotli compression on the API gateway?\n"
            "Do we have budget approval for the EU failover cluster?\n"
        ),
    )
    m2 = _parsed(
        mid="<q2@example.com>",
        sender="Devon <devon@example.com>",
        to="Elena <elena@example.com>",
        date="Tue, 12 May 2026 10:00:00 +0000",
        in_reply_to="<q1@example.com>",
        references="<q1@example.com>",
        body=(
            "Yes, we confirmed Brotli compression is enabled on the API gateway.\n"
            "Still waiting on finance for the other item.\n"
        ),
    )

    threads = build_threads([m1, m2])
    unresolved, resolved = extract_questions(threads[0].messages, threads[0].roots)

    # Trivial greeting "How are you?" must be filtered out.
    all_q_texts = [q.text for q in (*unresolved, *resolved)]
    assert "How are you?" not in all_q_texts

    assert len(resolved) == 1
    assert "Brotli compression" in resolved[0].text
    assert resolved[0].resolved is True
    assert resolved[0].resolved_by_message_id == "<q2@example.com>"

    assert len(unresolved) == 1
    assert "EU failover cluster" in unresolved[0].text
    assert unresolved[0].resolved is False


def test_extract_participants_and_attachments() -> None:
    msg1 = EmailMessage()
    msg1["Message-ID"] = "<p1@example.com>"
    msg1["Subject"] = "Audit Packet"
    msg1["From"] = "Alice <alice@example.com>"
    msg1["To"] = "Bob <bob@example.com>"
    msg1["Cc"] = "Carol <carol@example.com>"
    msg1["Date"] = "Wed, 13 May 2026 08:00:00 +0000"
    msg1.set_content("Attached the SOC2 evidence bundle.")
    msg1.add_attachment(b"col1,col2\n1,2\n", maintype="text", subtype="csv", filename="audit.csv")

    msg2 = EmailMessage()
    msg2["Message-ID"] = "<p2@example.com>"
    msg2["Subject"] = "Re: Audit Packet"
    msg2["From"] = "Bob <bob@example.com>"
    msg2["To"] = "Alice <alice@example.com>"
    msg2["Date"] = "Wed, 13 May 2026 09:00:00 +0000"
    msg2["In-Reply-To"] = "<p1@example.com>"
    msg2.set_content("Received, reviewing today.")

    parsed = [parse_email_message(msg1), parse_email_message(msg2)]
    participants = extract_participants(parsed)
    by_email = {p.email: p for p in participants}
    assert by_email["alice@example.com"].sent_count == 1
    assert by_email["alice@example.com"].received_count == 1
    assert by_email["bob@example.com"].sent_count == 1
    assert by_email["carol@example.com"].received_count == 1
    assert by_email["carol@example.com"].sent_count == 0

    attachments = extract_attachments(parsed)
    assert len(attachments) == 1
    assert attachments[0].filename == "audit.csv"
    assert attachments[0].content_type == "text/csv"
