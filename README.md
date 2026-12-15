# mbox-thread-digest

Offline pure-Python CLI and library for parsing `.mbox` archives and `.eml` directories, reconstructing RFC-5322 conversation trees, stripping nested reply quotes and signatures, extracting participants, attachments, unresolved questions, and explicit deadlines/action items, and exporting searchable JSON or Markdown thread digests.

No external runtime dependencies. Everything runs strictly on Python 3.10+ stdlib (`mailbox`, `email`, `html.parser`, `argparse`, `json`).

## Architecture

```text
  .mbox file(s) / .eml file(s) / directory
                     |
                     v
       +---------------------------+
       |  parser.py (RFC-5322)     |  Decode RFC-2047 headers, text/plain + HTML fallback,
       |  + cleaner.py             |  strip '>' quotes, Outlook blocks, and signatures
       +---------------------------+
                     |
                     v
       +---------------------------+
       |  threading.py (JWZ-style) |  Link References / In-Reply-To chains, handle cycles
       |                           |  and missing parents, optional subject-merge fallback
       +---------------------------+
                     |
                     v
       +---------------------------+
       |  extractor.py             |  Participants, attachment inventory, action items &
       |                           |  deadlines, unresolved vs. resolved thread questions
       +---------------------------+
                     |
                     v
       +---------------------------+
       |  formatter.py / cli.py    |  Markdown digests (single or split), searchable JSON,
       |                           |  compact inspect/attachment tables, offline search
       +---------------------------+
```

## Installation

Install directly from GitHub (Python 3.10+):

```bash
pip install git+https://github.com/amanhammadK/mbox-thread-digest.git
```

Or run from a local checkout:

```bash
git clone https://github.com/amanhammadK/mbox-thread-digest.git
cd mbox-thread-digest
pip install -e .
```

## Quick Start

### 1. Inspect threads in an archive

```bash
mbox-thread-digest inspect ./mail-export.mbox
```

Sample output:

```text
Source: ./mail-export.mbox
Summary: 2 thread(s), 3 message(s), 2 attachment(s), 3 action item(s), 1 unresolved question(s)

THREAD ID     MSGS  OPEN Q  ACTIONS  ATT  LATEST            SUBJECT
------------------------------------------------------------------------------------
c2a4d89e1f03     2       1        2    1  2026-05-18 10:30  v2.4 Production Cutover
7b91e04c2a11     1       0        1    1  2026-05-19 15:00  May Cloud Invoice
```

### 2. Generate a Markdown digest

```bash
mbox-thread-digest digest ./mail-export.mbox --output digest.md
```

Split each reconstructed thread into its own Markdown file inside a directory:

```bash
mbox-thread-digest digest ./eml-folder/ --split-threads --output ./digests/
```

Export full structured, searchable JSON:

```bash
mbox-thread-digest digest ./mail-export.mbox --format json --output digest.json
```

### 3. Search across quote-stripped threads

Because nested reply quotes are stripped before indexing, search matches point to the message that actually introduced a statement rather than every later reply that quoted it:

```bash
mbox-thread-digest search "rollback checklist" ./mail-export.mbox --scope body
```

Regex search across attachments:

```bash
mbox-thread-digest search "invoice-.*\.pdf" ./mail-export.mbox --regex --scope attachment
```

### 4. Audit attachment inventories

```bash
mbox-thread-digest attachments ./mail-export.mbox --ext pdf
```

## Subcommands and Flags

| Subcommand | Description | Key Flags |
| --- | --- | --- |
| `digest <inputs...>` | Render full Markdown or JSON thread digests | `-f {markdown,json}`, `-o <path>`, `--split-threads`, `--no-bodies`, `--include-raw-body`, `--sort {latest,oldest,messages,subject}` |
| `inspect <inputs...>` | Print compact thread overview table or JSON summary | `-f {table,json}`, `--sort {latest,oldest,messages,subject}` |
| `search <query> <inputs...>` | Search across cleaned bodies, subjects, actions, or attachments | `--regex`, `--case-sensitive`, `--scope {all,body,subject,action,attachment}`, `-f {markdown,json}` |
| `attachments <inputs...>` | List attachment metadata (filename, MIME type, size, sender) | `--ext <ext>`, `--mime <substring>`, `-f {table,json}` |

Common input and filtering flags supported by all subcommands:

| Flag | Description |
| --- | --- |
| `--no-recursive` | Do not recurse into subdirectories when scanning `.eml` folders |
| `--keep-quotes` | Preserve nested `>` reply lines and Outlook original-message blocks |
| `--keep-signatures` | Preserve `-- ` signatures, mobile footers, and sign-off blocks |
| `--no-subject-merge` | Disable normalized-subject fallback for clients that omit `In-Reply-To` |
| `--since <ISO-DATE>` | Include only messages on or after an ISO-8601 date (e.g. `2026-05-01`) |
| `--until <ISO-DATE>` | Include only messages on or before an ISO-8601 date |
| `--participant <STR>` | Filter to threads involving a matching email address or display name |
| `--subject <STR>` | Filter to threads whose root subject contains a substring |
| `--min-messages <N>` | Only include threads with at least `N` messages |

## Python API

```python
from pathlib import Path
from mbox_thread_digest import build_archive_digest, render_archive_markdown, search_digest

digest = build_archive_digest([Path("archive.mbox")])
markdown = render_archive_markdown(digest)
matches = search_digest(digest, "deadline", scope="action")
```

## Development and Testing

```bash
pip install -e ".[dev]"
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. Copyright (c) 2026 Aman Hammad.
