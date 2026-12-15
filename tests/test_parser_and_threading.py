"""Tests for .mbox/.eml RFC-5322 parsing and conversation tree reconstruction."""

from __future__ import annotations

import mailbox
from email.message import EmailMessage
from pathlib import Path

import pytest

from mbox_thread_digest.parser import load_eml_file, load_mbox_file, load_messages
from mbox_thread_digest.threading import build_threads


def _make_email(
    *,
    subject: str,
    sender: str,
    to: str,
    body: str,
    date: str,
    message_id: str | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
    cc: str | None = None,
    html_only: bool = False,
    attachment: tuple[str, bytes, str, str] | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Date"] = date
    if message_id:
        msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references

    if html_only:
        msg.set_content(body, subtype="html")
    else:
        msg.set_content(body)

    if attachment is not None:
        filename, data, maintype, subtype = attachment
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return msg


def test_parse_mbox_and_reconstruct_branching_tree(tmp_path: Path) -> None:
    mbox_path = tmp_path / "archive.mbox"
    mb = mailbox.mbox(str(mbox_path))
    try:
        m1 = _make_email(
            subject="Q3 Database Sharding Plan",
            sender="Alice Chen <alice@example.com>",
            to="Bob Patel <bob@example.com>, Clara Diaz <clara@example.com>",
            date="Mon, 04 May 2026 09:00:00 +0000",
            message_id="<m1@example.com>",
            body="Let's review the sharding plan.",
            attachment=("sharding-spec.pdf", b"%PDF-1.4 sample payload", "application", "pdf"),
        )
        m2 = _make_email(
            subject="Re: Q3 Database Sharding Plan",
            sender="Bob Patel <bob@example.com>",
            to="Alice Chen <alice@example.com>",
            cc="Clara Diaz <clara@example.com>",
            date="Mon, 04 May 2026 10:15:00 +0000",
            message_id="<m2@example.com>",
            in_reply_to="<m1@example.com>",
            references="<m1@example.com>",
            body="Looks solid.\n\n> Let's review the sharding plan.",
        )
        m3 = _make_email(
            subject="Re: Q3 Database Sharding Plan",
            sender="Clara Diaz <clara@example.com>",
            to="Alice Chen <alice@example.com>, Bob Patel <bob@example.com>",
            date="Mon, 04 May 2026 11:00:00 +0000",
            message_id="<m3@example.com>",
            in_reply_to="<m2@example.com>",
            references="<m1@example.com> <m2@example.com>",
            body="I can benchmark shard rebalancing.",
        )
        m4 = _make_email(
            subject="Re: Q3 Database Sharding Plan",
            sender="Dan Wu <dan@example.com>",
            to="Alice Chen <alice@example.com>",
            date="Mon, 04 May 2026 10:30:00 +0000",
            message_id="<m4@example.com>",
            in_reply_to="<m1@example.com>",
            references="<m1@example.com>",
            body="Separate branch reply directly to root.",
        )
        # Deliberately add out of order to verify tree & chronological sorting.
        for msg in (m3, m1, m4, m2):
            mb.add(msg)
        mb.flush()
    finally:
        mb.close()

    parsed = load_mbox_file(mbox_path)
    assert len(parsed) == 4
    threads = build_threads(parsed)
    assert len(threads) == 1

    thread = threads[0]
    assert thread.root_subject == "Q3 Database Sharding Plan"
    assert len(thread.roots) == 1
    root = thread.roots[0]
    assert root.message.message_id == "<m1@example.com>"
    assert root.depth == 0
    assert [c.message.message_id for c in root.children] == [
        "<m2@example.com>",
        "<m4@example.com>",
    ]
    assert root.children[0].children[0].message.message_id == "<m3@example.com>"
    assert root.children[0].children[0].depth == 2
    assert len(root.message.attachments) == 1
    assert root.message.attachments[0].filename == "sharding-spec.pdf"
    assert root.message.attachments[0].size_bytes == len(b"%PDF-1.4 sample payload")


def test_missing_parent_promoted_and_recorded(tmp_path: Path) -> None:
    eml_dir = tmp_path / "emls"
    eml_dir.mkdir()

    r1 = _make_email(
        subject="Re: Incident 402 Postmortem",
        sender="A <a@example.com>",
        to="B <b@example.com>",
        date="Tue, 05 May 2026 12:00:00 +0000",
        message_id="<child1@example.com>",
        in_reply_to="<missing-root@example.com>",
        references="<missing-root@example.com>",
        body="First reply to a pruned original email.",
    )
    r2 = _make_email(
        subject="Re: Incident 402 Postmortem",
        sender="B <b@example.com>",
        to="A <a@example.com>",
        date="Tue, 05 May 2026 12:30:00 +0000",
        message_id="<child2@example.com>",
        in_reply_to="<missing-root@example.com>",
        references="<missing-root@example.com>",
        body="Second reply to the same missing root.",
    )
    (eml_dir / "1.eml").write_bytes(r1.as_bytes())
    (eml_dir / "2.eml").write_bytes(r2.as_bytes())

    messages = load_messages([eml_dir])
    threads = build_threads(messages)
    assert len(threads) == 1
    assert "<missing-root@example.com>" in threads[0].missing_parent_ids
    assert len(threads[0].roots) == 2
    assert {n.message.message_id for n in threads[0].roots} == {
        "<child1@example.com>",
        "<child2@example.com>",
    }


def test_cycle_and_malformed_headers_handled_safely(tmp_path: Path) -> None:
    # Two messages pointing to each other + a message with missing Message-ID and bad Date.
    a = _make_email(
        subject="Cycle Test",
        sender="One <one@example.com>",
        to="Two <two@example.com>",
        date="not-a-valid-date",
        message_id="<a@example.com>",
        in_reply_to="<b@example.com>",
        body="Message A.",
    )
    b = _make_email(
        subject="Re: Cycle Test",
        sender="Two <two@example.com>",
        to="One <one@example.com>",
        date="Wed, 06 May 2026 08:00:00 +0000",
        message_id="<b@example.com>",
        in_reply_to="<a@example.com>",
        body="Message B.",
    )
    c = _make_email(
        subject="Re: Cycle Test",
        sender="Three <three@example.com>",
        to="One <one@example.com>",
        date="Wed, 06 May 2026 09:00:00 +0000",
        message_id=None,
        body="Missing ID message should still merge by normalized subject.",
    )

    for idx, msg in enumerate((a, b, c)):
        (tmp_path / f"msg_{idx}.eml").write_bytes(msg.as_bytes())

    parsed = load_messages([tmp_path])
    assert len(parsed) == 3
    assert parsed[2].message_id.startswith("<synthetic-")

    threads = build_threads(parsed, merge_by_subject=True)
    assert len(threads) == 1
    assert len(threads[0].messages) == 3


def test_html_only_email_converts_and_strips_blockquote(tmp_path: Path) -> None:
    html_body = (
        "<html><body>"
        "<p>We switched the default pool size to 32.</p>"
        "<blockquote><p>What pool size should we use?</p></blockquote>"
        "</body></html>"
    )
    msg = _make_email(
        subject="Connection Pool Tuning",
        sender="Ops <ops@example.com>",
        to="Eng <eng@example.com>",
        date="Thu, 07 May 2026 14:00:00 +0000",
        message_id="<html1@example.com>",
        body=html_body,
        html_only=True,
    )
    eml_path = tmp_path / "html.eml"
    eml_path.write_bytes(msg.as_bytes())

    parsed = load_eml_file(eml_path)
    assert "We switched the default pool size to 32." in parsed.clean_body
    assert "What pool size should we use?" not in parsed.clean_body
    assert parsed.stripped_quote_lines >= 1


def test_load_messages_raises_on_missing_or_binary_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_messages([tmp_path / "does-not-exist.mbox"])

    bad_file = tmp_path / "random.bin"
    bad_file.write_bytes(b"\x00\x01\x02\x03binarydata")
    with pytest.raises(ValueError):
        load_messages([bad_file])
