"""Developer-friendly scenario authoring.

Writing raw `script_json` by hand is painful. This module lets developers author
scenarios in a tiny line-based DSL, compile it to the engine's script_json, and
round-trip back. It also validates a script and exposes the action catalog so you
never have to guess which action types / params exist.

DSL example (one node per block, blank line between blocks):

    :: * greet                 # '*' marks the start node
    say Здравствуйте! Чем помогу?
    goto price
    goto book

    :: price
    when цена, стоимость, сколько
    say Стоимость зависит от услуги.
    do kb_lookup
    listen after

    :: book
    when записаться, запись
    say Запишу вас. Назовите услугу и время.
    do crm_lookup
    do crm_offer_slots
    do crm_create_booking
    goto done if записаться

Keywords (one per line, inside a `::` block):
    :: [*] <id>     declare node; leading '*' = start node
    when a, b, c    trigger words (comma separated)
    say <text>      what the bot says (repeatable, joined by space)
    do <type> k=v   run an action; optional key=value params
    listen before|after   listen to caller before/after the node
    goto <id>             unconditional next node
    goto <id> if <word>   next node only if caller text contains <word>
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---- Action catalog: the single source of truth for authors ----
ACTION_CATALOG: list[dict] = [
    {"type": "kb_lookup", "summary": "Найти ответ в базе знаний клиента",
     "params": {"query": "(опц.) текст запроса, иначе реплика клиента", "top_k": "(опц.) число фрагментов"}},
    {"type": "ai_fallback", "summary": "Свободный AI-ответ по базе знаний", "params": {}},
    {"type": "crm_lookup", "summary": "Найти клиента/визит в CRM", "params": {}},
    {"type": "crm_create_lead", "summary": "Создать лид/карточку в CRM", "params": {"fields": "(опц.) доп. поля"}},
    {"type": "crm_offer_slots", "summary": "Запросить и предложить свободные окна", "params": {"fields": "(опц.)"}},
    {"type": "crm_create_booking", "summary": "Создать запись в CRM", "params": {"fields": "(опц.)"}},
    {"type": "http_request", "summary": "Внешний HTTP-запрос", "params": {"url": "обязательно", "method": "GET/POST/...", "speech": "(опц.) что сказать"}},
    {"type": "webhook", "summary": "Отправить данные на webhook", "params": {"url": "обязательно"}},
    {"type": "google_doc_append", "summary": "Дописать строку в Google Doc", "params": {"document_id": "обязательно", "text": "(опц.)"}},
    {"type": "handoff", "summary": "Перевести на живого оператора", "params": {}},
    {"type": "listen_human", "summary": "Слушать следующую реплику клиента", "params": {}},
]
KNOWN_ACTIONS = {a["type"] for a in ACTION_CATALOG}
ACTIONS_NEEDING = {"http_request": ["url"], "webhook": ["url"], "google_doc_append": ["document_id"]}


@dataclass
class CompileResult:
    script_json: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _coerce(value: str):
    if value.isdigit():
        return int(value)
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    return value


def _parse_params(rest: str) -> tuple[str, dict]:
    """`http_request url=https://x method=POST` -> ('http_request', {url:..,method:..})."""
    parts = rest.split()
    if not parts:
        return "", {}
    action_type = parts[0]
    params: dict = {}
    for token in parts[1:]:
        if "=" in token:
            k, v = token.split("=", 1)
            params[k] = _coerce(v)
    return action_type, params


def compile_dsl(text: str) -> CompileResult:
    res = CompileResult()
    blocks = re.split(r"\n\s*\n", text.strip())
    nodes: list[dict] = []
    edges: list[dict] = []
    seen_ids: set[str] = set()
    start_count = 0

    for bi, block in enumerate(blocks, 1):
        lines = [ln.rstrip() for ln in block.splitlines()]
        # strip comments and blanks
        lines = [re.sub(r"\s+#.*$", "", ln) for ln in lines]
        lines = [ln for ln in lines if ln.strip() and not ln.strip().startswith("#")]
        if not lines:
            continue
        header = lines[0].strip()
        if not header.startswith("::"):
            res.errors.append(f"Блок {bi}: должен начинаться с ':: <id>' (найдено: {header!r})")
            continue
        decl = header[2:].strip()
        is_start = decl.startswith("*")
        node_id = decl.lstrip("*").strip()
        if not node_id:
            res.errors.append(f"Блок {bi}: пустой id ноды")
            continue
        if node_id in seen_ids:
            res.errors.append(f"Нода '{node_id}' объявлена дважды")
        seen_ids.add(node_id)

        node: dict = {"id": node_id}
        if is_start:
            node["type"] = "start"
            start_count += 1
        say_parts: list[str] = []
        actions: list[dict] = []

        for ln in lines[1:]:
            stripped = ln.strip()
            kw, _, rest = stripped.partition(" ")
            rest = rest.strip()
            kw = kw.lower()
            if kw == "when":
                node["triggers"] = [t.strip() for t in rest.split(",") if t.strip()]
            elif kw == "say":
                if rest:
                    say_parts.append(rest)
            elif kw == "do":
                a_type, params = _parse_params(rest)
                if not a_type:
                    res.errors.append(f"Нода '{node_id}': пустой 'do'")
                    continue
                if a_type not in KNOWN_ACTIONS:
                    res.errors.append(f"Нода '{node_id}': неизвестное действие '{a_type}'. Доступно: {', '.join(sorted(KNOWN_ACTIONS))}")
                for req in ACTIONS_NEEDING.get(a_type, []):
                    if req not in params:
                        res.errors.append(f"Нода '{node_id}': действие '{a_type}' требует параметр '{req}' (напр. do {a_type} {req}=...)")
                actions.append({"type": a_type, **params})
            elif kw == "listen":
                if rest not in {"before", "after"}:
                    res.errors.append(f"Нода '{node_id}': listen должно быть 'before' или 'after'")
                else:
                    node["listen_mode"] = rest
            elif kw == "goto":
                m = re.match(r"^(\S+)(?:\s+if\s+(.+))?$", rest)
                if not m:
                    res.errors.append(f"Нода '{node_id}': неверный goto: {rest!r}")
                    continue
                target, cond = m.group(1), m.group(2)
                edge = {"from": node_id, "to": target}
                if cond:
                    edge["condition"] = f"contains:{cond.strip().lower()}"
                edges.append(edge)
            else:
                res.errors.append(f"Нода '{node_id}': неизвестная директива '{kw}' (строка: {stripped!r})")

        if say_parts:
            node["answer"] = " ".join(say_parts)
        if actions:
            node["actions"] = actions
        nodes.append(node)

    # cross-checks
    valid_ids = {n["id"] for n in nodes}
    for edge in edges:
        if edge["to"] not in valid_ids:
            res.errors.append(f"goto ведёт на несуществующую ноду '{edge['to']}'")
    if start_count > 1:
        res.errors.append("Должна быть только одна стартовая нода (помечена '*')")
    if not nodes:
        res.errors.append("Не найдено ни одной ноды")

    script = {"nodes": nodes}
    if edges:
        script["edges"] = edges
    res.script_json = script
    res.warnings = _lint_warnings(script)
    return res


def validate_script(script: dict) -> dict:
    """Validate an existing script_json (e.g. built in the visual editor)."""
    errors: list[str] = []
    nodes = script.get("nodes", []) if isinstance(script, dict) else []
    edges = script.get("edges", []) if isinstance(script, dict) else []
    if not isinstance(nodes, list) or not nodes:
        errors.append("script_json.nodes должен быть непустым списком")
        return {"ok": False, "errors": errors, "warnings": []}
    ids: set[str] = set()
    start_count = 0
    for i, node in enumerate(nodes, 1):
        nid = str(node.get("id") or "")
        if not nid:
            errors.append(f"Нода #{i}: отсутствует id")
        elif nid in ids:
            errors.append(f"Дублирующийся id ноды: '{nid}'")
        ids.add(nid)
        if node.get("type") == "start":
            start_count += 1
        for action in node.get("actions", []) or []:
            a_type = action.get("type")
            if a_type not in KNOWN_ACTIONS:
                errors.append(f"Нода '{nid}': неизвестное действие '{a_type}'")
            for req in ACTIONS_NEEDING.get(a_type, []):
                if not action.get(req):
                    errors.append(f"Нода '{nid}': действие '{a_type}' требует '{req}'")
    for edge in edges:
        if str(edge.get("to")) not in ids:
            errors.append(f"edge ведёт на несуществующую ноду '{edge.get('to')}'")
        if str(edge.get("from")) not in ids:
            errors.append(f"edge исходит из несуществующей ноды '{edge.get('from')}'")
    if start_count > 1:
        errors.append("Более одной стартовой ноды")
    return {"ok": not errors, "errors": errors, "warnings": _lint_warnings(script)}


def _lint_warnings(script: dict) -> list[str]:
    warnings: list[str] = []
    nodes = script.get("nodes", [])
    has_start = any(n.get("type") == "start" for n in nodes)
    for node in nodes:
        nid = node.get("id", "?")
        if not node.get("triggers") and node.get("type") != "start":
            warnings.append(f"Нода '{nid}': нет триггеров — сработает только по потоку/в script-режиме")
        if not (node.get("answer") or node.get("actions")):
            warnings.append(f"Нода '{nid}': ничего не говорит и не делает")
    if not has_start:
        warnings.append("Нет стартовой ноды ('*' в DSL / type:start) — в script-режиме без совпадения нечем ответить")
    return warnings


def decompile(script: dict) -> str:
    """Turn an existing script_json back into editable DSL text."""
    nodes = script.get("nodes", []) if isinstance(script, dict) else []
    edges = script.get("edges", []) if isinstance(script, dict) else []
    edges_by_from: dict[str, list[dict]] = {}
    for e in edges:
        edges_by_from.setdefault(str(e.get("from")), []).append(e)

    out: list[str] = []
    for i, node in enumerate(nodes):
        nid = str(node.get("id") or f"node{i+1}")
        star = "* " if node.get("type") == "start" else ""
        out.append(f":: {star}{nid}")
        if node.get("triggers"):
            out.append("when " + ", ".join(node["triggers"]))
        answer = node.get("answer") or node.get("message") or node.get("label")
        if answer:
            out.append("say " + answer)
        for action in node.get("actions", []) or []:
            extra = " ".join(f"{k}={v}" for k, v in action.items() if k != "type")
            out.append(f"do {action.get('type')}" + (f" {extra}" if extra else ""))
        if node.get("listen_mode"):
            out.append("listen " + node["listen_mode"])
        if node.get("next_id"):
            out.append("goto " + str(node["next_id"]))
        for e in edges_by_from.get(nid, []):
            cond = (e.get("condition") or "").replace("contains:", "")
            out.append(f"goto {e.get('to')}" + (f" if {cond}" if cond else ""))
        out.append("")
    return "\n".join(out).strip() + "\n"


# ---- Offline dry-run: test a scenario without telephony/CRM/LLM ----
class _DryRunResult:
    def __init__(self, speech: str):
        self.speech = speech
        self.ok = True
        self.data: dict = {}


class DryRunExecutor:
    """Stub executor: records which actions would fire and narrates them,
    so authors can test scenario flow offline (no CRM/HTTP/LLM calls)."""

    def __init__(self):
        self.calls: list[dict] = []

    async def execute(self, action: dict, user_text: str) -> _DryRunResult:
        a_type = action.get("type", "note")
        self.calls.append({"type": a_type, "params": {k: v for k, v in action.items() if k != "type"}})
        return _DryRunResult(f"[{a_type}]")


async def dry_run(script: dict, mode: str, messages: list[str], system_prompt: str = "") -> list[dict]:
    """Run sample caller phrases through the engine and report what happens."""
    from app.services.ai_engine import AgentContext, VoiceAgentEngine

    results: list[dict] = []
    for msg in messages:
        stub = DryRunExecutor()
        ctx = AgentContext(
            tenant_id=0, scenario_name="dry-run", mode=mode,
            system_prompt=system_prompt, knowledge_base="", script_json=script,
            executor=stub, kb=None,
        )
        engine = VoiceAgentEngine(ctx)
        matched = engine._match_script(msg)  # introspect routing for author feedback
        turn = await engine.process_turn(msg)
        results.append({
            "message": msg,
            "matched_node": matched.get("id") if matched else None,
            "assistant_text": turn["assistant_text"],
            "actions_fired": stub.calls,
        })
    return results
