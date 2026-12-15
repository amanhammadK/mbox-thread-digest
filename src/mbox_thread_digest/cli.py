"""Command-line interface for mbox-thread-digest."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .formatter import (
    render_archive_json,
    render_archive_markdown,
    render_attachments_json,
    render_attachments_table,
    render_inspect_table,
    render_search_json,
    render_search_markdown,
    render_thread_markdown,
)
from .pipeline import build_archive_digest, parse_iso_filter_date, search_digest


def _add_common_input_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="Path(s) to .mbox file(s), .eml file(s), or directories containing them.",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Do not scan subdirectories when an input path is a directory.",
    )
    parser.add_argument(
        "--keep-quotes",
        action="store_true",
        help="Preserve nested '>' reply quotes instead of stripping them.",
    )
    parser.add_argument(
        "--keep-signatures",
        action="store_true",
        help="Preserve email signatures and mobile footers.",
    )
    parser.add_argument(
        "--no-subject-merge",
        action="store_true",
        help="Thread strictly by Message-ID/In-Reply-To/References without subject fallback.",
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="Include only messages on or after this ISO-8601 date (e.g. 2026-04-01).",
    )
    parser.add_argument(
        "--until",
        type=str,
        default=None,
        help="Include only messages on or before this ISO-8601 date (e.g. 2026-05-01).",
    )
    parser.add_argument(
        "--participant",
        type=str,
        default=None,
        help="Filter to threads involving a participant matching this email or name substring.",
    )
    parser.add_argument(
        "--subject",
        type=str,
        default=None,
        help="Filter to threads whose root subject contains this case-insensitive substring.",
    )
    parser.add_argument(
        "--min-messages",
        type=int,
        default=1,
        help="Only include threads with at least N messages (default: 1).",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mbox-thread-digest",
        description=(
            "Offline RFC-5322 email thread reconstructor, quote stripper, action-item "
            "extractor, and Markdown/JSON digest generator for .mbox archives and .eml folders."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- digest ---
    p_digest = subparsers.add_parser(
        "digest",
        help="Generate a Markdown or JSON thread digest from .mbox/.eml inputs.",
    )
    _add_common_input_args(p_digest)
    p_digest.add_argument(
        "-f",
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown).",
    )
    p_digest.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Write output to a file path (or directory when --split-threads is set).",
    )
    p_digest.add_argument(
        "--split-threads",
        action="store_true",
        help="Write one Markdown file per thread into the directory specified by --output.",
    )
    p_digest.add_argument(
        "--no-bodies",
        action="store_true",
        help="Omit cleaned message bodies from Markdown output (summary/insights only).",
    )
    p_digest.add_argument(
        "--include-raw-body",
        action="store_true",
        help="Include unstripped raw_body alongside clean_body in JSON output.",
    )
    p_digest.add_argument(
        "--sort",
        choices=("latest", "oldest", "messages", "subject"),
        default="latest",
        help="Thread sort order (default: latest).",
    )

    # --- inspect ---
    p_inspect = subparsers.add_parser(
        "inspect",
        help="Show a quick summary table or JSON overview of reconstructed threads.",
    )
    _add_common_input_args(p_inspect)
    p_inspect.add_argument(
        "-f",
        "--format",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table).",
    )
    p_inspect.add_argument(
        "--sort",
        choices=("latest", "oldest", "messages", "subject"),
        default="latest",
        help="Thread sort order (default: latest).",
    )

    # --- search ---
    p_search = subparsers.add_parser(
        "search",
        help="Search across quote-stripped message bodies, subjects, actions, or attachments.",
    )
    p_search.add_argument(
        "query",
        type=str,
        help="Substring or regular expression (with --regex) to search for.",
    )
    _add_common_input_args(p_search)
    p_search.add_argument(
        "--regex",
        action="store_true",
        help="Interpret query as a Python regular expression.",
    )
    p_search.add_argument(
        "--case-sensitive",
        action="store_true",
        help="Perform case-sensitive matching.",
    )
    p_search.add_argument(
        "--scope",
        choices=("all", "body", "subject", "action", "attachment"),
        default="all",
        help="Restrict search to a specific field (default: all).",
    )
    p_search.add_argument(
        "-f",
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown).",
    )

    # --- attachments ---
    p_att = subparsers.add_parser(
        "attachments",
        help="List and summarize attachment inventories across .mbox/.eml inputs.",
    )
    _add_common_input_args(p_att)
    p_att.add_argument(
        "--ext",
        type=str,
        default=None,
        help="Filter attachments by file extension (e.g. .pdf or pdf).",
    )
    p_att.add_argument(
        "--mime",
        type=str,
        default=None,
        help="Filter attachments by MIME type substring (e.g. image/ or application/pdf).",
    )
    p_att.add_argument(
        "-f",
        "--format",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table).",
    )

    return parser


def _write_text(text: str, output_path: Path | None) -> None:
    if output_path is None:
        sys.stdout.write(text)
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")


def _slugify(value: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in value)
    parts = [p for p in cleaned.split("-") if p]
    return "-".join(parts)[:60] or "thread"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.min_messages < 1:
            raise ValueError("--min-messages must be at least 1.")

        since_dt = parse_iso_filter_date(args.since) if args.since else None
        until_dt = parse_iso_filter_date(args.until) if args.until else None
        sort_by = getattr(args, "sort", "latest")

        digest = build_archive_digest(
            args.inputs,
            recursive=not args.no_recursive,
            strip_quotes=not args.keep_quotes,
            strip_signatures=not args.keep_signatures,
            merge_by_subject=not args.no_subject_merge,
            since=since_dt,
            until=until_dt,
            participant=args.participant,
            subject_filter=args.subject,
            min_messages=args.min_messages,
            sort_by=sort_by,
        )

        if args.command == "digest":
            if args.split_threads:
                if args.output is None:
                    raise ValueError("--split-threads requires --output <directory>.")
                if args.format != "markdown":
                    raise ValueError("--split-threads is only supported with --format markdown.")
                args.output.mkdir(parents=True, exist_ok=True)
                for thread in digest.threads:
                    filename = f"{thread.thread_id}-{_slugify(thread.root_subject)}.md"
                    target = args.output / filename
                    target.write_text(
                        render_thread_markdown(thread, include_bodies=not args.no_bodies),
                        encoding="utf-8",
                    )
                sys.stdout.write(f"Wrote {len(digest.threads)} thread digest(s) to {args.output}\n")
                return 0

            if args.format == "json":
                rendered = render_archive_json(digest, include_raw_body=args.include_raw_body)
            else:
                rendered = render_archive_markdown(digest, include_bodies=not args.no_bodies)
            _write_text(rendered, args.output)
            return 0

        if args.command == "inspect":
            if args.format == "json":
                sys.stdout.write(render_archive_json(digest))
            else:
                sys.stdout.write(render_inspect_table(digest))
            return 0

        if args.command == "search":
            matches = search_digest(
                digest,
                args.query,
                use_regex=args.regex,
                scope=args.scope,
                case_sensitive=args.case_sensitive,
            )
            if args.format == "json":
                sys.stdout.write(render_search_json(args.query, matches))
            else:
                sys.stdout.write(render_search_markdown(args.query, matches))
            return 0

        if args.command == "attachments":
            all_attachments = [att for thread in digest.threads for att in thread.attachments]
            if args.ext:
                ext_norm = args.ext.lower()
                if not ext_norm.startswith("."):
                    ext_norm = "." + ext_norm
                all_attachments = [
                    a for a in all_attachments if a.filename.lower().endswith(ext_norm)
                ]
            if args.mime:
                mime_q = args.mime.lower()
                all_attachments = [a for a in all_attachments if mime_q in a.content_type.lower()]

            if args.format == "json":
                sys.stdout.write(render_attachments_json(all_attachments))
            else:
                sys.stdout.write(render_attachments_table(all_attachments))
            return 0

        parser.error(f"Unknown command: {args.command}")
        return 2
    except (FileNotFoundError, ValueError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
