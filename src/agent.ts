import { processItem } from "./core.js";

export interface EmailSummary {
  summary: string;
  actionItems: string[];
  sentiment: "positive" | "neutral" | "negative";
  people: string[];
}

export async function summarize(emails: string, tone = "concise"): Promise<EmailSummary> {
  const result = await processItem(emails, { tone });
  return result.result as EmailSummary;
}

export async function run(args: any): Promise<any> {
  const emails = args.emails || args.input || "";
  const result = await processItem(emails, { tone: args.tone || "concise" });
  return { configured: true, ...result };
}
