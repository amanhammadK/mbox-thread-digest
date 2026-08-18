import { chat, extractJSON, isConfigured } from "./llm.js";

interface EmailSummary {
  summary: string;
  action_items: ActionItem[];
  sentiment: "positive" | "neutral" | "negative";
  priority: "urgent" | "high" | "normal" | "low";
  key_points: string[];
  sender: string;
  subject: string;
  dates_mentioned: string[];
  questions: string[];
  decisions: string[];
  follow_ups_needed: FollowUp[];
}

interface ActionItem {
  task: string;
  deadline: string | null;
  assignee: string | null;
  urgency: "urgent" | "high" | "normal" | "low";
  completed: boolean;
}

interface FollowUp {
  email: string;
  reason: string;
  urgency: "urgent" | "high" | "normal" | "low";
}

function validateInput(input: string): void {
  if (!input || typeof input !== "string") {
    throw new Error("Input must be a non-empty string containing email content");
  }
  if (input.trim().length < 10) {
    throw new Error("Email content is too short to summarize");
  }
}

function extractSender(text: string): string {
  const patterns = [
    /^From:\s*(.+)$/im,
    /^Sent by:\s*(.+)$/im,
    /^On behalf of\s*(.+?)[\s<]/im,
    /^[-]\s*(.+?)\s*<.+?>/im,
    /^([A-Z][a-z]+ [A-Z][a-z]+)\s*<.+?>/m,
    /^(\w[\w.-]+@[\w.-]+\.\w+)/m,
  ];
  for (const p of patterns) {
    const m = text.match(p);
    if (m) return m[1].trim();
  }
  return "Unknown Sender";
}

function extractSubject(text: string): string {
  const patterns = [
    /^Subject:\s*(.+)$/im,
    /^Re:\s*(.+)$/im,
    /^Fwd?:\s*(.+)$/im,
    /^Topic:\s*(.+)$/im,
    /^Regarding:\s*(.+)$/im,
  ];
  for (const p of patterns) {
    const m = text.match(p);
    if (m) return m[1].trim();
  }
  const lines = text.split("\n").filter(l => l.trim().length > 0);
  if (lines.length > 0) {
    const first = lines[0].trim();
    if (first.length < 120 && !first.includes(".")) return first;
  }
  return "No Subject";
}

function extractDates(text: string): string[] {
  const datePatterns = [
    /\b(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})\b/g,
    /\b(\d{4}-\d{2}-\d{2})\b/g,
    /\b(\w+ \d{1,2},? \d{4})\b/g,
    /\b(\d{1,2}\s+\w+\s+\d{4})\b/g,
    /\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s*\d{4}\b/gi,
    /\b(today|tomorrow|next week|next month|end of week|end of day|EOD|EOW|eod|eow)\b/gi,
    /\b(by\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b/gi,
  ];
  const dates = new Set<string>();
  for (const p of datePatterns) {
    let m;
    while ((m = p.exec(text)) !== null) {
      dates.add(m[1] || m[0]);
    }
  }
  return [...dates].slice(0, 10);
}

function extractActionItems(text: string): ActionItem[] {
  const sentences = text
    .replace(/\n+/g, " ")
    .split(/(?<=[.!?])\s+/)
    .map(s => s.trim())
    .filter(s => s.length > 5);

  const actionPatterns = [
    /\b(please|kindly|pls)\b/i,
    /\b(need to|needs to|have to|must|should|required to)\b/i,
    /\b(action required|action needed|urgent|asap)\b/i,
    /\b(could you|can you|would you)\b/i,
    /\b(responsible for|in charge of|tasked with)\b/i,
    /\b(deadline|due date|by\s+(?:monday|tuesday|wednesday|thursday|friday|end))/i,
    /\b(complete|finish|deliver|submit|send|review|approve|update|fix|implement)\b/i,
  ];

  const deadlinePattern = /\b(by\s+(?:\w+\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*\d{4})?|(?:eod|end of (?:day|week|month)|eow|tomorrow|next\s+\w+)))/i;
  const assigneePattern = /\b(@\w+|(\w+)\s+(?:should|needs? to|must|will|is responsible))/i;

  const items: ActionItem[] = [];
  for (const sentence of sentences) {
    const isAction = actionPatterns.some(p => p.test(sentence));
    if (!isAction) continue;

    const deadlineMatch = sentence.match(deadlinePattern);
    const assigneeMatch = sentence.match(assigneePattern);

    let urgency: "urgent" | "high" | "normal" | "low" = "normal";
    if (/\b(asap|urgent|immediately|critical)\b/i.test(sentence)) urgency = "urgent";
    else if (/\b(deadline|due|by\s+\w+day)\b/i.test(sentence)) urgency = "high";

    const completed = /\b(done|completed|finished|resolved|fixed)\b/i.test(sentence);

    items.push({
      task: sentence.replace(/[.!?]+$/, "").trim(),
      deadline: deadlineMatch ? deadlineMatch[1].trim() : null,
      assignee: assigneeMatch ? (assigneeMatch[1] || assigneeMatch[2]) : null,
      urgency,
      completed,
    });
  }
  return items.slice(0, 10);
}

function extractQuestions(text: string): string[] {
  const questionPattern = /[^.!?\n]*\?/g;
  const questions: string[] = [];
  let m;
  while ((m = questionPattern.exec(text)) !== null) {
    const q = m[0].trim();
    if (q.length > 5) questions.push(q);
  }
  return questions.slice(0, 10);
}

function extractDecisions(text: string): string[] {
  const decisionPatterns = [
    /\b(we have decided|decision made|agreed to|finalized|concluded|approved|confirmed)\b[^.!?]*[.!?]/gi,
    /\b(it was decided|we will proceed|going forward|from now on)\b[^.!?]*[.!?]/gi,
    /\b(resolution|outcome|verdict)\s*[:]\s*[^.!?]+[.!?]/gi,
  ];
  const decisions: string[] = [];
  for (const p of decisionPatterns) {
    let m;
    while ((m = p.exec(text)) !== null) {
      const d = m[0].trim();
      if (d.length > 10) decisions.push(d);
    }
  }
  return [...new Set(decisions)].slice(0, 5);
}

function analyzeSentiment(text: string): "positive" | "neutral" | "negative" {
  const lower = text.toLowerCase();

  const positiveWords: Record<string, number> = {
    thank: 1, thanks: 1.5, grateful: 2, appreciate: 2, excellent: 2.5,
    great: 1.5, good: 1, wonderful: 2, fantastic: 2.5, amazing: 2.5,
    perfect: 2, love: 2, happy: 1.5, pleased: 1.5, congratulations: 2,
    well done: 2, awesome: 2, brilliant: 2, helpful: 1.5, impressed: 2,
    delighted: 2, excited: 1.5, success: 1.5, achieve: 1.5, progress: 1,
    opportunity: 1, welcome: 1, glad: 1, pleasure: 1,
  };

  const negativeWords: Record<string, number> = {
    problem: -1.5, issue: -1, error: -1.5, fail: -2, failure: -2,
    urgent: -1, critical: -2, broken: -2, wrong: -1.5, bad: -1.5,
    terrible: -2.5, awful: -2.5, horrible: -2.5, angry: -2, frustrated: -2,
    disappointed: -2, concerned: -1, worried: -1, risk: -1.5, delay: -1.5,
    late: -1, missed: -1.5, cancel: -1.5, reject: -2, decline: -1.5,
    complaint: -2, unacceptable: -2.5, poor: -1.5, worse: -2, worst: -2.5,
    unfortunately: -2, sorry: -1, regret: -2, threat: -2, loss: -2,
  };

  let score = 0;
  for (const [word, weight] of Object.entries(positiveWords)) {
    const regex = new RegExp(`\\b${word}\\w*\\b`, "gi");
    const matches = lower.match(regex);
    if (matches) score += weight * matches.length;
  }
  for (const [word, weight] of Object.entries(negativeWords)) {
    const regex = new RegExp(`\\b${word}\\w*\\b`, "gi");
    const matches = lower.match(regex);
    if (matches) score += weight * matches.length;
  }

  const exclamations = (text.match(/!/g) || []).length;
  const questions = (text.match(/\?/g) || []).length;
  if (exclamations > 3) score += exclamations * 0.3;
  if (questions > 3) score -= 0.5;

  const negationPattern = /\b(not|no|never|neither|nor|don't|doesn't|didn't|won't|wouldn't|shouldn't|can't|cannot|isn't|aren't|wasn't|weren't)\b/gi;
  const negations = (lower.match(negationPattern) || []).length;
  if (negations > 2) score -= negations * 0.3;

  if (score > 3) return "positive";
  if (score < -3) return "negative";
  return "neutral";
}

function detectPriority(
  text: string,
  actionItems: ActionItem[],
  sentiment: string
): "urgent" | "high" | "normal" | "low" {
  const lower = text.toLowerCase();

  if (/\b(asap|emergency|critical|immediately|urgent|drop everything)\b/i.test(lower)) return "urgent";
  if (/\b(deadline|time.?sensitive|expedite|priority|first thing)\b/i.test(lower)) {
    if (actionItems.some(a => a.urgency === "urgent")) return "urgent";
    return "high";
  }
  if (actionItems.length > 3) return "high";
  if (actionItems.some(a => a.deadline)) return "high";
  if (sentiment === "negative" && actionItems.length > 0) return "high";

  if (/\b(whenever|no rush|at your convenience|fyi|for your info|no action needed)\b/i.test(lower)) return "low";

  return "normal";
}

function extractFollowUps(text: string, questions: string[], actionItems: ActionItem[]): FollowUp[] {
  const followUps: FollowUp[] = [];

  for (const q of questions) {
    let urgency: "urgent" | "high" | "normal" | "low" = "normal";
    if (/\b(urgent|asap|critical|deadline)\b/i.test(q)) urgency = "high";

    followUps.push({
      email: q,
      reason: "Question requires response",
      urgency,
    });
  }

  const replyPatterns = [
    /\b(reply|respond|get back|follow up|circle back|let me know)\b/i,
    /\b(thoughts\?|opinion\?|feedback\?|confirm\?|agree\?)\b/i,
  ];

  const sentences = text.split(/[.!?]+/).filter(s => s.trim().length > 5);
  for (const sentence of sentences) {
    if (replyPatterns.some(p => p.test(sentence))) {
      const already = followUps.some(f => f.email.includes(sentence.trim().slice(0, 30)));
      if (!already) {
        followUps.push({
          email: sentence.trim(),
          reason: "Explicitly requests response",
          urgency: /\b(urgent|asap|critical)\b/i.test(sentence) ? "high" : "normal",
        });
      }
    }
  }

  for (const item of actionItems) {
    if (item.assignee && !item.completed) {
      followUps.push({
        email: `Follow up on: ${item.task}`,
        reason: `Assigned to ${item.assignee} â€” needs completion confirmation`,
        urgency: item.urgency,
      });
    }
  }

  return followUps.slice(0, 10);
}

function generateKeyPoints(
  text: string,
  actionItems: ActionItem[],
  questions: string[],
  decisions: string[]
): string[] {
  const sentences = text
    .replace(/\n+/g, " ")
    .split(/(?<=[.!?])\s+/)
    .map(s => s.trim())
    .filter(s => s.length > 15 && s.length < 300);

  const scoringTerms: Record<string, number> = {
    important: 3, please: 2, need: 2, must: 2, should: 2,
    decision: 3, agreed: 2, confirmed: 2, deadline: 2.5, due: 2,
    critical: 3, key: 2, significant: 2, major: 2, result: 2,
    announce: 2.5, update: 1.5, change: 1.5, new: 1, launch: 2,
    approve: 2, reject: 2, problem: 2, issue: 1.5, risk: 2,
    budget: 2, revenue: 2, cost: 1.5, saving: 2, increase: 1.5,
    meeting: 1, schedule: 1, plan: 1, strategy: 2, goal: 2,
  };

  const scored = sentences.map(sentence => {
    let score = 0;
    const lower = sentence.toLowerCase();
    for (const [term, weight] of Object.entries(scoringTerms)) {
      if (lower.includes(term)) score += weight;
    }
    if (sentence.length > 40 && sentence.length < 200) score += 0.5;
    if (decisions.some(d => sentence.includes(d.slice(0, 30)))) score += 3;
    if (actionItems.some(a => sentence.includes(a.task.slice(0, 30)))) score += 2;
    if (questions.some(q => sentence.includes(q.slice(0, 20)))) score += 1;
    return { sentence, score };
  });

  scored.sort((a, b) => b.score - a.score);
  return scored
    .filter(s => s.score > 0)
    .slice(0, 5)
    .map(s => s.sentence.replace(/[.!?]+$/, "").trim());
}

function generateSummary(
  text: string,
  actionItems: ActionItem[],
  sentiment: string,
  keyPoints: string[],
  questions: string[],
  decisions: string[],
  followUps: FollowUp[]
): string {
  const parts: string[] = [];

  if (keyPoints.length > 0) {
    parts.push(`Key message: ${keyPoints[0].slice(0, 200)}`);
  }

  if (actionItems.length > 0) {
    const urgent = actionItems.filter(a => a.urgency === "urgent" || a.urgency === "high");
    if (urgent.length > 0) {
      parts.push(`${urgent.length} action item(s) require attention`);
    } else {
      parts.push(`${actionItems.length} action item(s) identified`);
    }
  }

  if (decisions.length > 0) {
    parts.push(`${decisions.length} decision(s) made`);
  }

  if (questions.length > 0) {
    parts.push(`${questions.length} question(s) need response`);
  }

  if (followUps.length > 0) {
    const highPriority = followUps.filter(f => f.urgency === "urgent" || f.urgency === "high");
    if (highPriority.length > 0) {
      parts.push(`${highPriority.length} high-priority follow-up(s) needed`);
    }
  }

  parts.push(`Tone: ${sentiment}`);

  return parts.join(". ") + ".";
}

function deterministicSummary(emails: string): EmailSummary {
  const text = emails.trim();
  const sender = extractSender(text);
  const subject = extractSubject(text);
  const datesMentioned = extractDates(text);
  const actionItems = extractActionItems(text);
  const questions = extractQuestions(text);
  const decisions = extractDecisions(text);
  const sentiment = analyzeSentiment(text);
  const priority = detectPriority(text, actionItems, sentiment);
  const keyPoints = generateKeyPoints(text, actionItems, questions, decisions);
  const followUps = extractFollowUps(text, questions, actionItems);
  const summary = generateSummary(text, actionItems, sentiment, keyPoints, questions, decisions, followUps);

  return {
    summary,
    action_items: actionItems,
    sentiment,
    priority,
    key_points: keyPoints,
    sender,
    subject,
    dates_mentioned: datesMentioned,
    questions,
    decisions,
    follow_ups_needed: followUps,
  };
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  validateInput(input);
  if (!isConfigured()) {
    const result = deterministicSummary(input);
    return { status: "completed", input, result, method: "deterministic", timestamp: new Date().toISOString() };
  }
  const system = `You are an expert email analyst. Analyze the email and extract structured information. Return JSON with: summary (string), action_items (array of {task, deadline, assignee, urgency, completed}), sentiment (positive/neutral/negative), priority (urgent/high/normal/low), key_points (array of strings), sender, subject, dates_mentioned (array), questions (array), decisions (array), follow_ups_needed (array of {email, reason, urgency}).`;
  const user = `Email:\n${input}\n\nAnalyze this email thoroughly. Extract all key information, action items with deadlines, assess sentiment and priority, identify questions, decisions made, and follow-ups needed.`;
  const result = await extractJSON<EmailSummary>(system, user);
  return { status: "completed", input, result, method: "llm", timestamp: new Date().toISOString() };
}
