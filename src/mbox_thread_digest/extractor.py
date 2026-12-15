"""Extraction of participants, attachments, action items, deadlines, and questions."""

from __future__ import annotations

import re

from .models import (
    ActionItem,
    AttachmentInfo,
    ParsedMessage,
    ParticipantSummary,
    QuestionItem,
    ThreadNode,
)

# --- Deadline & Action Item Patterns ---

_MONTH_NAMES = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_WEEKDAYS = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Mon|Tue|Wed|Thu|Fri)"

_DEADLINE_PATTERNS: list[re.Pattern[str]] = [
    # Explicit deadline labels: "deadline: 2026-05-15", "due by May 10", "due: Friday"
    re.compile(
        rf"\b(?:due(?:\s+(?:date|by|on))?|deadline\s*:?)\s*"
        rf"(?:by\s+|on\s+)?("
        rf"\d{{4}}-\d{{2}}-\d{{2}}|"
        rf"{_MONTH_NAMES}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{4}})?|"
        rf"\d{{1,2}}\s+{_MONTH_NAMES}(?:,?\s*\d{{4}})?|"
        rf"\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|"
        rf"(?:next\s+|this\s+)?{_WEEKDAYS}(?:\s+at\s+\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm|UTC|EST|PST)?)?|"
        rf"EOD|COB|end\s+of\s+(?:day|week|month|sprint|Q[1-4])|tomorrow|today|"
        rf"\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm)\s*(?:UTC|EST|PST|GMT)?"
        rf")\b",
        re.IGNORECASE,
    ),
    # Preposition-led deadlines: "by 2026-05-15", "before Friday", "no later than May 20"
    re.compile(
        rf"\b(?:by|before|no\s+later\s+than|until|prior\s+to)\s+("
        rf"\d{{4}}-\d{{2}}-\d{{2}}|"
        rf"{_MONTH_NAMES}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{4}})?|"
        rf"\d{{1,2}}\s+{_MONTH_NAMES}(?:,?\s*\d{{4}})?|"
        rf"\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|"
        rf"(?:next\s+|this\s+)?{_WEEKDAYS}(?:\s+(?:EOD|COB|morning|afternoon|\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm)?))?|"
        rf"EOD|COB|end\s+of\s+(?:the\s+)?(?:day|week|month|sprint|Q[1-4])|"
        rf"tomorrow(?:\s+at\s+\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm)?)?|today|"
        rf"\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm)(?:\s*(?:UTC|EST|PST|GMT))?"
        rf")\b",
        re.IGNORECASE,
    ),
    # Duration deadlines: "within 24 hours", "within 3 business days"
    re.compile(
        r"\b(within\s+\d+\s+(?:hours?|business\s+days?|days?|weeks?))\b",
        re.IGNORECASE,
    ),
]

_EXPLICIT_ACTION_PREFIX_RE = re.compile(
    r"^\s*(?:[-*•]|\d+[.)])?\s*"
    r"(?:\[\s?\]\s*|(?:ACTION(?:\s+ITEM)?|TODO|TO-DO|AI|NEXT\s+STEP|FOLLOW[- ]?UP|TASK)\s*:\s*)",
    re.IGNORECASE,
)

_COMMITMENT_RE = re.compile(
    r"\b(?:"
    r"I\s*(?:'ll|will)\s+(?:send|share|update|prepare|review|fix|deploy|draft|schedule|check|follow\s+up|open|create|submit|deliver|finalize|merge|investigate|confirm|upload|provide|circulate|post|file)|"
    r"we\s+(?:need\s+to|must|should|will|'ll)\s+(?:send|share|update|prepare|review|fix|deploy|draft|schedule|check|follow\s+up|open|create|submit|deliver|finalize|merge|investigate|confirm|upload|provide|cut|ship|migrate|rotate|audit)|"
    r"please\s+(?:send|share|update|prepare|review|fix|deploy|draft|schedule|check|follow\s+up|open|create|submit|deliver|finalize|merge|investigate|confirm|upload|provide|approve|sign\s+off|verify|complete|let\s+me\s+know|add|remove)|"
    r"make\s+sure\s+to\s+\w+|"
    r"need(?:s)?\s+to\s+(?:be\s+)?(?:completed|submitted|reviewed|approved|signed|merged|deployed|updated|sent|fixed|resolved|shipped|rotated)|"
    r"assigned\s+to\s+[A-Z][\w.-]+|"
    r"[A-Z][a-z]+\s+(?:will|to)\s+(?:send|share|update|prepare|review|fix|deploy|draft|schedule|check|follow\s+up|open|create|submit|deliver|finalize|merge|investigate|confirm|upload|provide|own|lead|handle)"
    r")\b",
    re.IGNORECASE,
)

_OWNER_MENTION_RE = re.compile(r"@([A-Za-z][A-Za-z0-9._-]{1,30})")
_OWNER_ASSIGNED_RE = re.compile(r"\b[Aa]ssigned\s+to\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b")
_OWNER_LEADING_RE = re.compile(
    r"^(?:(?:ACTION(?:\s+ITEM)?|TODO|TO-DO|AI|NEXT\s+STEP|FOLLOW[- ]?UP|TASK)\s*:\s*)?"
    r"([A-Z][a-z]+)\s+(?:will|to|should|needs?\s+to)\s+",
)
_OWNER_SELF_RE = re.compile(r"\b(?:I'll|I\s+will|I\s+am\s+going\s+to)\b", re.IGNORECASE)
_OWNER_PLEASE_RE = re.compile(r"^\s*(?:([A-Z][a-z]+),?\s+)?please\b", re.IGNORECASE)

_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)]|\[\s?\])\s*")

# --- Question Detection & Resolution ---

_TRIVIAL_QUESTION_RE = re.compile(
    r"^\s*(?:"
    r"how\s+are\s+you|"
    r"how(?:'s|\s+is)\s+(?:it\s+going|everything|your\s+(?:week|day|weekend))|"
    r"hope\s+(?:you(?:'re|\s+are)\s+well|all\s+is\s+well)|"
    r"right|"
    r"make\s+sense|"
    r"sound\s+good|"
    r"makes\s+sense"
    r")\s*\??\s*$",
    re.IGNORECASE,
)

_YES_NO_QUESTION_RE = re.compile(
    r"^\s*(?:is|are|was|were|can|could|do|does|did|should|shall|will|would|have|has|had|may|might)\b",
    re.IGNORECASE,
)

_ANSWER_CUE_RE = re.compile(
    r"\b(?:"
    r"yes|yeah|yep|no|nope|correct|confirmed|confirming|done|resolved|fixed|"
    r"attached|here\s+(?:is|are)|good\s+to\s+go|approved|lgtm|sounds\s+good|"
    r"let(?:'s|\s+us)\s+(?:go\s+with|use|do|ship|keep|schedule)|"
    r"we\s+(?:decided|chose|will\s+use|switched|updated|deployed|merged)|"
    r"it(?:'s|\s+is)\s+(?:set|ready|enabled|disabled|scheduled|now|on|in)|"
    r"i(?:'ve|\s+have)\s+(?:updated|fixed|sent|attached|checked|confirmed|uploaded|merged)|"
    r"the\s+answer\s+is|to\s+answer\s+your\s+question"
    r")\b",
    re.IGNORECASE,
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "get",
        "got",
        "had",
        "has",
        "have",
        "he",
        "her",
        "here",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "let",
        "may",
        "me",
        "might",
        "more",
        "my",
        "no",
        "not",
        "now",
        "of",
        "on",
        "or",
        "our",
        "out",
        "please",
        "should",
        "so",
        "some",
        "still",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "to",
        "too",
        "up",
        "us",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "yes",
        "yet",
        "you",
        "your",
    }
)

_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _content_tokens(text: str) -> set[str]:
    return {tok for tok in _WORD_RE.findall(text.lower()) if tok not in _STOPWORDS}


def extract_participants(messages: list[ParsedMessage]) -> list[ParticipantSummary]:
    """Aggregate sender and recipient metrics across a list of messages."""
    by_email: dict[str, ParticipantSummary] = {}

    def touch(email_addr: str, name: str, date_iso: str | None) -> ParticipantSummary:
        key = (email_addr or "unknown@invalid").lower()
        entry = by_email.get(key)
        if entry is None:
            entry = ParticipantSummary(email=key)
            by_email[key] = entry
        if name and name not in entry.names:
            entry.names.append(name)
        if date_iso:
            if entry.first_seen is None or date_iso < entry.first_seen:
                entry.first_seen = date_iso
            if entry.last_seen is None or date_iso > entry.last_seen:
                entry.last_seen = date_iso
        return entry

    for msg in messages:
        sender_entry = touch(msg.sender.email, msg.sender.name, msg.date_iso)
        sender_entry.sent_count += 1

        seen_recipients: set[str] = set()
        for recipient in (*msg.to, *msg.cc):
            rec_key = (recipient.email or "").lower()
            if not rec_key or rec_key in seen_recipients:
                continue
            seen_recipients.add(rec_key)
            rec_entry = touch(rec_key, recipient.name, msg.date_iso)
            rec_entry.received_count += 1

    return sorted(
        by_email.values(),
        key=lambda p: (-p.sent_count, -p.received_count, p.email),
    )


def extract_attachments(messages: list[ParsedMessage]) -> list[AttachmentInfo]:
    """Collect attachment inventory entries across a list of messages."""
    inventory: list[AttachmentInfo] = []
    for msg in messages:
        inventory.extend(msg.attachments)
    return inventory


def _extract_deadline(text: str) -> str | None:
    for pattern in _DEADLINE_PATTERNS:
        match = pattern.search(text)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip(" .,;:")
    return None


def _infer_owner(text: str, msg: ParsedMessage) -> str | None:
    mention = _OWNER_MENTION_RE.search(text)
    if mention:
        return mention.group(1)

    assigned = _OWNER_ASSIGNED_RE.search(text)
    if assigned:
        return assigned.group(1)

    leading = _OWNER_LEADING_RE.match(text)
    if leading:
        candidate = leading.group(1)
        if candidate.lower() not in {"we", "they", "this", "that", "there", "it", "the"}:
            return candidate

    if _OWNER_SELF_RE.search(text):
        return msg.sender.name or msg.sender.email

    please_match = _OWNER_PLEASE_RE.match(text)
    if please_match:
        addressed_name = please_match.group(1)
        if addressed_name:
            return addressed_name
        if len(msg.to) == 1:
            return msg.to[0].name or msg.to[0].email

    return None


def _iter_candidate_units(clean_body: str) -> list[str]:
    """Split clean body into lines/sentences while keeping list items intact."""
    units: list[str] = []
    for raw_line in clean_body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Keep bullet/explicit action lines as whole units if concise.
        if _EXPLICIT_ACTION_PREFIX_RE.match(line) or _BULLET_PREFIX_RE.match(line):
            units.append(line)
            continue
        parts = _SENTENCE_SPLIT_RE.split(line)
        for part in parts:
            cleaned = part.strip()
            if cleaned:
                units.append(cleaned)
    return units


def extract_action_items(
    messages: list[ParsedMessage],
) -> tuple[list[ActionItem], list[ActionItem]]:
    """Extract action items and explicit deadlines from cleaned message bodies.

    Returns `(action_items, deadlines)` where `deadlines` is the subset of
    items that carry a detected deadline expression.
    """
    action_items: list[ActionItem] = []
    seen_norm: set[str] = set()

    for msg in messages:
        if not msg.clean_body:
            continue
        for unit in _iter_candidate_units(msg.clean_body):
            is_explicit = bool(_EXPLICIT_ACTION_PREFIX_RE.match(unit))
            deadline = _extract_deadline(unit)
            is_commitment = bool(_COMMITMENT_RE.search(unit))

            # Avoid capturing pure interrogative questions as action items unless explicitly
            # tagged (e.g., "ACTION:") or containing a deadline with a directive.
            if unit.endswith("?") and not is_explicit and not (deadline and is_commitment):
                continue

            if not (is_explicit or is_commitment or deadline):
                continue

            clean_text = _BULLET_PREFIX_RE.sub("", unit).strip()
            if len(clean_text) < 8:
                continue

            norm_key = re.sub(r"\s+", " ", clean_text.lower())
            if norm_key in seen_norm:
                continue
            seen_norm.add(norm_key)

            if is_explicit:
                kind = "action_item"
            elif deadline and not is_commitment:
                kind = "deadline"
            elif deadline:
                kind = "action_with_deadline"
            else:
                kind = "commitment"

            owner = _infer_owner(clean_text, msg)
            action_items.append(
                ActionItem(
                    text=clean_text,
                    kind=kind,
                    owner=owner,
                    deadline=deadline,
                    message_id=msg.message_id,
                    sender=msg.sender.display,
                    date_iso=msg.date_iso,
                )
            )

    deadlines = [item for item in action_items if item.deadline is not None]
    return action_items, deadlines


def _build_descendant_map(roots: list[ThreadNode]) -> dict[str, list[ParsedMessage]]:
    """Map each message_id to all descendant messages under it in the thread tree."""
    descendants: dict[str, list[ParsedMessage]] = {}

    def collect(node: ThreadNode) -> list[ParsedMessage]:
        below: list[ParsedMessage] = []
        for child in node.children:
            below.append(child.message)
            below.extend(collect(child))
        descendants[node.message.message_id] = below
        return below

    for root in roots:
        collect(root)
    return descendants


def _extract_questions_from_body(clean_body: str) -> list[str]:
    """Extract substantive interrogative sentences ending in `?`."""
    questions: list[str] = []
    for raw_line in clean_body.splitlines():
        line = raw_line.strip()
        if "?" not in line:
            continue
        for segment in _SENTENCE_SPLIT_RE.split(line):
            q = _BULLET_PREFIX_RE.sub("", segment).strip()
            if not q.endswith("?"):
                continue
            if len(q) < 10 or _TRIVIAL_QUESTION_RE.match(q):
                continue
            questions.append(q)
    return questions


def _first_declarative_snippet(body: str, question_tokens: set[str]) -> str:
    """Select the most relevant non-question sentence from a resolving reply."""
    candidates: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for seg in _SENTENCE_SPLIT_RE.split(line):
            cleaned = _BULLET_PREFIX_RE.sub("", seg).strip()
            if cleaned and not cleaned.endswith("?"):
                candidates.append(cleaned)

    if not candidates:
        return body.strip()[:140]

    best = max(
        candidates,
        key=lambda c: (
            len(_content_tokens(c) & question_tokens),
            1 if _ANSWER_CUE_RE.search(c) else 0,
            -len(c),
        ),
    )
    return best[:160]


def _reply_resolves_question(
    question: str,
    asker_email: str,
    candidate: ParsedMessage,
    is_direct_descendant: bool,
    total_questions_in_msg: int = 1,
) -> bool:
    """Heuristic determining whether a subsequent message answers a question."""
    body = candidate.clean_body.strip()
    if not body:
        return False

    # Same author posting another message rarely resolves their own question unless they
    # explicitly report resolution ("resolved", "found it", "confirmed", "fixed").
    same_author = candidate.sender.email.lower() == asker_email.lower()

    # Collect non-question text from the candidate reply.
    declarative_lines = [
        seg.strip()
        for line in body.splitlines()
        for seg in _SENTENCE_SPLIT_RE.split(line.strip())
        if seg.strip() and not seg.strip().endswith("?")
    ]
    declarative_text = " ".join(declarative_lines)
    if not declarative_text:
        return False

    q_tokens = _content_tokens(question)
    a_tokens = _content_tokens(declarative_text)
    overlap = len(q_tokens & a_tokens)
    has_cue = bool(_ANSWER_CUE_RE.search(declarative_text))

    if same_author:
        return has_cue and overlap >= 2

    if is_direct_descendant:
        if has_cue and overlap >= 1:
            return True
        if overlap >= 2:
            return True
        # Short direct yes/no confirmation resolves a single yes/no question without overlap.
        is_yes_no = bool(_YES_NO_QUESTION_RE.match(question))
        return (
            total_questions_in_msg == 1
            and is_yes_no
            and has_cue
            and len(declarative_text.split()) <= 18
        )

    # Non-descendant later message in the same thread requires stronger lexical alignment.
    return (has_cue and overlap >= 2) or overlap >= 3


def extract_questions(
    messages: list[ParsedMessage],
    roots: list[ThreadNode],
) -> tuple[list[QuestionItem], list[QuestionItem]]:
    """Extract thread questions and partition them into (unresolved, resolved)."""
    descendant_map = _build_descendant_map(roots)
    unresolved: list[QuestionItem] = []
    resolved: list[QuestionItem] = []
    seen_questions: set[tuple[str, str]] = set()

    for idx, msg in enumerate(messages):
        if not msg.clean_body:
            continue
        questions = _extract_questions_from_body(msg.clean_body)
        if not questions:
            continue

        direct_desc = descendant_map.get(msg.message_id, [])
        desc_ids = {m.message_id for m in direct_desc}
        later_messages = [m for m in messages[idx + 1 :] if m.message_id != msg.message_id]
        # Prefer direct tree descendants first, then any chronologically later messages.
        ordered_candidates: list[tuple[ParsedMessage, bool]] = []
        added_ids: set[str] = set()
        for d in sorted(direct_desc, key=lambda m: (m.date_iso or "", m.raw_index)):
            if d.message_id not in added_ids:
                ordered_candidates.append((d, True))
                added_ids.add(d.message_id)
        for later in later_messages:
            if later.message_id not in added_ids:
                ordered_candidates.append((later, later.message_id in desc_ids))
                added_ids.add(later.message_id)

        for q_text in questions:
            dedupe_key = (msg.message_id, q_text.lower())
            if dedupe_key in seen_questions:
                continue
            seen_questions.add(dedupe_key)

            q_tokens = _content_tokens(q_text)
            resolver: ParsedMessage | None = None
            for cand, is_desc in ordered_candidates:
                if _reply_resolves_question(
                    q_text,
                    msg.sender.email,
                    cand,
                    is_desc,
                    total_questions_in_msg=len(questions),
                ):
                    resolver = cand
                    break

            if resolver is not None:
                resolved.append(
                    QuestionItem(
                        text=q_text,
                        message_id=msg.message_id,
                        sender=msg.sender.display,
                        date_iso=msg.date_iso,
                        resolved=True,
                        resolved_by_message_id=resolver.message_id,
                        resolved_snippet=_first_declarative_snippet(resolver.clean_body, q_tokens),
                    )
                )
            else:
                unresolved.append(
                    QuestionItem(
                        text=q_text,
                        message_id=msg.message_id,
                        sender=msg.sender.display,
                        date_iso=msg.date_iso,
                        resolved=False,
                    )
                )

    return unresolved, resolved
