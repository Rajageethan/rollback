"""Calls the LLM. Every call is counted and saved before it is sent."""

from datetime import UTC, datetime

import anthropic
from pydantic import BaseModel, ValidationError

from rollback import db
from rollback.config import settings

MAX_CALLS = 2  # per incident: one, and a spare for a badly formatted answer
MAX_OUTPUT_TOKENS = 8000  # includes the model's thinking
TIMEOUT_SECONDS = 120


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
    client = anthropic.Anthropic(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        timeout=TIMEOUT_SECONDS,
        max_retries=0,  # the package's own retries would not be counted
    )
    schema = anthropic.transform_schema(answer_type)
    try:
        reply = client.messages.create(
            model=settings.llm_model,
            max_tokens=MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": text}],
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": schema},
            },
        )
    except anthropic.AnthropicError as error:
        db.finish_step(step_id, error=repr(error))
        raise LLMError(f"The LLM call failed: {error!r}") from error

    output = "".join(block.text for block in reply.content if block.type == "text")
    answer = problem = None
    if reply.stop_reason == "refusal":
        problem = LLMError("The LLM refused to answer")
    else:
        try:
            answer = answer_type.model_validate_json(output)
        except ValidationError as error:
            problem = BadAnswer(f"Bad answer (it stopped because of {reply.stop_reason}): {error}")
    db.finish_step(
        step_id,
        output,
        reply.usage.input_tokens,
        reply.usage.output_tokens,
        error=str(problem) if problem else None,
    )
    if problem:
        raise problem
    return answer
