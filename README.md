# Email Summarizer Agent

<p align="center">
  <img src="https://img.shields.io/badge/version-1.0.0-blue.svg" alt="Version">
  <img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License">
  <img src="https://img.shields.io/badge/node-20.x-brightgreen.svg" alt="Node.js">
  <img src="https://img.shields.io/badge/typescript-strict-yellow.svg" alt="TypeScript">
  <img src="https://img.shields.io/badge/MCP-Server-orange.svg" alt="MCP">
  <img src="https://img.shields.io/badge/LLM-OpenAI-purple.svg" alt="LLM">
</p>

<p align="center">
  <b>Automated Email Analysis and Action Item Extraction</b><br>
  <i>Summarize emails, extract action items with deadlines, detect sentiment and priority, and identify follow-ups needed.</i>
</p>

---

## What It Does

Email Summarizer Agent is an MCP server that analyzes email content and extracts structured information. It produces concise summaries, identifies action items with deadlines and assignees, assesses sentiment and priority, and flags questions and decisions that need attention.

When no LLM API key is configured, a deterministic NLP engine extracts information using pattern matching and keyword scoring.

### Core Capabilities

| Capability | Description |
|-----------|-------------|
| Email Summarization | Produces concise summaries with key message, action count, and tone |
| Action Item Extraction | Identifies tasks with deadlines, assignees, and urgency levels |
| Sentiment Analysis | Positive / neutral / negative detection with weighted scoring |
| Priority Detection | Urgent / high / normal / low based on content signals and action items |
| Key Points Extraction | Scores sentences by importance and returns the top 5 |
| Question Detection | Extracts all questions from the email |
| Decision Extraction | Identifies decisions, agreements, and resolutions |
| Follow-up Detection | Flags items needing response, with urgency |
| Sender and Subject | Extracts sender name and email subject line |
| Date Extraction | Pulls all mentioned dates and deadlines |

---

## Architecture

```
┌──────────────────────────────────────────────────┐
│              MCP Client / Host                    │
└─────────────────────┬────────────────────────────┘
                      │ MCP Protocol
┌─────────────────────▼────────────────────────────┐
│         Email Summarizer Agent                    │
│                                                   │
│  ┌──────────────────┐                             │
│  │  summarize_      │                             │
│  │  emails          │                             │
│  └────────┬─────────┘                             │
│           │                                       │
│  ┌────────▼──────────────────────────────────┐   │
│  │  Analysis Pipeline                        │   │
│  │  + Sender/Subject extraction              │   │
│  │  + Action item detection (urgency/deadline)│   │
│  │  + Sentiment scoring                      │   │
│  │  + Priority assessment                    │   │
│  │  + Key point extraction                   │   │
│  │  + Question/decision extraction           │   │
│  │  + Follow-up detection                    │   │
│  │  + Summary generation                     │   │
│  └───────────────────────────────────────────┘   │
└──────────────────────────────────────────────────┘
```

---

## Quick Start

### Prerequisites

- Node.js 18+
- npm

### Installation

```bash
git clone https://github.com/your-org/email-summarizer-agent.git
cd email-summarizer-agent
npm install
cp .env.example .env
```

### Run the Server

```bash
npm run build
npm start
```

SSE endpoint: `http://localhost:8080/sse`

---

## MCP Tool

### `summarize_emails`

Summarize one or more email messages and extract action items.

**Input:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `emails` | string | Yes | Raw email text(s) |
| `tone` | string | No | Summary tone: `concise`, `formal`, or `bullet` |

**Output:**

```json
{
  "status": "completed",
  "result": {
    "summary": "Key message: Q3 revenue exceeded targets by 12%. 3 action item(s) require attention. 1 decision(s) made. Tone: positive.",
    "action_items": [
      {
        "task": "Please review the attached Q3 financial report and provide feedback by Friday",
        "deadline": "by Friday",
        "assignee": null,
        "urgency": "high",
        "completed": false
      }
    ],
    "sentiment": "positive",
    "priority": "high",
    "key_points": [
      "Q3 revenue exceeded targets by 12 percent",
      "New enterprise contract signed with Acme Corp",
      "Team expanded to 12 engineers"
    ],
    "sender": "Sarah Chen",
    "subject": "Q3 Results - Great Quarter!",
    "dates_mentioned": ["2026-08-15", "Friday"],
    "questions": ["Can you review the attached report?"],
    "decisions": ["We have decided to expand the sales team in Q4"],
    "follow_ups_needed": [
      { "email": "Can you review the attached report?", "reason": "Question requires response", "urgency": "high" }
    ]
  },
  "timestamp": "2026-08-15T10:30:00Z"
}
```

---

## Extraction Details

### Action Item Detection

Action items are detected through sentence-level pattern matching:

| Pattern | Example |
|---------|---------|
| Request phrases | "please", "could you", "can you", "would you" |
| Obligation phrases | "need to", "must", "should", "required to" |
| Deadline phrases | "by Monday", "EOD", "end of week", "ASAP" |
| Completion status | "done", "completed", "finished", "resolved" |

### Priority Assessment

| Priority | Triggers |
|----------|----------|
| Urgent | ASAP, emergency, critical, immediately, drop everything |
| High | Deadline mentioned, 3+ action items, negative sentiment with actions |
| Normal | Default |
| Low | "whenever", "no rush", "FYI", "no action needed" |

### Sentiment Scoring

Uses weighted keyword dictionaries (positive and negative) with negation handling. Scores are accumulated per word with intensifier support (e.g., "very angry" scores higher than "angry").

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | -- | OpenAI API key (enables LLM mode) |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | LLM API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name |
| `PORT` | `8080` | Server port |

---

## Testing

```bash
npm test
```

---

## Development

| Command | Description |
|---------|-------------|
| `npm run dev` | Start with watch mode (tsx) |
| `npm run build` | Compile TypeScript |
| `npm start` | Run compiled output |
| `npm test` | Run test suite |

---

## License

MIT
