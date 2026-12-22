"""Tool use for models without native function calling: a JSON convention in plain text."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from typing import Any

from .types import Call, ChatRequest, Delta, Message, Stream, ToolCall, ToolSpec


def _prompt(tools: list[ToolSpec]) -> str:
    lines = []
    for t in tools:
        props = t.schema.get("properties", {})
        required = set(t.schema.get("required", []))
        args = ", ".join(f"{n}{'' if n in required else '?'}: {p.get('type', 'any') if 'enum' not in p else '|'.join(map(str, p['enum']))}" for n, p in props.items())
        lines.append(f"- {t.name}({args}): {t.description}")
    return (
        "You can use these tools:\n" + "\n".join(lines) + '\n\nTo use one, reply with only this JSON and nothing else:\n{"tool": "<name>", "args": {...}}\n'
        "You then receive the result. When you have the answer, reply in normal text."
    )


def wrap_request(req: ChatRequest) -> ChatRequest:
    messages: list[Message] = []
    for m in req.messages:
        if m.role == "assistant" and m.tool_calls:
            text = "\n".join(json.dumps({"tool": c.name, "args": c.args}, ensure_ascii=False) for c in m.tool_calls)
            messages.append(Message("assistant", text))
        elif m.role == "tool":
            messages.append(Message("user", f"Result of {m.tool_name}:\n{m.text}", private=m.private))
        else:
            messages.append(m)
    system = next((i for i, m in enumerate(messages) if m.role == "system"), None)
    prompt = _prompt(req.tools)
    if system is None:
        messages.insert(0, Message("system", prompt))
    else:
        messages[system] = replace(messages[system], text=f"{messages[system].text}\n\n{prompt}")
    return replace(req, messages=messages, tools=[])


def find_call(text: str, names: set[str]) -> ToolCall | None:
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _end = decoder.raw_decode(text[start:])
        except ValueError:
            start = text.find("{", start + 1)
            continue
        if isinstance(value, dict) and value.get("tool") in names:
            args: Any = value.get("args") or value.get("arguments") or {}
            return ToolCall(f"call_{time.time_ns()}", value["tool"], args if isinstance(args, dict) else {})
        start = text.find("{", start + 1)
    return None


async def unwrap(stream: Stream, tools: list[ToolSpec]) -> Stream:
    """Holds back text that may turn out to be a tool call, streams everything else."""
    names = {t.name for t in tools}
    held, decided = "", False
    async for event in stream:
        if not isinstance(event, Delta):
            if held and type(event).__name__ == "Done":
                call = find_call(held, names)
                yield Call(call) if call else Delta(held)
                held = ""
            yield event
            continue
        if decided:
            yield event
            continue
        held += event.text
        head = held.lstrip()
        if head and not head.startswith(("{", "`", "<")):
            decided = True
            yield Delta(held)
            held = ""
