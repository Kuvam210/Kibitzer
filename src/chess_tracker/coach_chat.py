"""Shared OpenAI-compatible JSON transport for coach providers."""

import json
from dataclasses import asdict
from typing import Any

import httpx

from chess_tracker.coach import CoachPrompt

MAX_OUTPUT_TOKENS = 512
INSTRUCTIONS = (
    'Return JSON only: {"facts":["evidence ID"],"definitions":["note tag"]}. '
    "Include all fact IDs with choice_for_ply null. These supply the played move, evaluation, "
    "preferred moves in SAN, and reply moves in SAN for every position. "
    "For each other choice_for_ply value select exactly one fact ID, including the uncertainty "
    "fact when it is the only option. Prefer the consequence that best explains the evaluation "
    "drop. Include up to three supplied definition tags when a selected fact uses that motif. "
    "Use only supplied IDs and tags. Return no extra text or keys."
)


def serialize_prompt(prompt: CoachPrompt) -> str:
    return json.dumps(asdict(prompt), separators=(",", ":"))


def messages(data: str, *, retry: bool, example: str | None = None) -> list[dict[str, str]]:
    instructions = INSTRUCTIONS
    if retry:
        instructions += (
            " The previous answer was rejected. Check all required fact IDs and choices."
        )
        if example is not None:
            instructions += (
                f" Complete valid example for these positions: {example}. "
                "If you change it, keep every required fact ID and follow the choice rules."
            )
    return [{"role": "system", "content": instructions}, {"role": "user", "content": data}]


def post_chat(
    client: httpx.Client | None, endpoint: str, api_key: str, body: dict[str, Any]
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {api_key}"}
    if client is not None:
        return client.post(endpoint, headers=headers, json=body)
    with httpx.Client(timeout=20, trust_env=False) as transient:
        return transient.post(endpoint, headers=headers, json=body)
