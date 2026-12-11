from __future__ import annotations

"""Event Bus — Pub/Sub assíncrono e thread-safe para desacoplamento de componentes.

Este módulo define:
- `EventBusProtocol`: Interface para testabilidade e substituição
- `EventBus`: Implementação padrão in-memory
- `Event`: Modelo base tipado para eventos
- `Events`: Nomes padronizados de eventos do sistema
"""

import asyncio
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable
from collections.abc import Awaitable, Callable, Mapping
from uuid import uuid4

_logger = logging.getLogger(__name__)

# Type alias para handlers (forward reference via string)
# Aceita tanto Event (novo API tipado) quanto dict (payload legada) para compatibilidade
EventHandler = Callable[[Any], Awaitable[None] | None]


@runtime_checkable
class EventBusProtocol(Protocol):
    """Protocolo do EventBus — permite mock/test double e implementações alternativas.

    Qualquer classe que implemente este protocolo pode ser usada como EventBus,
    facilitando testes unitários e integração com sistemas externos (ex: Redis, Kafka).
    """

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Registra um handler para um tipo de evento."""
        ...

    def unsubscribe(self, event_type: str, handler: EventHandler) -> None:
        """Remove um handler registrado."""
        ...

    async def publish(self, event: Event | str, payload: Any = None) -> None:
        """Publica um evento tipado para todos os handlers registrados.

        Suporta: publish(event: Event) ou publish(event_type: str, payload: Any).
        """
        ...

    def publish_threadsafe(self, event: Event | str, payload: Any = None) -> None:
        """Publica um evento de forma thread-safe (ex: QThread workers).

        Suporta: publish_threadsafe(event: Event) ou publish_threadsafe(event_type: str, payload: Any).
        """
        ...

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Define o event loop principal para publicação thread-safe."""
        ...

    def has_subscribers(self, event_type: str) -> bool:
        """Verifica se há handlers registrados para um tipo de evento."""
        ...

    def shutdown(self) -> None:
        """Fecha o EventBus limpando todos os subscribers e referências."""
        ...


@dataclass(frozen=True, slots=True)
class Event:
    """Evento base tipado — todos os eventos do sistema devem herdar desta classe.

    Attributes:
        type: Nome do evento (ex: "user.message", "tool.executed").
        payload: Dados estruturados do evento.
        timestamp: Momento da criação (UTC).
        correlation_id: ID para rastrear fluxos correlacionados.
        causation_id: ID do evento que causou este evento.
    """

    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    correlation_id: str = field(default_factory=lambda: str(uuid4()))
    causation_id: str | None = None

    def __post_init__(self) -> None:
        # Garante que timestamp é UTC naive (compatível com ISO 8601)
        if self.timestamp.tzinfo is not None:
            object.__setattr__(self, "timestamp", self.timestamp.replace(tzinfo=None))

    def with_causation(self, causation_id: str) -> Event:
        """Retorna novo evento com causation_id definido (para chaining)."""
        return Event(
            type=self.type,
            payload=self.payload,
            timestamp=self.timestamp,
            correlation_id=self.correlation_id,
            causation_id=causation_id,
        )


class EventBus:
    """
    Barramento de eventos assíncrono com suporte a publicação thread-safe.

    Permite desacoplar componentes: publishers não conhecem subscribers,
    e vice-versa. Suporta handlers síncronos e assíncronos.

    Implementa `EventBusProtocol` para testabilidade.
    """

    def __init__(self) -> None:
        # event_type -> list of handlers
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._lock = threading.RLock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._shutdown = False

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Registra um handler para um tipo de evento."""
        if self._shutdown:
            raise RuntimeError(
                "EventBus já finalizado — não é possível registrar handlers após shutdown()"
            )
        with self._lock:
            self._subscribers[event_type].append(handler)
        _logger.debug(
            "EventBus: handler registrado para evento '%s' (total: %d)",
            event_type,
            len(self._subscribers[event_type]),
        )

    def unsubscribe(self, event_type: str, handler: EventHandler) -> None:
        """Remove um handler registrado."""
        with self._lock:
            if handler in self._subscribers[event_type]:
                self._subscribers[event_type].remove(handler)
                _logger.debug(
                    "EventBus: handler removido do evento '%s' (restantes: %d)",
                    event_type,
                    len(self._subscribers[event_type]),
                )

    async def publish(self, event: Event | str, payload: Any = None) -> None:
        """
        Publica um evento para todos os handlers registrados.

        Suporta duas formas de chamada (compatibilidade retroativa):
        1. publish(event: Event) - novo API tipado
        2. publish(event_type: str, payload: Any) - API legada

        Erros em handlers individuais não interrompem outros handlers.
        """
        if self._shutdown:
            raise RuntimeError(
                "EventBus já finalizado — não é possível publicar eventos após shutdown()"
            )

        # Detecta qual API está sendo usada
        if isinstance(event, Event):
            event_obj = event
        else:
            # API legada: event_type, payload
            event_obj = Event(type=event, payload=payload or {})

        with self._lock:
            handlers = list(self._subscribers.get(event_obj.type, []))

        if not handlers:
            _logger.debug(
                "EventBus: publicando evento '%s' sem subscribers (payload: %s)",
                event_obj.type,
                event_obj.payload,
            )
            return

        _logger.debug(
            "EventBus: publicando evento '%s' para %d handler(s)", event_obj.type, len(handlers)
        )
        for handler in handlers:
            try:
                # Para compatibilidade retroativa, passa payload (dict) ao handler
                # Novos handlers podem inspecionar event_obj se precisarem de metadados
                result = handler(event_obj.payload)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as e:
                _logger.warning(
                    "EventBus: erro no handler do evento '%s': %s", event_obj.type, e, exc_info=True
                )

    def publish_threadsafe(self, event: Event | str, payload: Any = None) -> None:
        """
        Publica um evento de forma thread-safe (ex: QThread workers).

        Suporta duas formas de chamada (compatibilidade retroativa):
        1. publish_threadsafe(event: Event) - novo API tipado
        2. publish_threadsafe(event_type: str, payload: Any) - API legada

        Deve ser chamado após set_loop() ter sido chamado com o event loop principal.
        """
        if self._shutdown:
            raise RuntimeError(
                "EventBus já finalizado — não é possível publicar eventos thread-safe após shutdown()"
            )

        # Detecta qual API está sendo usada
        if isinstance(event, Event):
            event_obj = event
        else:
            # API legada: event_type, payload
            event_obj = Event(type=event, payload=payload or {})

        _logger.debug("EventBus: publish_threadsafe chamado para evento '%s'", event_obj.type)
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.publish(event_obj), self._loop)
        else:
            _logger.warning(
                "EventBus: publish_threadsafe ignorado para '%s' — loop não configurado ou não está rodando",
                event_obj.type,
            )

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Define o event loop principal para publicação thread-safe."""
        if self._shutdown:
            raise RuntimeError(
                "EventBus já finalizado — não é possível configurar loop após shutdown()"
            )
        self._loop = loop
        _logger.debug("EventBus: event loop configurado para publish_threadsafe")

    def has_subscribers(self, event_type: str) -> bool:
        """Verifica se há handlers registrados para um tipo de evento."""
        with self._lock:
            has_subs = bool(self._subscribers.get(event_type))
        _logger.debug("EventBus: has_subscribers('%s') = %s", event_type, has_subs)
        return has_subs

    def shutdown(self) -> None:
        """
        Fecha o EventBus limpando todos os subscribers e referências.

        Idempotente: pode ser chamado múltiplas vezes sem erro.
        Útil para testes e cleanup ordenado da aplicação.
        Após shutdown(), operações subscribe, set_loop, publish e publish_threadsafe
        levantam RuntimeError.
        """
        with self._lock:
            if self._shutdown:
                _logger.debug("EventBus: shutdown() chamado novamente (idempotente)")
                return
            self._shutdown = True
            subscriber_count = sum(len(handlers) for handlers in self._subscribers.values())
            event_type_count = len(self._subscribers)
            self._subscribers.clear()
            self._loop = None
        _logger.info(
            "EventBus: shutdown completo — %d evento(s), %d handler(s) removidos",
            event_type_count,
            subscriber_count,
        )


# Instância global (singleton de processo) — mantida para compatibilidade
event_bus = EventBus()


def register_event_bus_in_container(
    container: Any,
    *,
    singleton: bool = True,
) -> None:
    """Registra o EventBus no Container de DI.

    Args:
        container: Instância do Container (jarvis.core.container.Container)
        singleton: Se True, registra como singleton (padrão)
    """
    from jarvis.core.container import Container

    if not isinstance(container, Container):
        raise TypeError("container deve ser uma instância de jarvis.core.container.Container")

    def _bus_factory(c: Container) -> EventBus:
        return event_bus

    container.register(EventBus, _bus_factory, singleton=singleton)


# ---------------------------------------------------------------------------
# Eventos Tipados — Modelos de dados para cada tipo de evento
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UserMessageEvent(Event):
    """Evento: mensagem do usuário recebida."""

    type: str = "user.message"
    content: str = ""
    conversation_id: int | None = None


@dataclass(frozen=True, slots=True)
class AssistantResponseEvent(Event):
    """Evento: resposta do assistente gerada."""

    type: str = "assistant.response"
    content: str = ""
    conversation_id: int | None = None
    tool_calls: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class ToolExecutedEvent(Event):
    """Evento: ferramenta executada com sucesso."""

    type: str = "tool.executed"
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    duration_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class ToolErrorEvent(Event):
    """Evento: erro na execução de ferramenta."""

    type: str = "tool.error"
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    error_type: str = ""


@dataclass(frozen=True, slots=True)
class CognitionUpdatedEvent(Event):
    """Evento: estado cognitivo atualizado."""

    type: str = "cognition.updated"
    context_summary: str = ""
    active_goals: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VoiceSTTResultEvent(Event):
    """Evento: resultado de Speech-to-Text."""

    type: str = "voice.stt_result"
    text: str = ""
    confidence: float = 0.0
    language: str | None = None


@dataclass(frozen=True, slots=True)
class VoiceTTSStartEvent(Event):
    """Evento: início de Text-to-Speech."""

    type: str = "voice.tts_start"
    text: str = ""
    voice: str | None = None


@dataclass(frozen=True, slots=True)
class TelemetrySampleEvent(Event):
    """Evento: amostra de telemetria."""

    type: str = "telemetry.sample"
    metrics: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RoutineTriggeredEvent(Event):
    """Evento: rotina disparada."""

    type: str = "routine.triggered"
    routine_id: int = 0
    routine_name: str = ""
    trigger: str = ""  # "schedule", "manual", "event"


@dataclass(frozen=True, slots=True)
class ScheduleDueEvent(Event):
    """Evento: agendamento vencido."""

    type: str = "schedule.due"
    schedule_id: int = 0
    routine_id: int = 0


@dataclass(frozen=True, slots=True)
class MCPToolDiscoveredEvent(Event):
    """Evento: ferramenta MCP descoberta."""

    type: str = "mcp.tool_discovered"
    server_name: str = ""
    tool_name: str = ""
    tool_description: str = ""


@dataclass(frozen=True, slots=True)
class ConfigChangedEvent(Event):
    """Evento: configuração alterada."""

    type: str = "config.changed"
    key: str = ""
    old_value: Any = None
    new_value: Any = None


# ---------------------------------------------------------------------------
# Assistant Lifecycle Events (Stage 4)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AssistantInitializedEvent(Event):
    """Evento: assistente inicializado."""

    type: str = "assistant.initialized"
    version: str = ""


@dataclass(frozen=True, slots=True)
class AssistantConversationStartedEvent(Event):
    """Evento: conversa iniciada."""

    type: str = "assistant.conversation.started"
    conversation_id: int = 0


@dataclass(frozen=True, slots=True)
class AssistantUserMessageReceivedEvent(Event):
    """Evento: mensagem do usuário recebida na conversa."""

    type: str = "assistant.user_message.received"
    conversation_id: int = 0
    content: str = ""


@dataclass(frozen=True, slots=True)
class AssistantResponseStartedEvent(Event):
    """Evento: geração de resposta iniciada."""

    type: str = "assistant.response.started"
    conversation_id: int = 0


@dataclass(frozen=True, slots=True)
class AssistantResponseCompletedEvent(Event):
    """Evento: geração de resposta concluída."""

    type: str = "assistant.response.completed"
    conversation_id: int = 0
    duration_ms: float = 0.0
    tool_calls_count: int = 0


@dataclass(frozen=True, slots=True)
class AssistantToolExecutingEvent(Event):
    """Evento: execução de ferramenta iniciada."""

    type: str = "assistant.tool.executing"
    conversation_id: int = 0
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AssistantToolCompletedEvent(Event):
    """Evento: execução de ferramenta concluída."""

    type: str = "assistant.tool.completed"
    conversation_id: int = 0
    tool_name: str = ""
    duration_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class AssistantToolFailedEvent(Event):
    """Evento: execução de ferramenta falhou."""

    type: str = "assistant.tool.failed"
    conversation_id: int = 0
    tool_name: str = ""
    error: str = ""
    duration_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class AssistantConversationEndedEvent(Event):
    """Evento: conversa encerrada."""

    type: str = "assistant.conversation.ended"
    conversation_id: int = 0
    duration_ms: float = 0.0
    message_count: int = 0


@dataclass(frozen=True, slots=True)
class AssistantShutdownEvent(Event):
    """Evento: assistente desligado."""

    type: str = "assistant.shutdown"


# ---------------------------------------------------------------------------
# Registro de tipos de evento para deserialização/validação
# ---------------------------------------------------------------------------


# Mapeamento: event_type string -> Event class
EVENT_TYPE_REGISTRY: dict[str, type[Event]] = {
    "user.message": UserMessageEvent,
    "assistant.response": AssistantResponseEvent,
    "tool.executed": ToolExecutedEvent,
    "tool.error": ToolErrorEvent,
    "cognition.updated": CognitionUpdatedEvent,
    "voice.stt_result": VoiceSTTResultEvent,
    "voice.tts_start": VoiceTTSStartEvent,
    "telemetry.sample": TelemetrySampleEvent,
    "routine.triggered": RoutineTriggeredEvent,
    "schedule.due": ScheduleDueEvent,
    "mcp.tool_discovered": MCPToolDiscoveredEvent,
    "config.changed": ConfigChangedEvent,
    # Assistant Lifecycle
    "assistant.initialized": AssistantInitializedEvent,
    "assistant.conversation.started": AssistantConversationStartedEvent,
    "assistant.user_message.received": AssistantUserMessageReceivedEvent,
    "assistant.response.started": AssistantResponseStartedEvent,
    "assistant.response.completed": AssistantResponseCompletedEvent,
    "assistant.tool.executing": AssistantToolExecutingEvent,
    "assistant.tool.completed": AssistantToolCompletedEvent,
    "assistant.tool.failed": AssistantToolFailedEvent,
    "assistant.conversation.ended": AssistantConversationEndedEvent,
    "assistant.shutdown": AssistantShutdownEvent,
}


def create_event(event_type: str, payload: Mapping[str, Any]) -> Event:
    """Factory para criar evento tipado a partir de tipo e payload.

    Args:
        event_type: Tipo do evento (ex: "user.message")
        payload: Dicionário com dados do evento

    Returns:
        Instância da classe Event correspondente

    Raises:
        ValueError: Se event_type não estiver registrado
    """
    event_class = EVENT_TYPE_REGISTRY.get(event_type)
    if event_class is None:
        raise ValueError(f"Tipo de evento não registrado: {event_type}")

    # Adiciona campos base se não presentes
    base_fields: dict[str, Any] = {"type": event_type}
    base_fields.update(payload)
    return event_class(**base_fields)


def get_event_class(event_type: str) -> type[Event] | None:
    """Retorna a classe Event para um tipo, ou None se não registrado."""
    return EVENT_TYPE_REGISTRY.get(event_type)


# ---------------------------------------------------------------------------
# Nomes padronizados (mantido para compatibilidade)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Events:
    """Nomes padronizados de eventos do sistema (string constants)."""

    USER_MESSAGE = "user.message"
    ASSISTANT_RESPONSE = "assistant.response"
    TOOL_EXECUTED = "tool.executed"
    TOOL_ERROR = "tool.error"
    COGNITION_UPDATED = "cognition.updated"
    VOICE_STT_RESULT = "voice.stt_result"
    VOICE_TTS_START = "voice.tts_start"
    TELEMETRY_SAMPLE = "telemetry.sample"
    ROUTINE_TRIGGERED = "routine.triggered"
    SCHEDULE_DUE = "schedule.due"
    MCP_TOOL_DISCOVERED = "mcp.tool_discovered"
    CONFIG_CHANGED = "config.changed"

    # Assistant Lifecycle Events (Stage 4)
    ASSISTANT_INITIALIZED = "assistant.initialized"
    ASSISTANT_CONVERSATION_STARTED = "assistant.conversation.started"
    ASSISTANT_USER_MESSAGE_RECEIVED = "assistant.user_message.received"
    ASSISTANT_RESPONSE_STARTED = "assistant.response.started"
    ASSISTANT_RESPONSE_COMPLETED = "assistant.response.completed"
    ASSISTANT_TOOL_EXECUTING = "assistant.tool.executing"
    ASSISTANT_TOOL_COMPLETED = "assistant.tool.completed"
    ASSISTANT_TOOL_FAILED = "assistant.tool.failed"
    ASSISTANT_CONVERSATION_ENDED = "assistant.conversation.ended"
    ASSISTANT_SHUTDOWN = "assistant.shutdown"
