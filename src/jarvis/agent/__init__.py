from __future__ import annotations

"""Agent Module — Loop ReAct modularizado com integracao opcional a Container/EventBus.

Compatibilidade total mantida: todos os simbolos publicos do modulo original
estao disponiveis neste namespace.
"""

# Prompts e utilidades
from jarvis.agent.prompts import (
    RESPONSE_STYLE,
    build_agent_system_prompt,
    system_context,
    _wordwise,
)

# Eventos
from jarvis.agent.events import (
    AgentEvent,
    AgentEventEmitter,
    EventHandler,
)

# Loop principal
from jarvis.agent.loop import ToolAgent

# Contexto enriquecido
from jarvis.agent.context import AgentContext

# Interfaces (Protocolos)
from jarvis.agent.interfaces import (
    AgentProvider,
    AgentLoop,
    AgentFactory,
)

__all__ = [
    # Prompts
    "RESPONSE_STYLE",
    "build_agent_system_prompt",
    "system_context",
    "_wordwise",
    # Eventos
    "AgentEvent",
    "AgentEventEmitter",
    "EventHandler",
    # Loop
    "ToolAgent",
    # Contexto
    "AgentContext",
    # Interfaces
    "AgentProvider",
    "AgentLoop",
    "AgentFactory",
]
