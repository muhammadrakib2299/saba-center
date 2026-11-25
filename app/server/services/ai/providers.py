"""The two AI providers center talks to (**D221**): Claude, through Anthropic's own SDK, and Gemini,
through Google's.

Each does three things: **test** a key with one small call, **list** the models the key may use,
and **run** a question -- a loop of the model asking for read-only lookups (*tools*) and this
app answering them, until it writes its answer or runs out of lookups. The loop is written here,
not left to an SDK's runner, so that the limits are this app's: how many lookups a question may
make, how long a call may take, what an answer may cost.

**The SDKs are imported when a provider is used, not before.** They are the server's alone
(`requirements-server.txt`): the desktop app neither carries them nor reaches this code.

**What goes back to the model, goes back unchanged.** Within one question each turn of the
model's is appended as it came -- Claude's thinking blocks, Gemini's thought signatures -- which
both APIs require. Across questions only the text of earlier turns is sent, which both allow.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...domain.errors import AppError
from ...infra.logging import get_logger

log = get_logger("ai")

CLAUDE = "claude"
GEMINI = "gemini"
PROVIDERS: tuple[str, ...] = (CLAUDE, GEMINI)
LABELS: dict[str, str] = {CLAUDE: "Claude", GEMINI: "Gemini"}
#: The model each provider starts on. Claude's is Anthropic's current default; Gemini's is the
#: model Google's own SDK documentation uses. Either is changed from the provider's own list.
DEFAULT_MODELS: dict[str, str] = {CLAUDE: "claude-opus-5-5", GEMINI: "gemini-4-hydrogen"}
#: Where a key is made, said when one is refused.
KEY_PAGES: dict[str, str] = {CLAUDE: "console.anthropic.com", GEMINI: "aistudio.google.com"}

#: One answer's ceiling, thinking included. An assistant's answer is a few paragraphs.
MAX_OUTPUT_TOKENS = 8000
#: How long one call to a provider may take before it is given up (seconds).
TIMEOUT_SECONDS = 90.0
#: The loop's own bound, past the lookups allowed: a model that keeps asking after it was told
#: to stop is stopped here.
EXTRA_ROUNDS = 2
#: Anthropic's server-side refusal fallback (D221): a declined request is re-run on the model
#: the API chooses for that kind of refusal, inside the same call.
CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"
#: The words sent back for a lookup asked for after the question's lookups are spent.
NO_MORE_LOOKUPS = "No more lookups for this question. Answer now from what you have."


class AiProviderFailed(AppError):
    code = "ai.provider_failed"
    http_status = 502
    title = "The AI did not answer"


class AiKeyRefused(AppError):
    code = "ai.key_refused"
    http_status = 422
    title = "The key was refused"


class AiRateLimited(AppError):
    code = "ai.rate_limited"
    http_status = 429
    title = "The AI is busy"
    retryable = True


class AiProviderBusy(AppError):
    """The provider took the key and could not serve the model just now (its 503: *overloaded*,
    *high demand*). Nothing is wrong with the key or the request, and the same call a minute
    later works -- so it is said as that, and a key is not turned away for it (25 Nov 2026: a
    good Gemini key could not be saved while Google's newest model was overloaded)."""

    code = "ai.provider_busy"
    http_status = 503
    title = "The AI is overloaded"
    retryable = True


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A lookup the model may ask for: its name, what it is for, and its arguments (JSON Schema)."""

    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Turn:
    """An earlier turn of the conversation: who said it, and its text."""

    role: str  # "user" or "assistant"
    text: str


@dataclass(slots=True)
class ToolRun:
    name: str
    ok: bool
    ms: int


@dataclass(slots=True)
class Answer:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    tools: list[ToolRun] = field(default_factory=list)
    #: Why it stopped short, if it did: `refusal`, `max_tokens`, `rounds`.
    stopped: str | None = None


#: Runs one lookup: its name and arguments in; its answer as JSON text and whether it worked out.
CallTool = Callable[[str, dict[str, Any]], tuple[str, bool]]


class _Budget:
    """The lookups one question may make, counted as they are made."""

    def __init__(self, allowed: int) -> None:
        self.allowed = allowed
        self.used = 0

    def take(self) -> bool:
        if self.used >= self.allowed:
            return False
        self.used += 1
        return True


def _timed(
    call_tool: CallTool, name: str, args: dict[str, Any], answer: Answer
) -> tuple[str, bool]:
    started = time.monotonic()
    try:
        text, ok = call_tool(name, args)
    except Exception as error:  # a lookup that breaks is an answer the model can read
        log.warning("ai.tool_failed", tool=name, error=type(error).__name__)
        text, ok = json.dumps({"error": "That lookup failed here. Try another way."}), False
    answer.tools.append(ToolRun(name=name, ok=ok, ms=int((time.monotonic() - started) * 1000)))
    return text, ok


# ------------------------------------------------------------------ Claude


class Claude:
    """Claude, through `anthropic` (the official SDK): `client.beta.messages.create`, so that
    server-side refusal fallbacks are on."""

    name = CLAUDE

    def __init__(self, key: str, model: str, *, client: Any | None = None) -> None:
        self.model = model
        self._key = key
        self._client = client

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(
                api_key=self._key, timeout=TIMEOUT_SECONDS, max_retries=2
            )
        return self._client

    def _call(self, call: Callable[[], Any]) -> Any:
        import anthropic

        try:
            return call()
        except anthropic.AuthenticationError:
            raise AiKeyRefused(
                f"Claude refused this key. Make a new one at {KEY_PAGES[CLAUDE]}."
            ) from None
        except anthropic.PermissionDeniedError:
            raise AiKeyRefused("This Claude key may not use that model.") from None
        except anthropic.NotFoundError:
            raise AiKeyRefused(f"Claude has no model called {self.model}.") from None
        except anthropic.RateLimitError:
            raise AiRateLimited(
                "Claude is busy, or this key's limit is reached. Try again in a minute."
            ) from None
        except anthropic.BadRequestError as error:
            raise AiProviderFailed(
                f"Claude refused the request: {str(error.message)[:200]}"
            ) from None
        except anthropic.APIStatusError as error:
            raise AiProviderFailed(f"Claude answered {error.status_code}. Try again.") from None
        except anthropic.APIConnectionError:
            raise AiProviderFailed("Claude could not be reached from the server.") from None

    def test(self) -> None:
        """One small call: the key, and the model, work."""
        self._call(
            lambda: self._sdk().messages.create(
                model=self.model,
                max_tokens=64,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": "Reply with the word OK."}],
            )
        )

    def models(self) -> list[str]:
        listed = self._call(lambda: list(self._sdk().models.list()))
        return sorted({model.id for model in listed if str(model.id).startswith("claude-")})

    def run(
        self,
        *,
        system: str,
        history: list[Turn],
        question: str,
        tools: list[ToolSpec],
        call_tool: CallTool,
        max_lookups: int,
    ) -> Answer:
        answer = Answer(text="", provider=CLAUDE, model=self.model)
        budget = _Budget(max_lookups)
        definitions = [
            {"name": tool.name, "description": tool.description, "input_schema": tool.schema}
            for tool in tools
        ]
        # The system prompt and the tools do not change between questions: cached.
        system_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        messages: list[dict[str, Any]] = [
            {"role": turn.role, "content": turn.text} for turn in history
        ]
        messages.append({"role": "user", "content": question})
        for _ in range(max_lookups + EXTRA_ROUNDS + 1):
            response = self._call(
                lambda: self._sdk().beta.messages.create(
                    model=self.model,
                    max_tokens=MAX_OUTPUT_TOKENS,
                    system=system_blocks,
                    tools=definitions,
                    messages=messages,
                    output_config={"effort": "medium"},
                    betas=[CLAUDE_FALLBACK_BETA],
                    fallbacks="default",
                )
            )
            usage = response.usage
            answer.input_tokens += int(usage.input_tokens or 0)
            answer.input_tokens += int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
            answer.input_tokens += int(getattr(usage, "cache_read_input_tokens", 0) or 0)
            answer.output_tokens += int(usage.output_tokens or 0)
            # After a fallback, the model that served the answer.
            answer.model = str(getattr(response, "model", None) or self.model)
            if response.stop_reason == "refusal":
                answer.stopped = "refusal"
                answer.text = "Claude declined to answer this question."
                return answer
            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue
            uses = [block for block in response.content if block.type == "tool_use"]
            if response.stop_reason != "tool_use" or not uses:
                answer.text = "".join(
                    block.text for block in response.content if block.type == "text"
                ).strip()
                if response.stop_reason == "max_tokens":
                    answer.stopped = "max_tokens"
                return answer
            # The turn as it came -- thinking blocks too -- then every result in one message.
            messages.append({"role": "assistant", "content": response.content})
            results: list[dict[str, Any]] = []
            for use in uses:
                if not budget.take():
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": use.id,
                            "content": NO_MORE_LOOKUPS,
                            "is_error": True,
                        }
                    )
                    continue
                args = use.input if isinstance(use.input, dict) else {}
                text, ok = _timed(call_tool, use.name, args, answer)
                result: dict[str, Any] = {
                    "type": "tool_result",
                    "tool_use_id": use.id,
                    "content": text,
                }
                if not ok:
                    result["is_error"] = True
                results.append(result)
            messages.append({"role": "user", "content": results})
        answer.stopped = "rounds"
        answer.text = answer.text or "That question needed more lookups than one question may make."
        return answer


# ------------------------------------------------------------------ Gemini


#: Parts of a Gemini model's name that say it is not one to ask a question of.
_NOT_FOR_QUESTIONS = ("-tts", "-image", "robotics", "computer-use", "transcribe", "nano-banana")


class Gemini:
    """Gemini, through `google-genai` (the official SDK): `client.models.generate_content`, with
    function calling done here (automatic calling off)."""

    name = GEMINI

    def __init__(self, key: str, model: str, *, client: Any | None = None) -> None:
        self.model = model
        self._key = key
        self._client = client

    def _sdk(self) -> Any:
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=self._key,
                http_options=types.HttpOptions(
                    timeout=int(TIMEOUT_SECONDS * 1000),
                    retry_options=types.HttpRetryOptions(attempts=3),
                ),
            )
        return self._client

    def _call(self, call: Callable[[], Any]) -> Any:
        from google.genai import errors

        try:
            return call()
        except errors.ClientError as error:
            said = str(error.message or "")
            if error.code in (401, 403) or (error.code == 400 and "API key" in said):
                raise AiKeyRefused(
                    f"Gemini refused this key. Make a new one at {KEY_PAGES[GEMINI]}."
                ) from None
            if error.code == 404:
                raise AiKeyRefused(f"Gemini has no model called {self.model}.") from None
            if error.code == 429:
                # Two different things answer 429. A key whose plan has no allowance for this
                # model at all (Google's free tier, for its larger models) is told so, since
                # waiting a minute will not help; anything else is the per-minute limit.
                if "quota" in said.lower() and "billing" in said.lower():
                    raise AiRateLimited(
                        f"This key's plan has no allowance left for {self.model}. Pick another "
                        f"model, or check the plan and billing at {KEY_PAGES[GEMINI]}."
                    ) from None
                raise AiRateLimited(
                    "Gemini is busy, or this key's limit is reached. Try again in a minute."
                ) from None
            raise AiProviderFailed(f"Gemini refused the request: {said[:200]}") from None
        except errors.APIError as error:
            if error.code in (500, 503, 504, 529):
                raise AiProviderBusy(
                    f"Google's {self.model} is overloaded right now. Try again in a minute, "
                    "or pick another model."
                ) from None
            raise AiProviderFailed(f"Gemini answered {error.code}. Try again.") from None
        except AppError:
            raise
        except Exception as error:  # the transport's own errors: no connection, a timeout
            log.warning("ai.gemini_unreachable", error=type(error).__name__)
            raise AiProviderFailed("Gemini could not be reached from the server.") from None

    def test(self) -> None:
        from google.genai import types

        self._call(
            lambda: self._sdk().models.generate_content(
                model=self.model,
                contents="Reply with the word OK.",
                config=types.GenerateContentConfig(max_output_tokens=64),
            )
        )

    def models(self) -> list[str]:
        listed = self._call(lambda: list(self._sdk().models.list()))
        names: set[str] = set()
        for model in listed:
            name = str(model.name or "").removeprefix("models/")
            actions = model.supported_actions or []
            if not name.startswith("gemini") or (actions and "generateContent" not in actions):
                continue
            # The list holds models that draw, speak, transcribe or drive a screen. They answer
            # no question here, and picking one only gets a refusal.
            if any(word in name for word in _NOT_FOR_QUESTIONS):
                continue
            names.add(name)
        return sorted(names)

    def run(
        self,
        *,
        system: str,
        history: list[Turn],
        question: str,
        tools: list[ToolSpec],
        call_tool: CallTool,
        max_lookups: int,
    ) -> Answer:
        from google.genai import types

        answer = Answer(text="", provider=GEMINI, model=self.model)
        budget = _Budget(max_lookups)
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=tool.name,
                            description=tool.description,
                            parameters_json_schema=tool.schema,
                        )
                        for tool in tools
                    ]
                )
            ],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        contents: list[Any] = [
            types.Content(
                role="user" if turn.role == "user" else "model",
                parts=[types.Part.from_text(text=turn.text)],
            )
            for turn in history
        ]
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=question)]))
        for _ in range(max_lookups + EXTRA_ROUNDS + 1):
            response = self._call(
                lambda: self._sdk().models.generate_content(
                    model=self.model, contents=contents, config=config
                )
            )
            usage = response.usage_metadata
            if usage is not None:
                answer.input_tokens += int(usage.prompt_token_count or 0)
                answer.output_tokens += int(usage.candidates_token_count or 0)
                answer.output_tokens += int(usage.thoughts_token_count or 0)
            calls = response.function_calls or []
            if not calls:
                candidate = response.candidates[0] if response.candidates else None
                finish = getattr(candidate, "finish_reason", None)
                finish_name = getattr(finish, "name", str(finish or ""))
                answer.text = (response.text or "").strip()
                if not answer.text and finish_name in {
                    "SAFETY",
                    "PROHIBITED_CONTENT",
                    "BLOCKLIST",
                    "SPII",
                    "RECITATION",
                }:
                    answer.stopped = "refusal"
                    answer.text = "Gemini declined to answer this question."
                elif finish_name == "MAX_TOKENS":
                    answer.stopped = "max_tokens"
                return answer
            # The model's turn as it came: it carries the thought signatures the API wants back.
            contents.append(response.candidates[0].content)
            parts: list[Any] = []
            for call in calls:
                if not budget.take():
                    reply: dict[str, Any] = {"error": NO_MORE_LOOKUPS}
                else:
                    text, ok = _timed(call_tool, str(call.name), dict(call.args or {}), answer)
                    try:
                        loaded: Any = json.loads(text)
                    except ValueError:
                        loaded = text
                    reply = {"result": loaded} if ok else {"error": loaded}
                parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=call.id, name=call.name, response=reply
                        )
                    )
                )
            # As the SDK's own automatic calling sends them: the user's turn.
            contents.append(types.Content(role="user", parts=parts))
        answer.stopped = "rounds"
        answer.text = answer.text or "That question needed more lookups than one question may make."
        return answer


def provider(name: str, key: str, model: str) -> Claude | Gemini:
    if name == CLAUDE:
        return Claude(key, model)
    if name == GEMINI:
        return Gemini(key, model)
    raise ValueError(f"no AI provider called {name}")
