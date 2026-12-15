"""End-to-end tests for CLI subcommands, formatters, filtering, and search."""

from __future__ import annotations

import json
import mailbox
from email.message import EmailMessage
from pathlib import Path

import pytest

from mbox_thread_digest.cli import main


def _build_sample_mbox(path: Path) -> Path:
    mb = mailbox.mbox(str(path))
    try:
        m1 = EmailMessage()
        m1["Message-ID"] = "<rel-1@example.com>"
        m1["Subject"] = "v2.4 Production Cutover"
        m1["From"] = "Tariq Khan <tariq@example.com>"
        m1["To"] = "Maya Lin <maya@example.com>"
        m1["Date"] = "Mon, 18 May 2026 09:00:00 +0000"
        m1.set_content(
            "ACTION: Finalize rollback checklist by 2026-05-20.\n"
            "Can we keep the canary at 10% for two hours?\n"
            "Who owns the post-cutover synthetic probes?\n"
            "\n-- \nTariq Khan\nSite Reliability Lead\n"
        )
        m1.add_attachment(
            b"step,owner\n1,maya\n",
            maintype="text",
            subtype="csv",
            filename="cutover-plan.csv",
        )

        m2 = EmailMessage()
        m2["Message-ID"] = "<rel-2@example.com>"
        m2["Subject"] = "Re: v2.4 Production Cutover"
        m2["From"] = "Maya Lin <maya@example.com>"
        m2["To"] = "Tariq Khan <tariq@example.com>"
        m2["Date"] = "Mon, 18 May 2026 10:30:00 +0000"
        m2["In-Reply-To"] = "<rel-1@example.com>"
        m2["References"] = "<rel-1@example.com>"
        m2.set_content(
            "Yes, let's keep the canary at 10% for two hours.\n"
            "I will upload the updated dashboards before Friday.\n"
            "\n"
            "On Mon, May 18, 2026 at 9:00 AM, Tariq Khan <tariq@example.com> wrote:\n"
            "> ACTION: Finalize rollback checklist by 2026-05-20.\n"
            "> Can we keep the canary at 10% for two hours?\n"
        )

        m3 = EmailMessage()
        m3["Message-ID"] = "<bill-1@example.com>"
        m3["Subject"] = "May Cloud Invoice"
        m3["From"] = "Finance <finance@example.com>"
        m3["To"] = "Tariq Khan <tariq@example.com>"
        m3["Date"] = "Tue, 19 May 2026 15:00:00 +0000"
        m3.set_content("Invoice is attached. Please approve by May 25.")
        m3.add_attachment(
            b"%PDF-1.7 invoice bytes",
            maintype="application",
            subtype="pdf",
            filename="invoice-may-2026.pdf",
        )

        for msg in (m1, m2, m3):
            mb.add(msg)
        mb.flush()
    finally:
        mb.close()
    return path


def test_cli_digest_markdown_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mbox_path = _build_sample_mbox(tmp_path / "team.mbox")

    # Markdown output to stdout
    code = main(["digest", str(mbox_path)])
    assert code == 0
    md = capsys.readouterr().out
    assert "# Email Thread Digest" in md
    assert "v2.4 Production Cutover" in md
    assert "Unresolved Questions" in md
    assert "synthetic probes" in md
    assert "cutover-plan.csv" in md
    # Quoted line should be stripped from m2 body
    assert "> ACTION: Finalize rollback checklist" not in md

    # JSON output written to file
    json_out = tmp_path / "digest.json"
    code = main(["digest", str(mbox_path), "--format", "json", "--output", str(json_out)])
    assert code == 0
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["summary"]["total_messages"] == 3
    assert payload["summary"]["total_threads"] == 2
    assert payload["summary"]["total_attachments"] == 2
    assert payload["summary"]["total_unresolved_questions"] == 1


def test_cli_digest_split_threads(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mbox_path = _build_sample_mbox(tmp_path / "team.mbox")
    out_dir = tmp_path / "threads_md"

    code = main(["digest", str(mbox_path), "--split-threads", "--output", str(out_dir)])
    assert code == 0
    out = capsys.readouterr().out
    assert "Wrote 2 thread digest(s)" in out
    md_files = sorted(out_dir.glob("*.md"))
    assert len(md_files) == 2


def test_cli_inspect_and_filters(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mbox_path = _build_sample_mbox(tmp_path / "team.mbox")

    code = main(["inspect", str(mbox_path), "--min-messages", "2"])
    assert code == 0
    out = capsys.readouterr().out
    assert "v2.4 Production Cutover" in out
    assert "May Cloud Invoice" not in out

    code = main(
        ["inspect", str(mbox_path), "--participant", "finance@example.com", "--format", "json"]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["total_threads"] == 1
    assert data["threads"][0]["root_subject"] == "May Cloud Invoice"


def test_cli_search_respects_quote_stripping_and_regex(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mbox_path = _build_sample_mbox(tmp_path / "team.mbox")

    # "rollback checklist" appears in m1 and only in the quoted section of m2.
    # Because quotes are stripped, searching body scope should hit m1 only once.
    code = main(
        ["search", "rollback checklist", str(mbox_path), "--scope", "body", "--format", "json"]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total_matches"] == 1
    assert data["matches"][0]["message_id"] == "<rel-1@example.com>"

    # Regex search across attachments
    code = main(
        [
            "search",
            r"invoice-.*\.pdf",
            str(mbox_path),
            "--regex",
            "--scope",
            "attachment",
            "--format",
            "markdown",
        ]
    )
    assert code == 0
    md = capsys.readouterr().out
    assert "invoice-may-2026.pdf" in md


def test_cli_attachments_filtering(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mbox_path = _build_sample_mbox(tmp_path / "team.mbox")

    code = main(["attachments", str(mbox_path), "--ext", "pdf", "--format", "json"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total_attachments"] == 1
    assert data["attachments"][0]["filename"] == "invoice-may-2026.pdf"


def test_cli_error_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Missing file -> exit 1
    code = main(["inspect", str(tmp_path / "missing.mbox")])
    assert code == 1
    assert "error:" in capsys.readouterr().err

    # Invalid ISO date -> exit 1
    mbox_path = _build_sample_mbox(tmp_path / "team.mbox")
    code = main(["digest", str(mbox_path), "--since", "not-a-date"])
    assert code == 1
    assert "Invalid date" in capsys.readouterr().err

    # Invalid regex -> exit 1
    code = main(["search", "[unclosed", str(mbox_path), "--regex"])
    assert code == 1
    assert "Invalid regular expression" in capsys.readouterr().err

    # --split-threads without --output -> exit 1
    code = main(["digest", str(mbox_path), "--split-threads"])
    assert code == 1
    assert "--split-threads requires --output" in capsys.readouterr().err
