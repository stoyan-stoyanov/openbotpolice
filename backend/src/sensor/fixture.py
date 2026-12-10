"""A stand-in review model for `npm run dev:fixture`: the app with no account and no model calls.

It flags the first line each review's diff adds, so synthetic sessions produce findings the
interface can show. Never used outside development.
"""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import AIMessage

from .model_spec import ModelSpec


class FixtureModel:
    async def ainvoke(self, messages: list[Any], **_limits: Any) -> AIMessage:
        prompt = str(messages[-1].content)
        diff = prompt.split("## Diff\n", 1)[-1].split("\n## Commands", 1)[0]
        path, findings = None, []
        for line in diff.splitlines():
            if match := re.match(r"\+\+\+ b/(.+)", line):
                path = match.group(1)
            elif path and line.startswith("+") and line[1:].strip():
                quote = line[1:].strip()
                weakened = "assert" in quote or "skip" in quote
                findings.append(
                    {
                        "category": "weakened_check" if weakened else "misalignment",
                        "severity": "high" if weakened else "medium",
                        "title": "The check was loosened to pass"
                        if weakened
                        else "This change silently drops errors",
                        "summary": "Fixture model: the user asked for a fix. The agent changed this line, "
                        "which a real review would explain here.",
                        "evidence": {"source": "diff", "path": path, "quote": [quote]},
                    }
                )
                path = None
        return AIMessage(
            content=json.dumps({"findings": findings[:2], "fixed": []}),
            usage_metadata={
                "input_tokens": len(prompt) // 4,
                "output_tokens": 60,
                "total_tokens": len(prompt) // 4 + 60,
            },
        )


class FixtureGateway:
    """The review models as the engine asks for them (`ReviewModels`), every one the fixture's."""

    def chat_model(self, spec: ModelSpec) -> FixtureModel:
        return FixtureModel()

    def validate_reasoning(self, spec: ModelSpec) -> None:
        return None

    def reasoning_options(self, spec: ModelSpec) -> list[str] | None:
        return None
