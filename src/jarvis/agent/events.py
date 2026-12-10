from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from collections.abc import Awaitable, Callable


@dataclass(frozen=True, slots=True)
class AgentEvent:
    """Evento emitido durante a execucao do loop do agente."""

    kind: str  # "delta" | "final" | "tool" | "notice" | "error"
    text: str = ""


# Type aliases para handlers
EventHandler = Callable[[AgentEvent], Awaitable[None] | None]


class AgentEventEmitter:
    """
    Emissor de eventos do agente com integracao opcional ao EventBus global.

    Permite que componentes externos (GUI, telemetria, etc.) assinem eventos
    do agente sem acoplamento direto.
    """

    def __init__(self) -> None:
        self._handlers: list[EventHandler] = []
        self._event_bus = None

    def set_event_bus(self, event_bus: Any) -> None:
        """Define o EventBus global para publicacao thread-safe (opcional)."""
        self._event_bus = event_bus

    def subscribe(self, handler: EventHandler) -> None:
        """Registra um handler para eventos do agente."""
        self._handlers.append(handler)

    def unsubscribe(self, handler: EventHandler) -> None:
        """Remove um handler registrado."""
        if handler in self._handlers:
            self._handlers.remove(handler)

    async def emit(self, event: AgentEvent) -> None:
        """Emite um evento para todos os handlers registrados."""
        # Handlers locais
        for handler in self._handlers:
            try:
                result = handler(event)
                if isinstance(result, Awaitable):
                    await result
            except Exception:
                # Erros em handlers nao interrompem o fluxo
                pass

        # Publica no EventBus global se configurado
        if self._event_bus and self._event_bus.has_subscribers("agent.event"):
            try:
                await self._event_bus.publish("agent.event", event)
            except Exception:
                pass

    def emit_sync(self, event: AgentEvent) -> None:
        """Emite evento de forma sincrona (para handlers nao-assincronos)."""
        for handler in self._handlers:
            try:
                result = handler(event)
                if isinstance(result, Awaitable):
                    # Se handler for async, avisa mas nao aguarda
                    pass
            except Exception:
                pass

        if self._event_bus and self._event_bus.has_subscribers("agent.event"):
            try:
                self._event_bus.publish_threadsafe("agent.event", event)
            except Exception:
                pass
