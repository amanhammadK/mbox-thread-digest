"""Markdown, JSON, and compact table formatters for mbox-thread-digest."""

from __future__ import annotations

import json

from .models import ArchiveDigest, AttachmentInfo, SearchMatch, ThreadDigest, ThreadNode


def format_bytes(size_bytes: int) -> str:
    """Format byte counts into readable SI/IEC units."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def _render_tree_lines(roots: list[ThreadNode]) -> list[str]:
    """Render an ASCII conversation tree for a thread."""
    lines: list[str] = []

    def walk(node: ThreadNode, prefix: str, is_last: bool, is_root: bool) -> None:
        branch = "" if is_root else ("`-- " if is_last else "|-- ")
        date_str = (node.message.date_iso or "unknown-date")[:16].replace("T", " ")
        att_badge = (
            f" [{len(node.message.attachments)} attachment(s)]" if node.message.attachments else ""
        )
        lines.append(
            f"{prefix}{branch}{node.message.sender.display} ({date_str}) "
            f"{node.message.message_id}{att_badge}"
        )
        child_prefix = prefix if is_root else prefix + ("    " if is_last else "|   ")
        for idx, child in enumerate(node.children):
            walk(child, child_prefix, idx == len(node.children) - 1, is_root=False)

    for idx, root in enumerate(roots):
        walk(root, "", idx == len(roots) - 1, is_root=True)
    return lines


def render_thread_markdown(thread: ThreadDigest, *, include_bodies: bool = True) -> str:
    """Render a single `ThreadDigest` to clean Markdown."""
    lines: list[str] = []
    lines.append(f"## {thread.root_subject}")
    lines.append("")
    date_span = f"{thread.start_date or 'unknown'} to {thread.end_date or 'unknown'}"
    lines.append(f"- **Thread ID:** `{thread.thread_id}`")
    lines.append(f"- **Messages:** {thread.message_count}")
    lines.append(f"- **Date Range:** {date_span}")
    lines.append(f"- **Participants:** {len(thread.participants)}")
    if thread.missing_parent_ids:
        missing_str = ", ".join(f"`{mid}`" for mid in thread.missing_parent_ids)
        lines.append(f"- **Missing Ancestor IDs:** {missing_str}")
    lines.append("")

    # Participants table
    lines.append("### Participants")
    lines.append("")
    lines.append("| Participant | Sent | Received |")
    lines.append("| --- | ---: | ---: |")
    for p in thread.participants:
        lines.append(f"| {p.display} | {p.sent_count} | {p.received_count} |")
    lines.append("")

    # Conversation tree
    lines.append("### Conversation Tree")
    lines.append("")
    lines.append("```text")
    lines.extend(_render_tree_lines(thread.roots))
    lines.append("```")
    lines.append("")

    # Action items & deadlines
    if thread.action_items:
        lines.append("### Action Items and Deadlines")
        lines.append("")
        for item in thread.action_items:
            meta: list[str] = [item.kind]
            if item.owner:
                meta.append(f"owner: {item.owner}")
            if item.deadline:
                meta.append(f"deadline: {item.deadline}")
            meta_str = ", ".join(meta)
            lines.append(f"- [ ] {item.text} ({meta_str}; from {item.sender})")
        lines.append("")

    # Unresolved questions
    if thread.unresolved_questions:
        lines.append("### Unresolved Questions")
        lines.append("")
        for q in thread.unresolved_questions:
            lines.append(f"- **Open:** {q.text} (asked by {q.sender})")
        lines.append("")

    if thread.resolved_questions:
        lines.append("### Resolved Questions")
        lines.append("")
        for q in thread.resolved_questions:
            lines.append(
                f"- **Answered:** {q.text} -> `{q.resolved_snippet or 'addressed in reply'}`"
            )
        lines.append("")

    # Attachments inventory
    if thread.attachments:
        lines.append("### Attachments")
        lines.append("")
        lines.append("| Filename | MIME Type | Size | Disposition | Sender |")
        lines.append("| --- | --- | ---: | --- | --- |")
        for att in thread.attachments:
            lines.append(
                f"| `{att.filename}` | `{att.content_type}` | {format_bytes(att.size_bytes)} "
                f"| {att.content_disposition} | {att.sender} |"
            )
        lines.append("")

    # Cleaned messages
    if include_bodies:
        lines.append("### Cleaned Messages")
        lines.append("")
        for idx, msg in enumerate(thread.messages, start=1):
            date_label = msg.date_iso or "unknown-date"
            lines.append(f"#### {idx}. {msg.sender.display} ({date_label})")
            lines.append("")
            meta_bits = [f"Message-ID: `{msg.message_id}`"]
            if msg.in_reply_to:
                meta_bits.append(f"In-Reply-To: `{msg.in_reply_to}`")
            if msg.stripped_quote_lines:
                meta_bits.append(f"Stripped quote lines: {msg.stripped_quote_lines}")
            if msg.signature_stripped:
                meta_bits.append("Signature stripped")
            lines.append("*" + " | ".join(meta_bits) + "*")
            lines.append("")
            body = msg.clean_body.strip() or "_(empty body after quote/signature stripping)_"
            lines.append(body)
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_archive_markdown(digest: ArchiveDigest, *, include_bodies: bool = True) -> str:
    """Render an entire `ArchiveDigest` into a clean Markdown document."""
    lines: list[str] = []
    lines.append("# Email Thread Digest")
    lines.append("")
    lines.append(f"- **Source:** `{digest.source}`")
    lines.append(f"- **Threads:** {digest.total_threads}")
    lines.append(f"- **Messages:** {digest.total_messages}")
    lines.append(f"- **Participants:** {len(digest.participants)}")
    lines.append(f"- **Attachments:** {digest.total_attachments}")
    lines.append(f"- **Action Items:** {digest.total_action_items}")
    lines.append(f"- **Unresolved Questions:** {digest.total_unresolved_questions}")
    lines.append("")

    if not digest.threads:
        lines.append("_No matching threads found._")
        return "\n".join(lines) + "\n"

    for thread in digest.threads:
        lines.append("---")
        lines.append("")
        lines.append(render_thread_markdown(thread, include_bodies=include_bodies).rstrip())
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_archive_json(digest: ArchiveDigest, *, include_raw_body: bool = False) -> str:
    """Serialize an `ArchiveDigest` to searchable formatted JSON."""
    return (
        json.dumps(digest.to_dict(include_raw_body=include_raw_body), indent=2, ensure_ascii=False)
        + "\n"
    )


def render_inspect_table(digest: ArchiveDigest) -> str:
    """Render a compact overview table for the `inspect` subcommand."""
    lines: list[str] = [
        f"Source: {digest.source}",
        (
            f"Summary: {digest.total_threads} thread(s), {digest.total_messages} message(s), "
            f"{digest.total_attachments} attachment(s), "
            f"{digest.total_action_items} action item(s), "
            f"{digest.total_unresolved_questions} unresolved question(s)"
        ),
        "",
    ]
    if not digest.threads:
        lines.append("No matching threads found.")
        return "\n".join(lines) + "\n"

    header = (
        f"{'THREAD ID':<12}  {'MSGS':>4}  {'OPEN Q':>6}  {'ACTIONS':>7}  "
        f"{'ATT':>3}  {'LATEST':<16}  SUBJECT"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for thread in digest.threads:
        latest = (thread.end_date or "unknown")[:16].replace("T", " ")
        lines.append(
            f"{thread.thread_id:<12}  {thread.message_count:>4}  "
            f"{len(thread.unresolved_questions):>6}  {len(thread.action_items):>7}  "
            f"{len(thread.attachments):>3}  {latest:<16}  {thread.root_subject}"
        )
    return "\n".join(lines) + "\n"


def render_search_markdown(query: str, matches: list[SearchMatch]) -> str:
    """Render search results as readable Markdown."""
    lines: list[str] = [
        f"# Search Results for `{query}`",
        "",
        f"Found **{len(matches)}** match(es).",
        "",
    ]
    for match in matches:
        date_str = match.date_iso or "unknown-date"
        lines.append(
            f"- **[{match.thread_id}] {match.root_subject}** "
            f"({match.field}, {match.sender}, {date_str})"
        )
        lines.append(f"  > {match.snippet}")
    return "\n".join(lines).rstrip() + "\n"


def render_search_json(query: str, matches: list[SearchMatch]) -> str:
    payload = {
        "query": query,
        "total_matches": len(matches),
        "matches": [m.to_dict() for m in matches],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_attachments_table(attachments: list[AttachmentInfo]) -> str:
    """Render an attachment inventory table."""
    if not attachments:
        return "No attachments found.\n"

    total_bytes = sum(a.size_bytes for a in attachments)
    lines = [
        f"Attachments: {len(attachments)} file(s), {format_bytes(total_bytes)} total",
        "",
        f"{'FILENAME':<32}  {'MIME TYPE':<26}  {'SIZE':>10}  {'SENDER'}",
        "-" * 92,
    ]
    for att in attachments:
        fname = att.filename if len(att.filename) <= 32 else att.filename[:29] + "..."
        mime = att.content_type if len(att.content_type) <= 26 else att.content_type[:23] + "..."
        lines.append(f"{fname:<32}  {mime:<26}  {format_bytes(att.size_bytes):>10}  {att.sender}")
    return "\n".join(lines) + "\n"


def render_attachments_json(attachments: list[AttachmentInfo]) -> str:
    payload = {
        "total_attachments": len(attachments),
        "total_bytes": sum(a.size_bytes for a in attachments),
        "attachments": [a.to_dict() for a in attachments],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
