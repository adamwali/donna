"""
The agent loop. The single most important file in the project.

Every entry point (Telegram message, scheduled capability, heartbeat) ends
up calling run_agent() with:
  - a system prompt (from prompts.py)
  - a user message (the chat text, or a synthetic prompt for a scheduled job)
  - a model (Haiku / Sonnet / Opus, hard-coded by the caller)
  - a tools list (full, restricted to read-only, or heartbeat subset)

The loop:
  1. Send to Claude
  2. If end_turn: return the response
  3. If tool_use: dispatch each tool call, append results, send again
  4. Repeat up to max_iterations (default 10) to prevent runaway loops
"""

from __future__ import annotations
import json
import logging
from dataclasses import dataclass
from typing import Optional

from anthropic import Anthropic

from .config import settings
from .tool_dispatch import dispatch_tool
from .db import log_api_usage

logger = logging.getLogger(__name__)

# Singleton client — reads ANTHROPIC_API_KEY from env
_client: Optional[Anthropic] = None


def _get_client() -> Anthropic:
    global _client
    if _client is None:
        _client = Anthropic()
    return _client


@dataclass
class AgentResult:
    """What run_agent returns."""
    final_text: str                  # The last assistant text block, concatenated
    stop_reason: str
    iterations: int
    tool_calls_made: list[dict]      # [{"name": ..., "input": ..., "result_summary": ...}]
    tokens_input_total: int
    tokens_output_total: int
    raw_messages: list               # Full message history for debugging
    cost_usd: float


# Pricing as of May 2026 — update when models change
# Source: https://docs.claude.com/en/docs/about-claude/models
PRICING = {
    "claude-haiku-4-5":     {"input": 1.00 / 1_000_000, "output": 5.00 / 1_000_000},
    "claude-sonnet-4-6":    {"input": 3.00 / 1_000_000, "output": 15.00 / 1_000_000},
    "claude-opus-4-7":      {"input": 15.00 / 1_000_000, "output": 75.00 / 1_000_000},
}


def run_agent(
    user_message: str,
    system_prompt: str,
    tools: list[dict],
    model: str = "claude-sonnet-4-6",
    max_iterations: int = 10,
    max_tokens: int = 2048,
    capability: str = "chat",         # For api_usage logging
    enable_web_search: bool = False,
) -> AgentResult:
    """Run the Claude tool-use loop until end_turn or max_iterations.

    The standard pattern from the Anthropic docs. Do not modify the loop
    structure without reading the docs first.
    """
    client = _get_client()

    # Optionally add Anthropic's built-in web_search tool
    effective_tools = list(tools)
    if enable_web_search:
        effective_tools.append({
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": 5,
        })

    messages: list = [{"role": "user", "content": user_message}]
    tool_calls_made: list[dict] = []
    tokens_in_total = 0
    tokens_out_total = 0

    for iteration in range(max_iterations):
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system_prompt,
            tools=effective_tools,
            messages=messages,
        )

        # Token accounting
        tokens_in_total += response.usage.input_tokens
        tokens_out_total += response.usage.output_tokens

        # Terminal: agent has finished talking
        if response.stop_reason == "end_turn":
            final_text = _extract_text(response)
            cost = _compute_cost(model, tokens_in_total, tokens_out_total)
            log_api_usage(capability=capability, model=model,
                          tokens_input=tokens_in_total,
                          tokens_output=tokens_out_total, cost_usd=cost)
            return AgentResult(
                final_text=final_text,
                stop_reason="end_turn",
                iterations=iteration + 1,
                tool_calls_made=tool_calls_made,
                tokens_input_total=tokens_in_total,
                tokens_output_total=tokens_out_total,
                raw_messages=messages,
                cost_usd=cost,
            )

        # Tool use: dispatch each tool, append results, continue
        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                logger.info(f"tool_use: {block.name} input={block.input}")
                try:
                    result = dispatch_tool(block.name, block.input)
                    result_str = json.dumps(result, default=str) if not isinstance(result, str) else result
                    is_error = False
                except Exception as e:
                    logger.exception(f"tool {block.name} failed")
                    result_str = f"Error: {type(e).__name__}: {e}"
                    is_error = True
                tool_calls_made.append({
                    "name": block.name,
                    "input": block.input,
                    "result_preview": result_str[:200],
                })
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_str,
                    "is_error": is_error,
                })
            messages.append({"role": "user", "content": tool_results})
            continue

        # Other stop reasons: max_tokens, stop_sequence, etc. Just exit.
        logger.warning(f"unexpected stop_reason: {response.stop_reason}")
        break

    # Loop exhausted without end_turn — return whatever we have
    final_text = _extract_text(response)
    cost = _compute_cost(model, tokens_in_total, tokens_out_total)
    log_api_usage(capability=capability, model=model,
                  tokens_input=tokens_in_total, tokens_output=tokens_out_total,
                  cost_usd=cost)
    return AgentResult(
        final_text=final_text,
        stop_reason=response.stop_reason or "max_iterations",
        iterations=max_iterations,
        tool_calls_made=tool_calls_made,
        tokens_input_total=tokens_in_total,
        tokens_output_total=tokens_out_total,
        raw_messages=messages,
        cost_usd=cost,
    )


def _extract_text(response) -> str:
    """Concatenate all text blocks from a response."""
    return "".join(
        block.text for block in response.content if block.type == "text"
    )


def _compute_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    pricing = PRICING.get(model)
    if not pricing:
        return 0.0
    return tokens_in * pricing["input"] + tokens_out * pricing["output"]
