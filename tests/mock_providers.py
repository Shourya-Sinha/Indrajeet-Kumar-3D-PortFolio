"""A mock server that speaks the four provider protocols over real HTTP.

Each model has a script: a list of steps, one per request. The last step repeats.
    {"text": "..."}                       a normal answer
    {"tool": "name", "args": {...}}       a tool call (add "text" to say something first)
    {"daily": True} / {"minute": 2}       daily quota used up / rate limit with a wait in seconds
    {"status": 500, "message": "..."}     any HTTP error
    {"text": "...", "drop": True}         breaks the connection in the middle of the answer
    {"slow": 0.5, "text": "..."}          waits before each word
    {"empty": True}, {"credit": True}
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections import defaultdict
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route


class Drop(Exception):
    pass


class MockProviders:
    def __init__(self) -> None:
        self.scripts: dict[str, list[dict[str, Any]]] = {}
        self.brain = None  # optional callable(model, messages, tools) -> step, for end-to-end tests
        self.requests: list[dict[str, Any]] = []
        self.installed = ["qwen-test:4b"]
        self.loaded: list[str] = []
        self.calls: list[tuple[str, str]] = []  # Ollama management calls
        self.sizes: dict[str, int] = {}
        self.remote: dict[str, str] = {}  # Ollama models that run on another server
        self.capabilities: dict[str, list[str]] = defaultdict(lambda: ["completion", "tools", "thinking"])
        self.good_keys = {"good-key-123456"}
        app = Starlette(
            routes=[
                Route("/{who}/v1/chat/completions", self.openai, methods=["POST"]),
                Route("/{who}/v1/models", self.openai_models),
                Route("/{who}/v1/embeddings", self.openai_embed, methods=["POST"]),
                Route("/{who}/v1/key", self.openrouter_key),
                Route("/{who}/v1/audio/transcriptions", self.transcribe, methods=["POST"]),
                Route("/anthropic/v1/messages", self.anthropic, methods=["POST"]),
                Route("/gemini/v1beta/models/{call:path}", self.gemini, methods=["POST"]),
                Route("/gemini/v1beta/models", self.gemini_models),
                Route("/ollama/api/{call}", self.ollama, methods=["GET", "POST", "DELETE"]),
                Route("/osv/v1/querybatch", self.osv_query, methods=["POST"]),
                Route("/osv/v1/vulns/{id}", self.osv_vuln),
            ]
        )
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._server = uvicorn.Server(uvicorn.Config(app, "127.0.0.1", self.port, log_level="critical", lifespan="off"))
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def start(self) -> MockProviders:
        self._thread.start()
        while not self._server.started:
            time.sleep(0.01)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(5)

    def reset(self) -> None:
        self.scripts.clear()
        self.requests.clear()
        self.brain = None
        self.installed, self.loaded, self.remote, self.sizes = ["qwen-test:4b"], [], {}, {}
        self.calls.clear()

    def count(self, model: str) -> int:
        return sum(r["model"] == model for r in self.requests)

    def _step(self, model: str, body: dict[str, Any], headers: Any) -> dict[str, Any]:
        self.requests.append({"model": model, "body": body, "headers": dict(headers), "at": time.time()})
        if self.brain:
            return self.brain(model, body)
        script = self.scripts.get(model) or [{"text": f"hello from {model}"}]
        return script[min(self.count(model), len(script)) - 1]

    @staticmethod
    def _words(step: dict[str, Any]) -> list[str]:
        words = step.get("text", "").split(" ")
        return [w + (" " if i < len(words) - 1 else "") for i, w in enumerate(words)] if step.get("text") else []

    # -- OpenAI ---------------------------------------------------------------------------------
    def _key_ok(self, request: Request) -> bool:
        key = (request.headers.get("authorization") or "").removeprefix("Bearer ") or request.headers.get("x-api-key") or request.headers.get("x-goog-api-key")
        return key in self.good_keys

    async def openai(self, request: Request) -> Response:
        body = await request.json()
        if not self._key_ok(request):
            return JSONResponse({"error": {"message": "Incorrect API key", "code": "invalid_api_key"}}, 401)
        step = self._step(body["model"], body, request.headers)
        headers = {"x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": str(100 - self.count(body["model"])), "x-ratelimit-reset-requests": "2h30m"}
        if step.get("daily"):
            return JSONResponse({"error": {"message": f"Rate limit reached for model `{body['model']}` on requests per day (RPD): Limit 100, Used 100. Please try again in 14m24s.", "code": "rate_limit_exceeded"}}, 429)
        if "minute" in step:
            return JSONResponse({"error": {"message": "Rate limit reached on tokens per minute (TPM)", "code": "rate_limit_exceeded"}}, 429, {"retry-after": str(step["minute"])})
        if step.get("credit"):
            return JSONResponse({"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}}, 429)
        if "status" in step:
            return JSONResponse({"error": {"message": step.get("message", "error")}}, step["status"])
        if step.get("reject") and step["reject"] in body:
            return JSONResponse({"error": {"message": f"Unsupported parameter: '{step['reject']}'"}}, 400)

        async def events():
            def chunk(delta, finish=None, **extra):
                return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **extra}) + "\r\n\r\n"

            for word in self._words(step):
                await asyncio.sleep(step.get("slow", 0))
                yield chunk({"content": word})
            if step.get("drop"):
                raise Drop
            if step.get("tool"):
                args = json.dumps(step.get("args", {}))
                yield chunk({"tool_calls": [{"index": 0, "id": f"c{time.time_ns()}", "function": {"name": step["tool"], "arguments": args[:5]}}]})
                yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": args[5:]}}]})
            yield chunk({}, "tool_calls" if step.get("tool") else "stop")
            yield "data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}) + "\n\ndata: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream", headers=headers)

    async def openai_models(self, request: Request) -> Response:
        if not self._key_ok(request):
            return JSONResponse({"error": {"message": "Incorrect API key"}}, 401)
        return JSONResponse({"data": [{"id": "alpha", "context_length": 9000, "pricing": {"prompt": "0", "completion": "0"}}, {"id": "beta"}]})

    async def openrouter_key(self, request: Request) -> Response:
        return JSONResponse({"data": {"is_free_tier": True, "free_model_daily_requests": {"used": 12, "limit": 50, "remaining": 38}, "limit_remaining": None}})

    async def openai_embed(self, request: Request) -> Response:
        body = await request.json()
        return JSONResponse({"data": [{"index": i, "embedding": self._vector(t)} for i, t in enumerate(body["input"])]})

    async def transcribe(self, request: Request) -> Response:
        form = await request.form()
        self.requests.append({"model": form["model"], "body": {"bytes": len(await form["file"].read())}, "headers": dict(request.headers), "at": time.time()})
        return JSONResponse({"text": "open vs code", "language": "english", "duration": 1.0})

    @staticmethod
    def _vector(text: str) -> list[float]:
        """A tiny bag-of-topics embedding, so similar meaning gives similar vectors."""
        topics = (("editor", "vscode", "vs code", "ide"), ("tea", "chai", "coffee", "drink"), ("java", "spring"), ("city", "patna", "live"))
        low = text.lower()
        return [1.0 if any(w in low for w in words) else 0.05 for words in topics]

    # -- Anthropic ------------------------------------------------------------------------------
    async def anthropic(self, request: Request) -> Response:
        body = await request.json()
        if not self._key_ok(request):
            return JSONResponse({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}, 401)
        step = self._step(body["model"], body, request.headers)
        if "minute" in step:
            return JSONResponse({"type": "error", "error": {"type": "rate_limit_error", "message": "rate limited"}}, 429, {"retry-after": str(step["minute"])})
        if "status" in step:
            return JSONResponse({"type": "error", "error": {"type": "api_error", "message": step.get("message", "error")}}, step["status"])

        async def events():
            def event(kind, **data):
                return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n"

            yield event("message_start", message={"usage": {"input_tokens": 13}})
            index = 0
            if words := self._words(step):
                yield event("content_block_start", index=0, content_block={"type": "text", "text": ""})
                for word in words:
                    await asyncio.sleep(step.get("slow", 0))
                    yield event("content_block_delta", index=0, delta={"type": "text_delta", "text": word})
                yield event("content_block_stop", index=0)
                index = 1
            if step.get("tool"):
                yield event("content_block_start", index=index, content_block={"type": "tool_use", "id": "toolu_1", "name": step["tool"], "input": {}})
                for part in (json.dumps(step.get("args", {}))[:4], json.dumps(step.get("args", {}))[4:]):
                    yield event("content_block_delta", index=index, delta={"type": "input_json_delta", "partial_json": part})
                yield event("content_block_stop", index=index)
            yield event("message_delta", delta={"stop_reason": "tool_use" if step.get("tool") else "end_turn"}, usage={"output_tokens": 5})
            yield event("message_stop")

        return StreamingResponse(events(), media_type="text/event-stream")

    # -- Gemini ---------------------------------------------------------------------------------
    async def gemini(self, request: Request) -> Response:
        model, _, action = request.path_params["call"].partition(":")
        body = await request.json()
        if not self._key_ok(request):
            return JSONResponse({"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}, 400)
        if action == "batchEmbedContents":
            return JSONResponse({"embeddings": [{"values": self._vector(r["content"]["parts"][0]["text"])} for r in body["requests"]]})
        # The real API rejects tool calls that come back without their signature.
        for content in body["contents"]:
            first = next((p for p in content["parts"] if "functionCall" in p), None)
            if content["role"] == "model" and first and not first.get("thoughtSignature"):
                return JSONResponse({"error": {"code": 400, "message": "Function call is missing a thought_signature in functionCall parts."}}, 400)
        step = self._step(model, body, request.headers)
        if step.get("daily") or "minute" in step:
            quota = "GenerateRequestsPerDayPerProjectPerModel-FreeTier" if step.get("daily") else "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
            details = [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota}]}, {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{step.get('minute', 27)}s"}]
            return JSONResponse({"error": {"code": 429, "message": "You exceeded your current quota", "status": "RESOURCE_EXHAUSTED", "details": details}}, 429)
        if "status" in step:
            return JSONResponse({"error": {"code": step["status"], "message": step.get("message", "error")}}, step["status"])

        async def events():
            def chunk(parts, **extra):
                return "data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": parts}, **extra}], "usageMetadata": {"promptTokenCount": 17, "candidatesTokenCount": 3}}) + "\r\n\r\n"

            for word in self._words(step):
                await asyncio.sleep(step.get("slow", 0))
                yield chunk([{"text": word}])
            if step.get("drop"):
                raise Drop
            if step.get("tool"):
                yield chunk([{"functionCall": {"name": step["tool"], "args": step.get("args", {})}, "thoughtSignature": f"sig-{model}"}])
            yield chunk([{"text": "", "thoughtSignature": "sig-text"}], finishReason="STOP")

        return StreamingResponse(events(), media_type="text/event-stream")

    async def gemini_models(self, request: Request) -> Response:
        if not self._key_ok(request):
            return JSONResponse({"error": {"code": 400, "message": "API key not valid."}}, 400)
        return JSONResponse({"models": [{"name": "models/gem-a", "displayName": "Gem A", "inputTokenLimit": 1000, "supportedGenerationMethods": ["generateContent"]}]})

    # -- osv.dev --------------------------------------------------------------------------------
    async def osv_query(self, request: Request) -> Response:
        queries = (await request.json())["queries"]
        self.requests.append({"model": "osv", "body": queries, "headers": dict(request.headers), "at": time.time()})
        flask = {"vulns": [{"id": "GHSA-m2qf-hxjv-5gpq"}, {"id": "PYSEC-2023-62"}]}
        return JSONResponse({"results": [flask if q["package"]["name"] == "flask" and q["version"] < "2.2.5" else {} for q in queries]})

    async def osv_vuln(self, request: Request) -> Response:
        affected = [{"package": {"name": "flask", "ecosystem": "PyPI"}, "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.2.5"}]}]}]
        records = {
            "GHSA-m2qf-hxjv-5gpq": {"summary": "Flask may send the session cookie to other clients", "aliases": ["CVE-2023-30861"], "database_specific": {"severity": "HIGH"}},
            "PYSEC-2023-62": {"details": "Flask is a web framework.", "aliases": ["CVE-2023-30861", "GHSA-m2qf-hxjv-5gpq"]},
        }
        name = request.path_params["id"]
        return JSONResponse({"id": name, "affected": affected, **records[name]})

    # -- Ollama ---------------------------------------------------------------------------------
    async def ollama(self, request: Request) -> Response:
        call = request.path_params["call"]
        body = await request.json() if request.method != "GET" else {}
        name = body.get("model", "")
        if call == "version":
            return JSONResponse({"version": "0.99.0"})
        if call == "tags":
            return JSONResponse({"models": [{"name": n, "size": self.sizes.get(n, 1_000_000), "digest": "abc", "details": {"family": "test", "parameter_size": "4B"}, **({"remote_host": self.remote[n]} if n in self.remote else {})} for n in self.installed]})
        if call == "ps":
            return JSONResponse({"models": [{"name": n, "size": 1, "size_vram": 0} for n in self.loaded]})
        self.calls.append((call, name))
        if call == "pull":
            async def progress():
                if name == "missing":
                    yield json.dumps({"error": "pull model manifest: file does not exist"}) + "\n"
                    return
                yield json.dumps({"status": "pulling manifest"}) + "\n"
                for done in (10, 50, 100):
                    await asyncio.sleep(0.5 if name.startswith("huge") else 0.02)
                    yield json.dumps({"status": "pulling abc", "digest": "abc", "total": 100, "completed": done}) + "\n"
                self.installed.append(name)
                yield json.dumps({"status": "success"}) + "\n"

            return StreamingResponse(progress(), media_type="application/x-ndjson")
        if name not in self.installed:
            return JSONResponse({"error": f"model '{name}' not found"}, 404)
        if call == "delete":
            self.installed.remove(name)
            return Response(status_code=200)
        if call == "show":
            return JSONResponse({"capabilities": self.capabilities[name], "details": {}, "model_info": {"test.context_length": 32768}})
        if call == "generate":
            self.loaded = [n for n in self.loaded if n != name]
            return JSONResponse({"done": True})
        if call == "embed":
            return JSONResponse({"embeddings": [self._vector(t) for t in body["input"]]})
        if name not in self.loaded:
            self.loaded.append(name)
        if body.get("keep_alive") == 0:  # the documented way to unload
            self.loaded = [n for n in self.loaded if n != name]
            return JSONResponse({"done": True})
        if not body.get("messages"):
            return JSONResponse({"done": True})
        step = self._step(name, body, request.headers)
        if "status" in step:
            return JSONResponse({"error": step.get("message", "error")}, step["status"])

        async def lines():
            if step.get("empty"):
                yield json.dumps({"message": {"role": "assistant", "content": "", "thinking": "hmm"}}) + "\n"
            for word in self._words(step):
                await asyncio.sleep(step.get("slow", 0))
                yield json.dumps({"message": {"role": "assistant", "content": word}}) + "\n"
            if step.get("drop"):
                raise Drop
            if step.get("tool"):
                yield json.dumps({"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": step["tool"], "arguments": step.get("args", {})}}]}}) + "\n"
            yield json.dumps({"done": True, "done_reason": "stop", "message": {"content": ""}, "load_duration": 120_000_000, "prompt_eval_count": 9, "eval_count": 6, "eval_duration": 300_000_000}) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")
