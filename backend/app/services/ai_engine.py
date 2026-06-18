import asyncio
from dataclasses import dataclass, field

from app.services.executors import ActionExecutor, generate_ai_answer
from app.services.knowledge_base import KnowledgeBase


@dataclass
class AgentContext:
    tenant_id: int
    scenario_name: str
    mode: str
    system_prompt: str
    knowledge_base: str          # inline KB text from the scenario (legacy field)
    script_json: dict
    executor: ActionExecutor | None = None   # real integration runner
    kb: KnowledgeBase | None = None          # uploaded-document KB index
    runtime_context: dict = field(default_factory=dict)


class VoiceAgentEngine:
    """Streaming cascade: STT -> LLM/script -> TTS.

    Script/hybrid modes walk the scenario flow and run real action executors
    (CRM, HTTP, Google Docs, knowledge base). AI mode answers free-form grounded
    in the uploaded knowledge base. Tokens are streamed for barge-in-friendly TTS.
    """

    def __init__(self, ctx: AgentContext):
        self.ctx = ctx

    async def respond_text_stream(self, user_text: str):
        turn = await self.process_turn(user_text)
        for token in turn["assistant_text"].split(" "):
            await asyncio.sleep(0.03)
            yield token + " "

    async def process_turn(self, user_text: str) -> dict:
        self.ctx.runtime_context["turn_tool_calls"] = []
        answer = await self._resolve_answer(user_text)
        return {
            "user_text": user_text,
            "assistant_text": answer,
            "tool_calls": list(self.ctx.runtime_context.get("turn_tool_calls", [])),
            "runtime_context": dict(self.ctx.runtime_context),
            "barge_in": True,
        }

    async def _resolve_answer(self, user_text: str) -> str:
        mode = (self.ctx.mode or "hybrid").lower()
        if mode == "ai":
            return await self._ai_answer(user_text)

        matched = self._match_script(user_text)
        if matched is not None:
            return await self._build_answer_from_flow(matched, user_text)

        if mode == "script":
            start = self._start_node()
            if start is not None:
                return await self._build_answer_from_flow(start, user_text)
            return self._static_fallback()

        # hybrid: no script match -> AI grounded in KB
        return await self._ai_answer(user_text)

    # --- script matching ------------------------------------------------
    def _nodes(self) -> list[dict]:
        return self.ctx.script_json.get("nodes", []) if self.ctx.script_json else []

    def _edges(self) -> list[dict]:
        return self.ctx.script_json.get("edges", []) if self.ctx.script_json else []

    def _node_index(self) -> dict[str, dict]:
        return {str(n.get("id")): n for n in self._nodes() if n.get("id")}

    def _start_node(self) -> dict | None:
        return next((n for n in self._nodes() if n.get("type") == "start"), None)

    def _match_script(self, user_text: str) -> dict | None:
        lowered = user_text.lower()
        for node in self._nodes():
            triggers = [t.lower() for t in node.get("triggers", []) if t]
            if triggers and any(t in lowered for t in triggers):
                return node
        return None

    async def _build_answer_from_flow(self, start_node: dict, user_text: str) -> str:
        lowered = user_text.lower()
        node_by_id = self._node_index()
        edges = self._edges()
        current = start_node
        visited: set[str] = set()
        parts: list[str] = []

        while current:
            node_id = str(current.get("id") or "")
            if node_id and node_id in visited:
                break
            if node_id:
                visited.add(node_id)

            if current.get("listen_mode") == "before":
                parts.append("[STT] Слушаю клиента перед ответом.")

            message = current.get("answer") or current.get("message") or current.get("label") or ""
            if message:
                parts.append(message.strip())

            action_text = await self._execute_actions(current, user_text)
            if action_text:
                parts.append(action_text)

            if current.get("listen_mode") == "after":
                parts.append("[STT] Слушаю клиента после ответа и действий.")

            next_id = self._resolve_next_id(current, node_id, edges, lowered)
            if not next_id:
                break
            current = node_by_id.get(str(next_id))

        if parts:
            return " ".join(parts)
        return self._static_fallback()

    def _resolve_next_id(self, current: dict, node_id: str, edges: list[dict], lowered_user_text: str) -> str | None:
        direct_next = current.get("next_id")
        if direct_next:
            return str(direct_next)

        candidates = [e for e in edges if str(e.get("from")) == node_id]
        if not candidates:
            return None

        for edge in candidates:
            condition = (edge.get("condition") or edge.get("label") or "").lower().strip()
            if not condition or condition in {"always", "default", "*"}:
                return str(edge.get("to"))
            if condition.startswith("contains:"):
                needle = condition.split(":", 1)[1].strip()
                if needle and needle in lowered_user_text:
                    return str(edge.get("to"))
            elif condition.startswith("context:"):
                if self._matches_context_condition(condition.split(":", 1)[1].strip()):
                    return str(edge.get("to"))
            elif condition in lowered_user_text:
                return str(edge.get("to"))

        fallback = next((e for e in candidates if not (e.get("condition") or e.get("label"))), None)
        return str(fallback.get("to")) if fallback else None

    def _matches_context_condition(self, expression: str) -> bool:
        if not expression:
            return False
        expr = expression.strip().lower()
        if "==" in expr:
            key, raw_value = [part.strip() for part in expr.split("==", 1)]
            expected = self._coerce_context_value(raw_value)
            actual = self.ctx.runtime_context.get(key)
            return actual == expected
        if "!=" in expr:
            key, raw_value = [part.strip() for part in expr.split("!=", 1)]
            expected = self._coerce_context_value(raw_value)
            actual = self.ctx.runtime_context.get(key)
            return actual != expected
        return bool(self.ctx.runtime_context.get(expr))

    def _coerce_context_value(self, value: str):
        if value in {"true", "yes"}:
            return True
        if value in {"false", "no"}:
            return False
        return value

    async def _execute_actions(self, node: dict, user_text: str) -> str:
        actions = node.get("actions", []) or []
        if not actions:
            return ""
        if self.ctx.executor is None:
            return ""  # no integration context (e.g. unit test): skip silently
        outputs: list[str] = []
        for action in actions:
            result = await self.ctx.executor.execute(action, user_text)
            self._merge_runtime_context(result.data, user_text)
            self.ctx.runtime_context.setdefault("turn_tool_calls", []).append({
                "type": action.get("type", "unknown"),
                "ok": result.ok,
                "data": result.data,
            })
            if result.speech:
                outputs.append(result.speech)
        return " ".join(outputs)

    def _merge_runtime_context(self, data: dict, user_text: str) -> None:
        if not isinstance(data, dict):
            return
        runtime = self.ctx.runtime_context
        runtime.setdefault("last_user_text", user_text)
        runtime.setdefault("questions_present", "?" in user_text or "вопрос" in user_text.lower())

        flat = data.copy()
        inner = flat.get("data")
        if isinstance(inner, dict):
            flat.update(inner)

        if "phone" in flat:
            runtime["phone"] = flat["phone"]
        if "service" in flat:
            runtime["service"] = flat["service"]
        if "slot" in flat:
            runtime["selected_slot"] = flat["slot"]
        if "slot_confirmed" in flat:
            runtime["slot_confirmed"] = bool(flat["slot_confirmed"])
        if "appointment_found" in flat:
            runtime["appointment_found"] = bool(flat["appointment_found"])
        if "lead_created" in flat:
            runtime["lead_created"] = bool(flat["lead_created"])
        if "kb_answer_found" in flat:
            runtime["kb_answer_found"] = bool(flat["kb_answer_found"])
        if "client_found" in flat:
            runtime["client_found"] = bool(flat["client_found"])
        if "lead_status" in flat:
            runtime["lead_status"] = flat["lead_status"]
        if "appointment_status" in flat:
            runtime["appointment_status"] = flat["appointment_status"]

    # --- AI / fallback --------------------------------------------------
    async def _ai_answer(self, user_text: str) -> str:
        return await generate_ai_answer(
            user_text,
            system_prompt=self.ctx.system_prompt,
            knowledge_base=self.ctx.kb,
        )

    def _static_fallback(self) -> str:
        kb_hint = (self.ctx.knowledge_base or "")[:240].replace("\n", " ")
        return (
            "Я вас понял. Сейчас уточню по базе и помогу. "
            f"Контекст: {kb_hint}. "
            "Могу записать, перенести, ответить на вопрос или передать оператору."
        )
