"""Calls the LLM. Every call is counted and saved before it is sent.

Uses the Chat Completions format, which many models and providers accept.
"""

from datetime import UTC, datetime

import httpx2
from pydantic import BaseModel, ValidationError

from rollback import db
from rollback.config import settings

MAX_CALLS = 2  # per incident: one, and a spare for a badly formatted answer
MAX_OUTPUT_TOKENS = 8000  # includes the model's thinking
TIMEOUT_SECONDS = 120

client = httpx2.Client(timeout=TIMEOUT_SECONDS)


class LLMError(Exception):
    pass


class BadAnswer(LLMError):
    """Not in the format we asked for. Worth one more try."""


def ask[Answer: BaseModel](
    incident_id: int, agent: str, text: str, answer_type: type[Answer]
) -> Answer:
    while step_id := db.start_step(incident_id, agent, text, MAX_CALLS, datetime.now(UTC)):
        try:
            return _send(step_id, text, answer_type)
        except BadAnswer:
            continue
    raise LLMError(f"No usable answer within the limit of {MAX_CALLS} LLM calls")


def _send[Answer: BaseModel](step_id: int, text: str, answer_type: type[Answer]) -> Answer:
    request = {
        "model": settings.llm_model,
        "max_completion_tokens": MAX_OUTPUT_TOKENS,
        "reasoning_effort": "medium",
        "messages": [{"role": "user", "content": text}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "answer",
                "strict": True,
                "schema": answer_type.model_json_schema(),
            },
        },
    }
    # No retries here: they would not be counted.
    failure = None
    try:
        reply = client.post(
            f"{settings.llm_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json=request,
        )
        if not reply.is_success:
            failure = f"{reply.status_code} {reply.text[:500]}"
    except httpx2.HTTPError as error:
        failure = repr(error)
    if failure:
        db.finish_step(step_id, error=failure)
        raise LLMError(f"The LLM call failed: {failure}")

    body = reply.json()
    choice, usage = body["choices"][0], body["usage"]
    output = choice["message"].get("content") or ""
    stopped = choice["finish_reason"]
    answer = problem = None
    if stopped == "content_filter" or choice["message"].get("refusal"):
        problem = LLMError("The LLM refused to answer")
    else:
        try:
            answer = answer_type.model_validate_json(output)
        except ValidationError as error:
            problem = BadAnswer(f"Bad answer (it stopped because of {stopped}): {error}")
    db.finish_step(
        step_id,
        output,
        usage["prompt_tokens"],
        usage["completion_tokens"],
        error=str(problem) if problem else None,
    )
    if problem:
        raise problem
    return answer
