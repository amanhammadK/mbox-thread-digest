"""High-level analysis, filtering, and search pipeline for mbox-thread-digest."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from .extractor import (
    extract_action_items,
    extract_attachments,
    extract_participants,
    extract_questions,
)
from .models import ArchiveDigest, ParsedMessage, SearchMatch, ThreadDigest
from .parser import load_messages
from .threading import build_threads


def parse_iso_filter_date(raw: str) -> datetime:
    """Parse a YYYY-MM-DD or full ISO-8601 date string into a UTC datetime."""
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Invalid date '{raw}'. Use ISO-8601 format such as 2026-04-01 or 2026-04-01T12:00:00Z."
        ) from exc
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _filter_messages(
    messages: list[ParsedMessage],
    *,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[ParsedMessage]:
    if since is None and until is None:
        return messages
    filtered: list[ParsedMessage] = []
    for msg in messages:
        if msg.date is None:
            continue
        if since is not None and msg.date < since:
            continue
        if until is not None and msg.date > until:
            continue
        filtered.append(msg)
    return filtered


def build_archive_digest(
    paths: list[Path],
    *,
    recursive: bool = True,
    strip_quotes: bool = True,
    strip_signatures: bool = True,
    merge_by_subject: bool = True,
    since: datetime | None = None,
    until: datetime | None = None,
    participant: str | None = None,
    subject_filter: str | None = None,
    min_messages: int = 1,
    sort_by: str = "latest",
) -> ArchiveDigest:
    """Parse inputs, reconstruct threads, extract insights, and apply filters."""
    raw_messages = load_messages(
        paths,
        recursive=recursive,
        strip_quotes=strip_quotes,
        strip_signatures=strip_signatures,
    )
    messages = _filter_messages(raw_messages, since=since, until=until)
    reconstructed = build_threads(messages, merge_by_subject=merge_by_subject)

    participant_q = participant.lower().strip() if participant else None
    subject_q = subject_filter.lower().strip() if subject_filter else None

    thread_digests: list[ThreadDigest] = []
    kept_messages: list[ParsedMessage] = []

    for thread in reconstructed:
        if len(thread.messages) < min_messages:
            continue
        if subject_q and subject_q not in thread.root_subject.lower():
            continue

        participants = extract_participants(thread.messages)
        if participant_q and not any(
            participant_q in p.email.lower()
            or any(participant_q in name.lower() for name in p.names)
            for p in participants
        ):
            continue

        attachments = extract_attachments(thread.messages)
        action_items, deadlines = extract_action_items(thread.messages)
        unresolved_q, resolved_q = extract_questions(thread.messages, thread.roots)

        dated = [m.date_iso for m in thread.messages if m.date_iso is not None]
        start_date = min(dated) if dated else None
        end_date = max(dated) if dated else None

        thread_digests.append(
            ThreadDigest(
                thread_id=thread.thread_id,
                root_subject=thread.root_subject,
                message_count=len(thread.messages),
                start_date=start_date,
                end_date=end_date,
                participants=participants,
                attachments=attachments,
                action_items=action_items,
                deadlines=deadlines,
                unresolved_questions=unresolved_q,
                resolved_questions=resolved_q,
                roots=thread.roots,
                messages=thread.messages,
                missing_parent_ids=thread.missing_parent_ids,
            )
        )
        kept_messages.extend(thread.messages)

    if sort_by == "messages":
        thread_digests.sort(
            key=lambda t: (-t.message_count, t.end_date or "", t.root_subject.lower())
        )
    elif sort_by == "oldest":
        thread_digests.sort(key=lambda t: (t.start_date or "9999", t.root_subject.lower()))
    elif sort_by == "subject":
        thread_digests.sort(key=lambda t: t.root_subject.lower())
    else:
        thread_digests.sort(key=lambda t: (t.end_date or "", t.root_subject.lower()), reverse=True)

    source_label = ", ".join(str(p) for p in paths)
    all_participants = extract_participants(kept_messages)
    total_attachments = sum(len(t.attachments) for t in thread_digests)
    total_action_items = sum(len(t.action_items) for t in thread_digests)
    total_unresolved = sum(len(t.unresolved_questions) for t in thread_digests)

    return ArchiveDigest(
        source=source_label,
        total_messages=len(kept_messages),
        total_threads=len(thread_digests),
        total_attachments=total_attachments,
        total_action_items=total_action_items,
        total_unresolved_questions=total_unresolved,
        participants=all_participants,
        threads=thread_digests,
    )


def _make_snippet(text: str, start: int, end: int, radius: int = 70) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    snippet = re.sub(r"\s+", " ", text[lo:hi]).strip()
    if lo > 0:
        snippet = "..." + snippet
    if hi < len(text):
        snippet = snippet + "..."
    return snippet


def search_digest(
    digest: ArchiveDigest,
    query: str,
    *,
    use_regex: bool = False,
    scope: str = "all",
    case_sensitive: bool = False,
) -> list[SearchMatch]:
    """Search across cleaned message bodies, subjects, action items, or attachments."""
    if not query:
        return []

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query if use_regex else re.escape(query), flags)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression '{query}': {exc}") from exc

    matches: list[SearchMatch] = []
    scopes = {"body", "subject", "action", "attachment"} if scope == "all" else {scope}

    for thread in digest.threads:
        for msg in thread.messages:
            if "subject" in scopes:
                m_subj = pattern.search(msg.subject)
                if m_subj:
                    matches.append(
                        SearchMatch(
                            thread_id=thread.thread_id,
                            root_subject=thread.root_subject,
                            message_id=msg.message_id,
                            sender=msg.sender.display,
                            date_iso=msg.date_iso,
                            field="subject",
                            snippet=_make_snippet(msg.subject, m_subj.start(), m_subj.end()),
                        )
                    )
            if "body" in scopes and msg.clean_body:
                m_body = pattern.search(msg.clean_body)
                if m_body:
                    matches.append(
                        SearchMatch(
                            thread_id=thread.thread_id,
                            root_subject=thread.root_subject,
                            message_id=msg.message_id,
                            sender=msg.sender.display,
                            date_iso=msg.date_iso,
                            field="body",
                            snippet=_make_snippet(msg.clean_body, m_body.start(), m_body.end()),
                        )
                    )
            if "attachment" in scopes:
                for att in msg.attachments:
                    m_att = pattern.search(att.filename)
                    if m_att:
                        matches.append(
                            SearchMatch(
                                thread_id=thread.thread_id,
                                root_subject=thread.root_subject,
                                message_id=msg.message_id,
                                sender=msg.sender.display,
                                date_iso=msg.date_iso,
                                field="attachment",
                                snippet=f"{att.filename} ({att.content_type}, {att.size_bytes} B)",
                            )
                        )
        if "action" in scopes:
            for item in thread.action_items:
                m_act = pattern.search(item.text)
                if m_act:
                    matches.append(
                        SearchMatch(
                            thread_id=thread.thread_id,
                            root_subject=thread.root_subject,
                            message_id=item.message_id,
                            sender=item.sender,
                            date_iso=item.date_iso,
                            field="action_item",
                            snippet=_make_snippet(item.text, m_act.start(), m_act.end()),
                        )
                    )

    return matches
