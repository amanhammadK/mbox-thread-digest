import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";
import { run } from "./agent.js";

export const server = new Server(
  { name: "email-summarizer-agent", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "summarize_emails",
      description: "Summarize one or more email messages and extract action items",
      inputSchema: {
        type: "object",
        properties: {
          emails: { type: "string", description: "Raw email text(s), separated by a delimiter" },
          tone: { type: "string", description: "Summary tone: concise, formal, or bullet" },
        },
        required: ["emails"],
      },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  if (name === "summarize_emails") {
    const result = await run(args);
    return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
  }
  throw new Error("Unknown tool");
});
