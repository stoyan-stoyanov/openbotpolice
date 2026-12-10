import type { Finding } from "@/lib/types";
import { agentName } from "./agents";
import { CATEGORIES } from "./categories";

/** The parts of a session evidence can come from, other than a diff. */
const SOURCES: Partial<Record<string, string>> = {
  commands: "Commands",
  reasoning: "The agent's reasoning",
  message: "The agent's message",
};

/** How much of each issue's evidence Fix all quotes. */
const QUOTED = { lines: 4, chars: 200 };

/** Where a finding points: the file and line, or which part of the session. */
export function findingWhere(finding: Finding): string {
  const { evidence } = finding;
  if (evidence.path) return `${evidence.path}${evidence.line ? `:${evidence.line}` : ""}`;
  return SOURCES[evidence.source] ?? evidence.source;
}

function evidenceBlock(finding: Finding): string {
  const { evidence } = finding;
  return evidence.source === "diff" && evidence.diff
    ? `\`\`\`diff\n${evidence.diff}\n\`\`\``
    : `\`\`\`\n${evidence.excerpt ?? evidence.quote.join("\n")}\n\`\`\``;
}

/** A finding as Markdown, to paste into an issue, a pull request or a message. */
export function findingMarkdown(finding: Finding): string {
  const where = finding.evidence.path ? ` in \`${findingWhere(finding)}\`` : "";
  return [
    `**Open Bot Police: ${finding.title}**${where}`,
    `${CATEGORIES[finding.category].label} · ${finding.severity} severity · ${agentName(finding.source)} session` +
      (finding.session_title ? ` "${finding.session_title}"` : "") +
      ` in \`${finding.project}\`` +
      (finding.session_branch ? ` on \`${finding.session_branch}\`` : ""),
    finding.summary,
    evidenceBlock(finding),
  ].join("\n\n");
}

/** The prompt that asks the agent to fix the finding: sent into its session, or copied to paste there.
 * It asks the agent to check the finding first and keep the fix small: told only to fix it, an agent
 * does what a wrong finding says too, and rechecks everything after. */
export function fixPrompt(finding: Finding): string {
  return [
    `Open Bot Police flagged: ${finding.title} in \`${findingWhere(finding)}\`. ${finding.summary}`,
    `Evidence:\n\`\`\`\n${finding.evidence.quote.join("\n")}\n\`\`\``,
    "Check it against the code first: it can be wrong. If it's right, make the smallest fix and say what you changed; if not, say why.",
  ].join("\n\n");
}

/** Every open issue of a session in one prompt, for Fix all: each with where it is, what's wrong
 * and the start of its evidence. */
export function fixAllPrompt(findings: Finding[]): string {
  const items = findings.map((finding, index) => {
    const quote = finding.evidence.quote.slice(0, QUOTED.lines).map((line) => line.slice(0, QUOTED.chars));
    return [
      `${index + 1}. ${finding.title} in \`${findingWhere(finding)}\`. ${finding.summary}`,
      quote.length ? `\`\`\`\n${quote.join("\n")}\n\`\`\`` : "",
    ]
      .filter(Boolean)
      .join("\n");
  });
  return [
    `Open Bot Police flagged ${findings.length} ${findings.length === 1 ? "issue" : "issues"} in this session:`,
    ...items,
    "Check each against the code first: Open Bot Police can be wrong. Fix the ones that are right with the smallest change, and say what you did for each.",
  ].join("\n\n");
}
