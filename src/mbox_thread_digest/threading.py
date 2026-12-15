"""RFC-5322 conversation tree reconstruction (JWZ-inspired threading)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .models import ParsedMessage, ThreadNode

_EPOCH_MAX = datetime(9999, 12, 31, tzinfo=timezone.utc)


@dataclass
class _Container:
    """Internal threading container (may be a ghost placeholder with message=None)."""

    msg_id: str
    message: ParsedMessage | None = None
    parent: _Container | None = None
    children: list[_Container] = field(default_factory=list)

    def has_ancestor(self, candidate: _Container) -> bool:
        curr = self.parent
        while curr is not None:
            if curr is candidate:
                return True
            curr = curr.parent
        return False

    def add_child(self, child: _Container) -> None:
        if child is self or self.has_ancestor(child):
            return
        if child.parent is self:
            return
        if child.parent is not None and child in child.parent.children:
            child.parent.children.remove(child)
        child.parent = self
        self.children.append(child)


@dataclass
class ReconstructedThread:
    """Intermediate reconstructed thread tree before analytics extraction."""

    thread_id: str
    root_subject: str
    roots: list[ThreadNode]
    messages: list[ParsedMessage]
    missing_parent_ids: list[str]


def _message_sort_key(msg: ParsedMessage) -> tuple[datetime, int, str]:
    return (msg.date or _EPOCH_MAX, msg.raw_index, msg.message_id)


def _container_earliest_key(container: _Container) -> tuple[datetime, int, str]:
    keys: list[tuple[datetime, int, str]] = []
    stack = [container]
    while stack:
        node = stack.pop()
        if node.message is not None:
            keys.append(_message_sort_key(node.message))
        stack.extend(node.children)
    if keys:
        return min(keys)
    return (_EPOCH_MAX, 10**9, container.msg_id)


def _collect_real_messages(container: _Container) -> list[ParsedMessage]:
    msgs: list[ParsedMessage] = []
    stack = [container]
    while stack:
        node = stack.pop()
        if node.message is not None:
            msgs.append(node.message)
        stack.extend(node.children)
    return msgs


def _collect_missing_ids(container: _Container) -> list[str]:
    missing: list[str] = []
    stack = [container]
    while stack:
        node = stack.pop()
        if node.message is None:
            missing.append(node.msg_id)
        stack.extend(node.children)
    return sorted(set(missing))


def _container_to_thread_nodes(
    container: _Container,
    parent_id: str | None = None,
    depth: int = 0,
) -> list[ThreadNode]:
    """Convert container hierarchy into ThreadNode trees, promoting past ghost placeholders."""
    sorted_children = sorted(container.children, key=_container_earliest_key)

    if container.message is None:
        # Ghost container: promote real descendants up while preserving their subtrees.
        promoted: list[ThreadNode] = []
        for child in sorted_children:
            promoted.extend(_container_to_thread_nodes(child, parent_id=parent_id, depth=depth))
        return promoted

    node = ThreadNode(
        message=container.message,
        parent_id=parent_id,
        depth=depth,
        children=[],
    )
    for child in sorted_children:
        node.children.extend(
            _container_to_thread_nodes(
                child,
                parent_id=container.message.message_id,
                depth=depth + 1,
            )
        )
    return [node]


def _compute_thread_id(roots: list[ThreadNode], root_subject: str) -> str:
    seed = roots[0].message.message_id if roots else root_subject
    return hashlib.sha1(seed.encode("utf-8", errors="replace")).hexdigest()[:12]


def build_threads(
    messages: list[ParsedMessage],
    *,
    merge_by_subject: bool = True,
) -> list[ReconstructedThread]:
    """Reconstruct conversation threads from RFC-5322 Message-ID/In-Reply-To/References.

    Algorithm:
    1. Build an ID table mapping each Message-ID (and referenced ancestor) to a container.
    2. Link containers along each message's References chain, then In-Reply-To, rejecting
       cycles or self-references.
    3. Optionally merge separate root threads whose normalized subject matches (handling
       mail clients that omit In-Reply-To/References on `Re:` replies).
    4. Convert containers to sorted `ThreadNode` trees while recording missing ancestor IDs.
    """
    if not messages:
        return []

    id_table: dict[str, _Container] = {}

    def get_container(msg_id: str) -> _Container:
        existing = id_table.get(msg_id)
        if existing is None:
            existing = _Container(msg_id=msg_id)
            id_table[msg_id] = existing
        return existing

    # Step 1: Register real messages (deduplicate duplicate Message-IDs gracefully).
    unique_messages: list[ParsedMessage] = []
    seen_real_ids: set[str] = set()
    for msg in messages:
        if msg.message_id in seen_real_ids:
            continue
        seen_real_ids.add(msg.message_id)
        container = get_container(msg.message_id)
        container.message = msg
        unique_messages.append(msg)

    # Step 2: Link References chains and In-Reply-To parent links.
    for msg in unique_messages:
        msg_container = get_container(msg.message_id)

        # Build ordered ancestor chain: References + In-Reply-To (if not already last).
        chain: list[str] = list(msg.references)
        if msg.in_reply_to and (not chain or chain[-1] != msg.in_reply_to):
            if msg.in_reply_to in chain:
                chain.remove(msg.in_reply_to)
            chain.append(msg.in_reply_to)

        prev_container: _Container | None = None
        for ancestor_id in chain:
            anc_container = get_container(ancestor_id)
            if (
                prev_container is not None
                and anc_container.parent is None
                and anc_container is not prev_container
                and not prev_container.has_ancestor(anc_container)
            ):
                prev_container.add_child(anc_container)
            prev_container = anc_container

        if (
            prev_container is not None
            and prev_container is not msg_container
            and not prev_container.has_ancestor(msg_container)
        ):
            # Prefer explicit In-Reply-To/References parent even if previously linked via chain.
            prev_container.add_child(msg_container)

    # Step 3: Collect top-level root containers that contain at least one real message.
    root_containers = [
        c for c in id_table.values() if c.parent is None and _collect_real_messages(c)
    ]

    # Step 4: Optional subject-based merging for clients that dropped reply headers.
    if merge_by_subject and len(root_containers) > 1:
        root_containers.sort(key=_container_earliest_key)
        subject_map: dict[str, _Container] = {}
        merged_roots: list[_Container] = []

        for root in root_containers:
            real_msgs = sorted(_collect_real_messages(root), key=_message_sort_key)
            norm_subj = real_msgs[0].normalized_subject.lower() if real_msgs else ""
            if not norm_subj or norm_subj == "(no subject)":
                merged_roots.append(root)
                continue

            existing_root = subject_map.get(norm_subj)
            if existing_root is None:
                subject_map[norm_subj] = root
                merged_roots.append(root)
            else:
                # Attach later root under the earliest message of existing_root if it's a real
                # container, otherwise attach under existing_root directly.
                target = existing_root
                if target.message is None and target.children:
                    earliest_child = min(target.children, key=_container_earliest_key)
                    if earliest_child.message is not None:
                        target = earliest_child
                target.add_child(root)

        root_containers = merged_roots

    # Step 5: Materialize ReconstructedThread objects sorted by latest activity descending.
    threads: list[ReconstructedThread] = []
    for root in root_containers:
        missing_ids = _collect_missing_ids(root)
        thread_nodes = _container_to_thread_nodes(root, parent_id=None, depth=0)
        if not thread_nodes:
            continue

        all_msgs: list[ParsedMessage] = []
        for tn in thread_nodes:
            all_msgs.extend(node.message for node in tn.walk())
        all_msgs.sort(key=_message_sort_key)

        root_subject = all_msgs[0].normalized_subject or all_msgs[0].subject or "(no subject)"
        thread_id = _compute_thread_id(thread_nodes, root_subject)
        threads.append(
            ReconstructedThread(
                thread_id=thread_id,
                root_subject=root_subject,
                roots=thread_nodes,
                messages=all_msgs,
                missing_parent_ids=missing_ids,
            )
        )

    threads.sort(
        key=lambda t: (
            max(
                (m.date for m in t.messages if m.date is not None),
                default=datetime.min.replace(tzinfo=timezone.utc),
            ),
            t.root_subject.lower(),
        ),
        reverse=True,
    )
    return threads
