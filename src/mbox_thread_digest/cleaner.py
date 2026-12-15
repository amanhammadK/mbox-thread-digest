"""Quote stripping and signature removal for RFC-5322 plain-text bodies."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Attribution lines introducing quoted history (single-line or wrapped 2-line).
_ON_WROTE_RE = re.compile(
    r"^\s*On\s+.{3,160}?\s+(?:wrote|said)\s*:\s*$",
    re.IGNORECASE,
)
_ON_START_RE = re.compile(r"^\s*On\s+.{3,120}$", re.IGNORECASE)
_WROTE_END_RE = re.compile(r".{0,120}(?:wrote|said)\s*:\s*$", re.IGNORECASE)

# Outlook / Exchange / Apple Mail / generic reply separators.
_ORIGINAL_MESSAGE_RE = re.compile(
    r"^\s*-{2,}\s*(?:Original Message|Forwarded message|Begin forwarded message)\s*-{0,}\s*:?\s*$",
    re.IGNORECASE,
)
_UNDERLINE_DIVIDER_RE = re.compile(r"^\s*_{8,}\s*$")
_OUTLOOK_HEADER_KEY_RE = re.compile(
    r"^\s*(?:From|Sent|Date|To|Cc|Subject)\s*:\s*\S+",
    re.IGNORECASE,
)

# Quoted lines: ">", ">>", "> >", "| "
_QUOTED_LINE_RE = re.compile(r"^\s*(?:>+\s?|\|\s)")

# RFC-3676 signature delimiter ("-- " or "--") and mobile/client footers.
_SIG_DELIMITER_RE = re.compile(r"^--\s*$")
_MOBILE_SIG_RE = re.compile(
    r"^\s*(?:"
    r"Sent from my (?:iPhone|iPad|iPod|Android|Samsung|Pixel|Galaxy|BlackBerry|mobile\s*device)|"
    r"Get Outlook for (?:iOS|Android|Mac|Windows)|"
    r"Sent via (?:Superhuman|Spark|Mail)|"
    r"Sent from Mail for Windows"
    r").*$",
    re.IGNORECASE,
)
_DISCLAIMER_RE = re.compile(
    r"^\s*(?:"
    r"(?:CONFIDENTIALITY\s+NOTICE|DISCLAIMER)\s*:?|"
    r"This\s+(?:email|e-mail|message)\s+(?:and\s+any\s+attachments?\s+)?"
    r"(?:is|are)\s+(?:intended\s+only|confidential|privileged)"
    r")",
    re.IGNORECASE,
)
_SIGN_OFF_RE = re.compile(
    r"^\s*(?:"
    r"Best(?:\s+regards|\s+wishes)?|"
    r"Kind\s+regards|"
    r"Warm\s+regards|"
    r"Regards|"
    r"Sincerely|"
    r"Cheers|"
    r"Thanks(?:\s+again|\s+a\s+lot)?|"
    r"Thank\s+you|"
    r"All\s+the\s+best|"
    r"Take\s+care|"
    r"Respectfully|"
    r"BR"
    r")\s*[,!.]?\s*$",
    re.IGNORECASE,
)
_CONTACT_LINE_RE = re.compile(
    r"(?:"
    r"https?://|www\.|@|"
    r"\+?\d[\d\s().-]{6,}\d|"
    r"\b(?:Tel|Phone|Mobile|Cell|Fax|Office|Direct|Ext|VP|CTO|CEO|Engineer|Director|Manager|Lead|Architect|Inc\.|LLC|Ltd\.)\b"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CleanResult:
    """Result of cleaning an email message body."""

    clean_body: str
    stripped_quote_lines: int
    signature_stripped: bool


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _looks_like_outlook_header_block(lines: list[str], start: int) -> bool:
    """Return True if lines starting at `start` look like From:/Sent:/To:/Subject:."""
    hits = 0
    seen_from = False
    for offset in range(min(6, len(lines) - start)):
        line = lines[start + offset].strip()
        if not line:
            if hits >= 2:
                break
            continue
        if _OUTLOOK_HEADER_KEY_RE.match(line):
            hits += 1
            if line.lower().startswith("from:"):
                seen_from = True
        else:
            break
    return seen_from and hits >= 2


def _strip_reply_history_and_quotes(lines: list[str]) -> tuple[list[str], int]:
    """Strip nested `>` quotes, attribution lines, and Outlook reply blocks."""
    kept: list[str] = []
    stripped_count = 0
    i = 0
    total = len(lines)

    while i < total:
        line = lines[i]

        # 1. Explicit Original Message / Forwarded divider: drop everything after it.
        if _ORIGINAL_MESSAGE_RE.match(line):
            stripped_count += total - i
            break

        # 2. Outlook horizontal divider followed by header block: drop remainder.
        if _UNDERLINE_DIVIDER_RE.match(line):
            next_idx = i + 1
            while next_idx < total and not lines[next_idx].strip():
                next_idx += 1
            if next_idx < total and _looks_like_outlook_header_block(lines, next_idx):
                stripped_count += total - i
                break

        # 3. Direct Outlook header block without divider (must not be line 0).
        if i > 0 and _looks_like_outlook_header_block(lines, i):
            stripped_count += total - i
            break

        # 4. Single-line "On <date>, <name> wrote:" attribution line.
        if _ON_WROTE_RE.match(line):
            # Look ahead past blank lines to see if quoted text or end-of-message follows.
            j = i + 1
            while j < total and not lines[j].strip():
                j += 1
            if j >= total or _QUOTED_LINE_RE.match(lines[j]):
                stripped_count += 1
                i += 1
                continue

        # 5. Wrapped two-line "On <date> ... \n <name> wrote:" attribution header.
        if (
            i + 1 < total
            and _ON_START_RE.match(line)
            and _WROTE_END_RE.match(lines[i + 1])
            and not _QUOTED_LINE_RE.match(line)
        ):
            j = i + 2
            while j < total and not lines[j].strip():
                j += 1
            if j >= total or _QUOTED_LINE_RE.match(lines[j]):
                stripped_count += 2
                i += 2
                continue

        # 6. Standard quoted lines starting with ">", ">>", or "| ".
        if _QUOTED_LINE_RE.match(line):
            stripped_count += 1
            i += 1
            continue

        kept.append(line)
        i += 1

    return kept, stripped_count


def _is_signature_tail(tail_lines: list[str]) -> bool:
    """Heuristic verifying that lines after a sign-off look like a signature block."""
    non_empty = [ln.strip() for ln in tail_lines if ln.strip()]
    if not non_empty:
        return True
    if len(non_empty) > 7:
        return False

    # If any line in the tail is a long prose sentence or contains a question/action,
    # it is likely body content rather than a signature.
    for ln in non_empty:
        if len(ln) > 95:
            return False
        if "?" in ln and not _CONTACT_LINE_RE.search(ln):
            return False

    # Short name/title/contact lines are characteristic of signatures.
    short_or_contact = sum(
        1 for ln in non_empty if len(ln.split()) <= 6 or _CONTACT_LINE_RE.search(ln)
    )
    return short_or_contact == len(non_empty)


def _strip_signature(lines: list[str]) -> tuple[list[str], bool]:
    """Strip standard `-- ` signatures, mobile footers, disclaimers, and trailing sign-offs."""
    # Trim trailing blank lines for cleaner tail analysis.
    trimmed = list(lines)
    while trimmed and not trimmed[-1].strip():
        trimmed.pop()

    if not trimmed:
        return [], False

    signature_stripped = False

    # Pass 1: Explicit markers scanned from top to bottom (after at least 1 non-empty content line
    # if possible, or anywhere for mobile footers / disclaimers / RFC-3676 delimiter).
    for idx, line in enumerate(trimmed):
        if _SIG_DELIMITER_RE.match(line):
            trimmed = trimmed[:idx]
            signature_stripped = True
            break
        if _MOBILE_SIG_RE.match(line) or _DISCLAIMER_RE.match(line):
            trimmed = trimmed[:idx]
            signature_stripped = True
            break

    while trimmed and not trimmed[-1].strip():
        trimmed.pop()

    if not trimmed:
        return [], signature_stripped

    # Pass 2: Trailing sign-off ("Best regards,", "Thanks,", etc.) near the end of the body.
    # Scan only the last 8 lines so we never cut an early greeting like "Thanks,".
    scan_start = max(1, len(trimmed) - 8)
    for idx in range(scan_start, len(trimmed)):
        if _SIGN_OFF_RE.match(trimmed[idx]):
            tail = trimmed[idx + 1 :]
            if _is_signature_tail(tail):
                trimmed = trimmed[:idx]
                signature_stripped = True
                break

    while trimmed and not trimmed[-1].strip():
        trimmed.pop()

    return trimmed, signature_stripped


def _collapse_blank_lines(lines: list[str]) -> str:
    """Collapse runs of multiple blank lines and strip trailing whitespace per line."""
    out: list[str] = []
    blank_run = 0
    for line in lines:
        cleaned = line.rstrip()
        if not cleaned.strip():
            blank_run += 1
            if blank_run <= 1 and out:
                out.append("")
        else:
            blank_run = 0
            out.append(cleaned)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def clean_email_body(
    raw_body: str,
    *,
    strip_quotes: bool = True,
    strip_signatures: bool = True,
) -> CleanResult:
    """Clean an email plain-text body by stripping nested quotes and signatures.

    Parameters
    ----------
    raw_body:
        Plain-text email body.
    strip_quotes:
        When True, removes nested `>` reply lines, `On ... wrote:` headers,
        and Outlook/Exchange original-message blocks.
    strip_signatures:
        When True, removes `-- ` signature blocks, mobile footers,
        confidentiality disclaimers, and trailing sign-off blocks.
    """
    if not raw_body:
        return CleanResult(clean_body="", stripped_quote_lines=0, signature_stripped=False)

    normalized = _normalize_newlines(raw_body)
    lines = normalized.split("\n")

    stripped_quotes = 0
    if strip_quotes:
        lines, stripped_quotes = _strip_reply_history_and_quotes(lines)

    sig_stripped = False
    if strip_signatures:
        lines, sig_stripped = _strip_signature(lines)

    clean_text = _collapse_blank_lines(lines)
    return CleanResult(
        clean_body=clean_text,
        stripped_quote_lines=stripped_quotes,
        signature_stripped=sig_stripped,
    )
