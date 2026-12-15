"""Offline RFC-5322 mbox and .eml thread reconstructor and digest library."""

from __future__ import annotations

__version__ = "0.1.0"

from .cleaner import CleanResult, clean_email_body
from .extractor import (
    extract_action_items,
    extract_attachments,
    extract_participants,
    extract_questions,
)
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
from .models import (
    ActionItem,
    Address,
    ArchiveDigest,
    AttachmentInfo,
    ParsedMessage,
    ParticipantSummary,
    QuestionItem,
    SearchMatch,
    ThreadDigest,
    ThreadNode,
)
from .parser import load_eml_file, load_mbox_file, load_messages, parse_email_message
from .pipeline import build_archive_digest, search_digest
from .threading import ReconstructedThread, build_threads

__all__ = [
    "ActionItem",
    "Address",
    "ArchiveDigest",
    "AttachmentInfo",
    "CleanResult",
    "ParsedMessage",
    "ParticipantSummary",
    "QuestionItem",
    "ReconstructedThread",
    "SearchMatch",
    "ThreadDigest",
    "ThreadNode",
    "__version__",
    "build_archive_digest",
    "build_threads",
    "clean_email_body",
    "extract_action_items",
    "extract_attachments",
    "extract_participants",
    "extract_questions",
    "load_eml_file",
    "load_mbox_file",
    "load_messages",
    "parse_email_message",
    "render_archive_json",
    "render_archive_markdown",
    "render_attachments_json",
    "render_attachments_table",
    "render_inspect_table",
    "render_search_json",
    "render_search_markdown",
    "render_thread_markdown",
    "search_digest",
]
