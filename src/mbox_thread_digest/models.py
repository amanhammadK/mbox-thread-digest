"""Core data models for mbox-thread-digest."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Address:
    """Normalized RFC-5322 email address."""

    name: str
    email: str

    @property
    def display(self) -> str:
        if self.name and self.email:
            return f"{self.name} <{self.email}>"
        return self.email or self.name or "unknown"

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "email": self.email}


@dataclass(frozen=True)
class AttachmentInfo:
    """Metadata inventory entry for an email attachment."""

    filename: str
    content_type: str
    size_bytes: int
    content_disposition: str
    message_id: str
    sender: str
    date_iso: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "content_disposition": self.content_disposition,
            "message_id": self.message_id,
            "sender": self.sender,
            "date": self.date_iso,
        }


@dataclass
class ParsedMessage:
    """Single parsed RFC-5322 email message."""

    message_id: str
    in_reply_to: str | None
    references: list[str]
    subject: str
    normalized_subject: str
    sender: Address
    to: list[Address]
    cc: list[Address]
    date: datetime | None
    date_iso: str | None
    raw_body: str
    clean_body: str
    stripped_quote_lines: int = 0
    signature_stripped: bool = False
    attachments: list[AttachmentInfo] = field(default_factory=list)
    source_path: str = ""
    raw_index: int = 0

    def to_dict(self, include_raw_body: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "message_id": self.message_id,
            "in_reply_to": self.in_reply_to,
            "references": list(self.references),
            "subject": self.subject,
            "sender": self.sender.to_dict(),
            "to": [addr.to_dict() for addr in self.to],
            "cc": [addr.to_dict() for addr in self.cc],
            "date": self.date_iso,
            "clean_body": self.clean_body,
            "stripped_quote_lines": self.stripped_quote_lines,
            "signature_stripped": self.signature_stripped,
            "attachments": [att.to_dict() for att in self.attachments],
            "source_path": self.source_path,
        }
        if include_raw_body:
            payload["raw_body"] = self.raw_body
        return payload


@dataclass(frozen=True)
class ActionItem:
    """Action item or explicit deadline extracted from message text."""

    text: str
    kind: str
    owner: str | None
    deadline: str | None
    message_id: str
    sender: str
    date_iso: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "kind": self.kind,
            "owner": self.owner,
            "deadline": self.deadline,
            "message_id": self.message_id,
            "sender": self.sender,
            "date": self.date_iso,
        }


@dataclass(frozen=True)
class QuestionItem:
    """Question extracted from a thread message with resolution status."""

    text: str
    message_id: str
    sender: str
    date_iso: str | None
    resolved: bool = False
    resolved_by_message_id: str | None = None
    resolved_snippet: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "message_id": self.message_id,
            "sender": self.sender,
            "date": self.date_iso,
            "resolved": self.resolved,
            "resolved_by_message_id": self.resolved_by_message_id,
            "resolved_snippet": self.resolved_snippet,
        }


@dataclass
class ParticipantSummary:
    """Aggregated participation metrics for an email address."""

    email: str
    names: list[str] = field(default_factory=list)
    sent_count: int = 0
    received_count: int = 0
    first_seen: str | None = None
    last_seen: str | None = None

    @property
    def primary_name(self) -> str:
        return self.names[0] if self.names else ""

    @property
    def display(self) -> str:
        if self.primary_name:
            return f"{self.primary_name} <{self.email}>"
        return self.email

    def to_dict(self) -> dict[str, Any]:
        return {
            "email": self.email,
            "names": list(self.names),
            "sent_count": self.sent_count,
            "received_count": self.received_count,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
        }


@dataclass
class ThreadNode:
    """Node inside a reconstructed conversation tree."""

    message: ParsedMessage
    parent_id: str | None = None
    depth: int = 0
    children: list[ThreadNode] = field(default_factory=list)

    def walk(self) -> list[ThreadNode]:
        """Return pre-order traversal of this node and its descendants."""
        nodes: list[ThreadNode] = [self]
        for child in self.children:
            nodes.extend(child.walk())
        return nodes

    def to_tree_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message.message_id,
            "parent_id": self.parent_id,
            "depth": self.depth,
            "subject": self.message.subject,
            "sender": self.message.sender.display,
            "date": self.message.date_iso,
            "children": [child.to_tree_dict() for child in self.children],
        }


@dataclass
class ThreadDigest:
    """Complete structured digest for a reconstructed email thread."""

    thread_id: str
    root_subject: str
    message_count: int
    start_date: str | None
    end_date: str | None
    participants: list[ParticipantSummary]
    attachments: list[AttachmentInfo]
    action_items: list[ActionItem]
    deadlines: list[ActionItem]
    unresolved_questions: list[QuestionItem]
    resolved_questions: list[QuestionItem]
    roots: list[ThreadNode]
    messages: list[ParsedMessage]
    missing_parent_ids: list[str] = field(default_factory=list)

    def to_dict(self, include_raw_body: bool = False) -> dict[str, Any]:
        return {
            "thread_id": self.thread_id,
            "root_subject": self.root_subject,
            "message_count": self.message_count,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "participants": [p.to_dict() for p in self.participants],
            "attachments": [a.to_dict() for a in self.attachments],
            "action_items": [item.to_dict() for item in self.action_items],
            "deadlines": [item.to_dict() for item in self.deadlines],
            "unresolved_questions": [q.to_dict() for q in self.unresolved_questions],
            "resolved_questions": [q.to_dict() for q in self.resolved_questions],
            "missing_parent_ids": list(self.missing_parent_ids),
            "tree": [root.to_tree_dict() for root in self.roots],
            "messages": [m.to_dict(include_raw_body=include_raw_body) for m in self.messages],
        }


@dataclass
class ArchiveDigest:
    """Top-level structured digest across one or more mbox/.eml inputs."""

    source: str
    total_messages: int
    total_threads: int
    total_attachments: int
    total_action_items: int
    total_unresolved_questions: int
    participants: list[ParticipantSummary]
    threads: list[ThreadDigest]

    def to_dict(self, include_raw_body: bool = False) -> dict[str, Any]:
        return {
            "source": self.source,
            "summary": {
                "total_messages": self.total_messages,
                "total_threads": self.total_threads,
                "total_attachments": self.total_attachments,
                "total_action_items": self.total_action_items,
                "total_unresolved_questions": self.total_unresolved_questions,
            },
            "participants": [p.to_dict() for p in self.participants],
            "threads": [t.to_dict(include_raw_body=include_raw_body) for t in self.threads],
        }


@dataclass(frozen=True)
class SearchMatch:
    """Search hit returned by the offline thread search engine."""

    thread_id: str
    root_subject: str
    message_id: str
    sender: str
    date_iso: str | None
    field: str
    snippet: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "thread_id": self.thread_id,
            "root_subject": self.root_subject,
            "message_id": self.message_id,
            "sender": self.sender,
            "date": self.date_iso,
            "field": self.field,
            "snippet": self.snippet,
        }
