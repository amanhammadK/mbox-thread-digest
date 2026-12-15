"""Tests for quote stripping and signature removal."""

from __future__ import annotations

from mbox_thread_digest.cleaner import clean_email_body


def test_strips_nested_angle_quotes_and_attribution() -> None:
    raw = (
        "Confirmed, we can cut the release branch tomorrow morning.\n"
        "\n"
        "On Tue, May 5, 2026 at 10:12 AM, Priya Nair <priya@example.com> wrote:\n"
        "> Are we ready to freeze the release branch?\n"
        ">> On Mon, May 4, 2026 at 4:00 PM, Omar <omar@example.com> wrote:\n"
        ">> All CI checks are green.\n"
    )
    res = clean_email_body(raw)
    assert res.clean_body == "Confirmed, we can cut the release branch tomorrow morning."
    assert res.stripped_quote_lines == 4
    assert res.signature_stripped is False


def test_strips_wrapped_two_line_gmail_attribution() -> None:
    raw = (
        "Looks good to me.\n"
        "\n"
        "On Wed, May 6, 2026 at 09:30 AM Alice Chen\n"
        "<alice@example.com> wrote:\n"
        "> Please review the migration script.\n"
    )
    res = clean_email_body(raw)
    assert res.clean_body == "Looks good to me."
    assert res.stripped_quote_lines == 3


def test_strips_outlook_original_message_block() -> None:
    raw = (
        "Updated the firewall rules in staging.\n"
        "\n"
        "-----Original Message-----\n"
        "From: DevOps <ops@example.com>\n"
        "Sent: Tuesday, May 5, 2026 8:00 AM\n"
        "To: Platform Team <platform@example.com>\n"
        "Subject: Staging firewall\n"
        "\n"
        "Can someone open port 5432 in staging?\n"
    )
    res = clean_email_body(raw)
    assert res.clean_body == "Updated the firewall rules in staging."
    assert res.stripped_quote_lines >= 5


def test_strips_rfc3676_signature_and_mobile_footer() -> None:
    raw = (
        "I will upload the benchmark report before 5pm.\n"
        "\n"
        "-- \n"
        "Aman Hammad\n"
        "Principal Systems Engineer\n"
        "https://example.com\n"
    )
    res = clean_email_body(raw)
    assert res.clean_body == "I will upload the benchmark report before 5pm."
    assert res.signature_stripped is True

    mobile = "Approved on my end.\n\nSent from my iPhone\n"
    res_mobile = clean_email_body(mobile)
    assert res_mobile.clean_body == "Approved on my end."
    assert res_mobile.signature_stripped is True


def test_strips_trailing_signoff_but_preserves_top_thanks() -> None:
    raw = (
        "Thanks,\n"
        "Here are the updated latency numbers for the read replica.\n"
        "P99 dropped from 420ms to 85ms after adding the composite index.\n"
        "\n"
        "Best regards,\n"
        "Marcus Vance\n"
        "Staff Database Engineer\n"
        "+1 (555) 234-5678\n"
    )
    res = clean_email_body(raw)
    assert "Here are the updated latency numbers" in res.clean_body
    assert "P99 dropped from 420ms" in res.clean_body
    assert "Marcus Vance" not in res.clean_body
    assert res.signature_stripped is True


def test_keep_flags_preserve_quotes_and_signatures() -> None:
    raw = "Reply line.\n\n> Quoted line\n\n-- \nSender Sig\n"
    res = clean_email_body(raw, strip_quotes=False, strip_signatures=False)
    assert "> Quoted line" in res.clean_body
    assert "Sender Sig" in res.clean_body
    assert res.stripped_quote_lines == 0
    assert res.signature_stripped is False
