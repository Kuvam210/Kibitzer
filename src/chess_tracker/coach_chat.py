"""Shared OpenAI-compatible JSON transport for coach providers."""

import json
from dataclasses import asdict
from typing import Any

import httpx

from chess_tracker.coach import CoachPrompt

MAX_OUTPUT_TOKENS = 512
INSTRUCTIONS = (
    'Return JSON only: {"facts":["evidence ID"],"definitions":["note tag"]}. '
    "Select up to eight supplied facts and order them as a helpful chess explanation. "
    "Always include the first fact. Choose the scores and lines relevant to the move or "
    "turning points in a summary. Include up to three supplied definitions only when a "
    "selected fact has that motif. Use only the supplied IDs and no extra text or keys."
)


def serialize_prompt(prompt: CoachPrompt) -> str:
    return json.dumps(asdict(prompt), separators=(",", ":"))


def messages(data: str, *, retry: bool) -> list[dict[str, str]]:
    instructions = INSTRUCTIONS
    if retry:
        instructions += " The previous answer was rejected. Check every ID against this request."
    return [{"role": "system", "content": instructions}, {"role": "user", "content": data}]


def post_chat(
    client: httpx.Client | None, endpoint: str, api_key: str, body: dict[str, Any]
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {api_key}"}
    if client is not None:
        return client.post(endpoint, headers=headers, json=body)
    with httpx.Client(timeout=20, trust_env=False) as transient:
        return transient.post(endpoint, headers=headers, json=body)
