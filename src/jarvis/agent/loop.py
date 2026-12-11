from __future__ import annotations
from collections.abc import AsyncIterator
from typing import Any

from jarvis.agent.events import AgentEvent, AgentEventEmitter
from jarvis.agent.interfaces import AgentProvider
from jarvis.agent.prompts import _wordwise
from jarvis.config import AgentConfig
from jarvis.models import LLMRequest, Message
from jarvis.tools.base import Tool
from jarvis.tools.context import ToolContext


def _get_event_bus() -> tuple[Any, Any] | tuple[None, None]:
    """Tenta obter o EventBus global e a classe Events (import tardio para evitar ciclos)."""
    try:
        from jarvis.core.events import event_bus, Events

        return event_bus, Events
    except Exception:  # noqa: BLE001
        return None, None


class ToolAgent:
    """
    Loop ReAct com function-calling NATIVO do provedor (sem protocolo de texto).

    Integra-se opcionalmente ao AgentEventEmitter para observabilidade
    e ao Core Container para resolucao de dependencias.
    """

    def __init__(
        self,
        router: AgentProvider,
        config: AgentConfig,
        *,
        event_emitter: AgentEventEmitter | None = None,
        container: Any = None,
    ) -> None:
        self.router = router
        self.config = config
        self.event_emitter = event_emitter
        self.container = container
        self.last_provider = ""
        self.last_model = ""

    async def _emit(self, event: AgentEvent) -> None:
        """Emite evento via emitter se disponivel."""
        if self.event_emitter:
            await self.event_emitter.emit(event)

    async def run_stream(
        self,
        messages: list[Message],
        tools: list[Tool],
        ctx: ToolContext,
        *,
        provider_name: str | None = None,
    ) -> AsyncIterator[AgentEvent]:
        by_name = {tool.name: tool for tool in tools}
        tool_defs = tuple(tool.definition() for tool in tools)
        working = list(messages)
        limit = self.config.max_output_chars

        for _step in range(self.config.max_iterations):
            request = LLMRequest(messages=tuple(working), tools=tool_defs)
            try:
                response = await self.router.chat(request, provider_name=provider_name)
            except Exception as exc:  # noqa: BLE001 - nao deixa o turno explodir
                message = (
                    f"Nao consegui falar com o provedor de IA agora ({exc}). "
                    "Tente de novo em instantes."
                )
                error_event = AgentEvent("error", str(exc))
                await self._emit(error_event)
                yield error_event

                for chunk in _wordwise(message):
                    delta_event = AgentEvent("delta", chunk)
                    await self._emit(delta_event)
                    yield delta_event

                final_event = AgentEvent("final", message)
                await self._emit(final_event)
                yield final_event
                return

            self.last_provider = response.provider or self.last_provider
            self.last_model = response.model or self.last_model

            if not response.tool_calls:
                text = (response.content or "").strip() or (
                    "Nao consegui gerar uma resposta agora."
                )
                for chunk in _wordwise(text):
                    delta_event = AgentEvent("delta", chunk)
                    await self._emit(delta_event)
                    yield delta_event

                final_event = AgentEvent("final", text)
                await self._emit(final_event)
                yield final_event
                return

            working.append(
                Message(
                    role="assistant",
                    content=response.content or "",
                    tool_calls=response.tool_calls,
                )
            )

            for call in response.tool_calls:
                tool = by_name.get(call.name)
                tool_event = AgentEvent(
                    "tool",
                    (
                        tool.confirm_message(call.arguments)
                        if tool is not None
                        else f"{call.name}(...)"
                    ),
                )
                await self._emit(tool_event)
                yield tool_event

                if tool is None:
                    working.append(
                        Message(
                            role="tool",
                            tool_call_id=call.id,
                            name=call.name,
                            content=(
                                f"Ferramenta '{call.name}' nao existe. "
                                f"Disponiveis: {', '.join(by_name) or 'nenhuma'}."
                            ),
                        )
                    )
                    error_event = AgentEvent("error", f"ferramenta desconhecida: {call.name}")
                    await self._emit(error_event)
                    yield error_event
                    continue

                if tool.is_destructive(call.arguments, ctx):
                    approved = await ctx.confirm(tool.confirm_message(call.arguments))
                    if not approved:
                        working.append(
                            Message(
                                role="tool",
                                tool_call_id=call.id,
                                name=call.name,
                                content="O usuario RECUSOU esta acao. Nao repita; "
                                "explique ou tome outro caminho.",
                            )
                        )
                        notice_event = AgentEvent("notice", "Acao recusada pelo usuario.")
                        await self._emit(notice_event)
                        yield notice_event
                        continue

                # Emit assistant.tool.executing
                bus_events = _get_event_bus()
                bus = bus_events[0]
                Events = bus_events[1]
                if bus is not None and Events is not None:
                    if bus.has_subscribers(Events.ASSISTANT_TOOL_EXECUTING):
                        try:
                            bus.publish_threadsafe(
                                Events.ASSISTANT_TOOL_EXECUTING,
                                {
                                    "tool_name": call.name,
                                    "arguments_preview": str(call.arguments)[:200],
                                },
                            )
                        except Exception:  # noqa: BLE001
                            pass

                try:
                    result = await tool.run(call.arguments, ctx)
                    if isinstance(result, str):
                        # algumas ferramentas devolvem texto puro em vez de ToolResult
                        from jarvis.tools.base import ToolResult

                        result = ToolResult(ok=True, content=result)
                    content = result.content
                    display = result.display or ("ok" if result.ok else "falhou")

                    # Emit assistant.tool.completed
                    bus_events = _get_event_bus()
                    bus = bus_events[0]
                    Events = bus_events[1]
                    if bus is not None and Events is not None:
                        if bus.has_subscribers(Events.ASSISTANT_TOOL_COMPLETED):
                            try:
                                bus.publish_threadsafe(
                                    Events.ASSISTANT_TOOL_COMPLETED,
                                    {
                                        "tool_name": call.name,
                                        "success": result.ok,
                                    },
                                )
                            except Exception:  # noqa: BLE001
                                pass

                except Exception as exc:  # noqa: BLE001 - vira contexto pro modelo
                    content = f"ERRO ao executar: {exc}"
                    display = f"{call.name}: erro"

                    # Emit assistant.tool.failed
                    bus_events = _get_event_bus()
                    bus = bus_events[0]
                    Events = bus_events[1]
                    if bus is not None and Events is not None:
                        if bus.has_subscribers(Events.ASSISTANT_TOOL_FAILED):
                            try:
                                bus.publish_threadsafe(
                                    Events.ASSISTANT_TOOL_FAILED,
                                    {
                                        "tool_name": call.name,
                                        "error": str(exc),
                                    },
                                )
                            except Exception:  # noqa: BLE001
                                pass

                    error_event = AgentEvent("error", f"{call.name}: {exc}")
                    await self._emit(error_event)
                    yield error_event
                else:
                    notice_event = AgentEvent("notice", f"{call.name}: {display}")
                    await self._emit(notice_event)
                    yield notice_event

                working.append(
                    Message(
                        role="tool",
                        tool_call_id=call.id,
                        name=call.name,
                        content=content[:limit],
                    )
                )

        limit_message = "Cheguei ao limite de passos sem concluir. Me diga se quer que eu siga."
        for chunk in _wordwise(limit_message):
            delta_event = AgentEvent("delta", chunk)
            await self._emit(delta_event)
            yield delta_event
        final_event = AgentEvent("final", limit_message)
        await self._emit(final_event)
        yield final_event
