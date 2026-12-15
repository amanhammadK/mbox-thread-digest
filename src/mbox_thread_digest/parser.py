"""Offline RFC-5322 parser for .mbox archives and .eml files/directories."""

from __future__ import annotations

import email
import email.policy
import hashlib
import mailbox
import re
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from .cleaner import clean_email_body
from .models import Address, AttachmentInfo, ParsedMessage

_MSG_ID_TOKEN_RE = re.compile(r"<([^<>\s]+)>")
_SUBJECT_PREFIX_RE = re.compile(
    r"^\s*(?:(?:re|fwd|fw|aw|sv|antw)\s*(?:\[\d+\])?\s*:\s*)+",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")


class _HTMLToTextParser(HTMLParser):
    """Lightweight stdlib HTML-to-text converter preserving block structure and quotes."""

    _BLOCK_TAGS = frozenset(
        {
            "p",
            "div",
            "br",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "hr",
            "section",
            "article",
        }
    )
    _SKIP_TAGS = frozenset({"script", "style", "head", "title"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0
        self._quote_depth = 0
        self._at_line_start = True

    def _newline(self) -> None:
        if self._chunks and not self._chunks[-1].endswith("\n"):
            self._chunks.append("\n")
        self._at_line_start = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag_l == "blockquote":
            self._newline()
            self._quote_depth += 1
            return
        if tag_l == "li":
            self._newline()
            prefix = "> " * self._quote_depth
            self._chunks.append(f"{prefix}- ")
            self._at_line_start = False
            return
        if tag_l in self._BLOCK_TAGS:
            self._newline()

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in self._SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag_l == "blockquote":
            self._newline()
            if self._quote_depth > 0:
                self._quote_depth -= 1
            return
        if tag_l in self._BLOCK_TAGS:
            self._newline()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        text = data.replace("\r\n", "\n").replace("\r", "\n")
        if not text:
            return
        lines = text.split("\n")
        for idx, segment in enumerate(lines):
            if idx > 0:
                self._newline()
            collapsed = re.sub(r"[ \t]+", " ", segment)
            if not collapsed.strip():
                if not self._at_line_start and collapsed:
                    self._chunks.append(" ")
                continue
            if self._at_line_start:
                if self._quote_depth > 0:
                    self._chunks.append("> " * self._quote_depth)
                collapsed = collapsed.lstrip()
                self._at_line_start = False
            self._chunks.append(collapsed)

    def get_text(self) -> str:
        return "".join(self._chunks).strip()


def html_to_text(html_content: str) -> str:
    """Convert an HTML email body into readable plain text using stdlib HTMLParser."""
    parser = _HTMLToTextParser()
    parser.feed(html_content)
    parser.close()
    return parser.get_text()


def decode_rfc2047(raw_value: str | None) -> str:
    """Safely decode an RFC-2047 header value into a clean single-line string."""
    if not raw_value:
        return ""
    value_str = str(raw_value)
    try:
        parts = decode_header(value_str)
    except Exception:
        return _WHITESPACE_RE.sub(" ", value_str).strip()

    decoded_segments: list[str] = []
    for segment, charset in parts:
        if isinstance(segment, bytes):
            encoding = charset or "utf-8"
            try:
                decoded_segments.append(segment.decode(encoding, errors="replace"))
            except LookupError:
                decoded_segments.append(segment.decode("utf-8", errors="replace"))
        else:
            decoded_segments.append(str(segment))
    return _WHITESPACE_RE.sub(" ", "".join(decoded_segments)).strip()


def normalize_subject(subject: str) -> str:
    """Strip reply/forward prefixes and collapse whitespace for thread matching."""
    cleaned = _WHITESPACE_RE.sub(" ", subject or "").strip()
    while True:
        updated = _SUBJECT_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def extract_message_ids(header_value: str | None) -> list[str]:
    """Extract normalized Message-ID strings from an RFC-5322 header value."""
    if not header_value:
        return []
    text = decode_rfc2047(header_value)
    matches = _MSG_ID_TOKEN_RE.findall(text)
    if matches:
        return [f"<{m.strip()}>" for m in matches if m.strip()]
    # Fallback for bare IDs without angle brackets (common in malformed exports).
    tokens = [tok.strip("<> ,;") for tok in text.split() if "@" in tok]
    return [f"<{tok}>" for tok in tokens if tok]


def _parse_addresses(raw_headers: list[str]) -> list[Address]:
    """Parse one or more RFC-5322 address headers into normalized Address objects."""
    decoded_headers = [decode_rfc2047(h) for h in raw_headers if h]
    if not decoded_headers:
        return []
    addresses: list[Address] = []
    seen: set[tuple[str, str]] = set()
    for name, addr in getaddresses(decoded_headers):
        clean_name = _WHITESPACE_RE.sub(" ", name or "").strip().strip('"')
        clean_email = (addr or "").strip().lower()
        if not clean_name and not clean_email:
            continue
        key = (clean_name.lower(), clean_email)
        if key in seen:
            continue
        seen.add(key)
        addresses.append(Address(name=clean_name, email=clean_email))
    return addresses


def _parse_date(raw_date: str | None) -> tuple[datetime | None, str | None]:
    """Parse an RFC-5322 Date header into a UTC-normalized datetime and ISO string."""
    if not raw_date:
        return None, None
    decoded = decode_rfc2047(raw_date)
    try:
        dt = parsedate_to_datetime(decoded)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None, None
    if dt is None:
        return None, None
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return dt, dt.isoformat().replace("+00:00", "Z")


def _decode_part_text(part: Message) -> str:
    """Decode text payload from a MIME part with safe charset fallback."""
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        return raw if isinstance(raw, str) else ""
    if not isinstance(payload, (bytes, bytearray)):
        return str(payload)

    charset = part.get_content_charset() or "utf-8"
    for candidate in (charset, "utf-8", "latin-1"):
        try:
            return bytes(payload).decode(candidate, errors="replace")
        except LookupError:
            continue
    return bytes(payload).decode("utf-8", errors="replace")


def _part_byte_size(part: Message) -> int:
    """Compute decoded byte size of a MIME attachment part without disk I/O."""
    payload = part.get_payload(decode=True)
    if isinstance(payload, (bytes, bytearray)):
        return len(payload)
    raw = part.get_payload()
    if isinstance(raw, str):
        return len(raw.encode("utf-8", errors="replace"))
    return 0


def _extract_body_and_attachments(
    msg: Message,
    message_id: str,
    sender_display: str,
    date_iso: str | None,
) -> tuple[str, list[AttachmentInfo]]:
    """Extract best text body (preferring text/plain) and inventory all attachments."""
    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[AttachmentInfo] = []

    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            content_type = (part.get_content_type() or "application/octet-stream").lower()
            disposition = (part.get_content_disposition() or "").lower()
            raw_filename = part.get_filename()
            filename = decode_rfc2047(raw_filename) if raw_filename else ""

            is_attachment = (
                disposition == "attachment"
                or bool(filename)
                or (content_type not in {"text/plain", "text/html"})
            )

            if is_attachment:
                # Skip unnamed protocol metadata parts only if empty; keep named/real ones.
                size_bytes = _part_byte_size(part)
                if filename or disposition in {"attachment", "inline"} or size_bytes > 0:
                    fallback_name = (
                        filename or f"unnamed.{content_type.split('/')[-1].split(';')[0]}"
                    )
                    attachments.append(
                        AttachmentInfo(
                            filename=fallback_name,
                            content_type=content_type,
                            size_bytes=size_bytes,
                            content_disposition=disposition or "attachment",
                            message_id=message_id,
                            sender=sender_display,
                            date_iso=date_iso,
                        )
                    )
                continue

            if content_type == "text/plain":
                text = _decode_part_text(part)
                if text.strip():
                    plain_parts.append(text)
            elif content_type == "text/html":
                html_text = _decode_part_text(part)
                if html_text.strip():
                    html_parts.append(html_text)
    else:
        content_type = (msg.get_content_type() or "text/plain").lower()
        disposition = (msg.get_content_disposition() or "").lower()
        raw_filename = msg.get_filename()
        filename = decode_rfc2047(raw_filename) if raw_filename else ""
        if disposition == "attachment" or filename:
            attachments.append(
                AttachmentInfo(
                    filename=filename or "attachment.bin",
                    content_type=content_type,
                    size_bytes=_part_byte_size(msg),
                    content_disposition=disposition or "attachment",
                    message_id=message_id,
                    sender=sender_display,
                    date_iso=date_iso,
                )
            )
        elif content_type == "text/html":
            html_parts.append(_decode_part_text(msg))
        else:
            plain_parts.append(_decode_part_text(msg))

    if plain_parts:
        raw_body = "\n\n".join(plain_parts)
    elif html_parts:
        raw_body = "\n\n".join(html_to_text(chunk) for chunk in html_parts)
    else:
        raw_body = ""

    return raw_body, attachments


def _synthesize_message_id(
    subject: str,
    sender_email: str,
    date_iso: str | None,
    raw_body: str,
    raw_index: int,
) -> str:
    """Create a deterministic synthetic Message-ID when the header is missing."""
    digest = hashlib.sha1(
        f"{raw_index}|{sender_email}|{date_iso or ''}|{subject}|{raw_body[:200]}".encode(
            "utf-8", errors="replace"
        )
    ).hexdigest()[:16]
    return f"<synthetic-{digest}@local.invalid>"


def parse_email_message(
    msg: Message,
    *,
    source_path: str = "",
    raw_index: int = 0,
    strip_quotes: bool = True,
    strip_signatures: bool = True,
) -> ParsedMessage:
    """Parse an stdlib `email.message.Message` into a `ParsedMessage`."""
    subject = decode_rfc2047(msg.get("Subject")) or "(no subject)"
    norm_subject = normalize_subject(subject)

    senders = _parse_addresses(msg.get_all("From", []))
    sender = senders[0] if senders else Address(name="", email="unknown@invalid")
    to_addrs = _parse_addresses(msg.get_all("To", []))
    cc_addrs = _parse_addresses(msg.get_all("Cc", []))

    dt, date_iso = _parse_date(msg.get("Date"))

    raw_msg_ids = extract_message_ids(msg.get("Message-ID"))
    in_reply_to_ids = extract_message_ids(msg.get("In-Reply-To"))
    in_reply_to = in_reply_to_ids[0] if in_reply_to_ids else None

    references: list[str] = []
    for ref_header in msg.get_all("References", []):
        for ref_id in extract_message_ids(ref_header):
            if ref_id not in references:
                references.append(ref_id)

    # Extract body & attachments before synthetic ID fallback so body can participate in hash.
    provisional_id = raw_msg_ids[0] if raw_msg_ids else ""
    raw_body, attachments = _extract_body_and_attachments(
        msg,
        message_id=provisional_id,
        sender_display=sender.display,
        date_iso=date_iso,
    )

    message_id = provisional_id or _synthesize_message_id(
        subject=subject,
        sender_email=sender.email,
        date_iso=date_iso,
        raw_body=raw_body,
        raw_index=raw_index,
    )
    if not provisional_id and attachments:
        attachments = [
            AttachmentInfo(
                filename=att.filename,
                content_type=att.content_type,
                size_bytes=att.size_bytes,
                content_disposition=att.content_disposition,
                message_id=message_id,
                sender=att.sender,
                date_iso=att.date_iso,
            )
            for att in attachments
        ]

    # Ensure In-Reply-To is not identical to self.
    if in_reply_to == message_id:
        in_reply_to = None
    references = [r for r in references if r != message_id]

    clean_res = clean_email_body(
        raw_body,
        strip_quotes=strip_quotes,
        strip_signatures=strip_signatures,
    )

    return ParsedMessage(
        message_id=message_id,
        in_reply_to=in_reply_to,
        references=references,
        subject=subject,
        normalized_subject=norm_subject,
        sender=sender,
        to=to_addrs,
        cc=cc_addrs,
        date=dt,
        date_iso=date_iso,
        raw_body=raw_body,
        clean_body=clean_res.clean_body,
        stripped_quote_lines=clean_res.stripped_quote_lines,
        signature_stripped=clean_res.signature_stripped,
        attachments=attachments,
        source_path=source_path,
        raw_index=raw_index,
    )


def load_eml_file(
    path: Path,
    *,
    raw_index: int = 0,
    strip_quotes: bool = True,
    strip_signatures: bool = True,
) -> ParsedMessage:
    """Load and parse a single `.eml` file."""
    raw_bytes = path.read_bytes()
    try:
        msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)
    except Exception:
        msg = email.message_from_bytes(raw_bytes, policy=email.policy.compat32)
    return parse_email_message(
        msg,
        source_path=str(path),
        raw_index=raw_index,
        strip_quotes=strip_quotes,
        strip_signatures=strip_signatures,
    )


def load_mbox_file(
    path: Path,
    *,
    start_index: int = 0,
    strip_quotes: bool = True,
    strip_signatures: bool = True,
) -> list[ParsedMessage]:
    """Load and parse all messages from an `.mbox` archive."""
    messages: list[ParsedMessage] = []
    mbox = mailbox.mbox(str(path), factory=None, create=False)
    try:
        for offset, mbox_msg in enumerate(mbox):
            raw_bytes = mbox_msg.as_bytes()
            try:
                parsed_std = email.message_from_bytes(raw_bytes, policy=email.policy.default)
            except Exception:
                parsed_std = mbox_msg
            messages.append(
                parse_email_message(
                    parsed_std,
                    source_path=str(path),
                    raw_index=start_index + offset,
                    strip_quotes=strip_quotes,
                    strip_signatures=strip_signatures,
                )
            )
    finally:
        mbox.close()
    return messages


def load_messages(
    paths: list[Path],
    *,
    recursive: bool = True,
    strip_quotes: bool = True,
    strip_signatures: bool = True,
) -> list[ParsedMessage]:
    """Load messages from any mix of `.mbox` files, `.eml` files, and directories.

    Raises `FileNotFoundError` if any input path does not exist, or `ValueError`
    if an input file has an unsupported format and is neither `.mbox` nor `.eml`.
    """
    collected: list[ParsedMessage] = []
    index = 0

    for input_path in paths:
        if not input_path.exists():
            raise FileNotFoundError(f"Input path does not exist: {input_path}")

        if input_path.is_dir():
            glob_iter = input_path.rglob("*") if recursive else input_path.glob("*")
            files = sorted(p for p in glob_iter if p.is_file())
            for file_path in files:
                suffix = file_path.suffix.lower()
                if suffix == ".eml":
                    collected.append(
                        load_eml_file(
                            file_path,
                            raw_index=index,
                            strip_quotes=strip_quotes,
                            strip_signatures=strip_signatures,
                        )
                    )
                    index += 1
                elif suffix in {".mbox", ".mbx"}:
                    batch = load_mbox_file(
                        file_path,
                        start_index=index,
                        strip_quotes=strip_quotes,
                        strip_signatures=strip_signatures,
                    )
                    collected.extend(batch)
                    index += len(batch)
        else:
            suffix = input_path.suffix.lower()
            if suffix == ".eml":
                collected.append(
                    load_eml_file(
                        input_path,
                        raw_index=index,
                        strip_quotes=strip_quotes,
                        strip_signatures=strip_signatures,
                    )
                )
                index += 1
            elif suffix in {".mbox", ".mbx"}:
                batch = load_mbox_file(
                    input_path,
                    start_index=index,
                    strip_quotes=strip_quotes,
                    strip_signatures=strip_signatures,
                )
                collected.extend(batch)
                index += len(batch)
            else:
                # Sniff file header: starts with "From " -> mbox, else try RFC-5322 eml.
                head = input_path.read_bytes()[:256]
                if head.startswith(b"From "):
                    batch = load_mbox_file(
                        input_path,
                        start_index=index,
                        strip_quotes=strip_quotes,
                        strip_signatures=strip_signatures,
                    )
                    collected.extend(batch)
                    index += len(batch)
                elif b":" in head:
                    collected.append(
                        load_eml_file(
                            input_path,
                            raw_index=index,
                            strip_quotes=strip_quotes,
                            strip_signatures=strip_signatures,
                        )
                    )
                    index += 1
                else:
                    raise ValueError(
                        f"Unsupported file format (expected .mbox or .eml): {input_path}"
                    )

    return collected
