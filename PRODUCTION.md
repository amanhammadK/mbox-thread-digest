# email-summarizer-agent

AI agent that fetches and summarizes emails with action items and sentiment

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required |
|----------|----------|
| `OPENAI_API_KEY` | Required |

Copy `.env.example` to `.env` and fill in values.


## Tools

- **summarize_emails** — Summarize a batch of emails
- **extract_actions** — Extract action items from email text

## Docker

```bash
docker build -t email-summarizer-agent .
docker run -p 8080:8080 --env-file .env email-summarizer-agent
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
