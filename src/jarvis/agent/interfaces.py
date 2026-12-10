from __future__ import annotations
from collections.abc import AsyncIterator
from typing import Any, Protocol
from jarvis.agent.events import AgentEvent
from jarvis.models import LLMRequest, LLMResponse, Message
from jarvis.tools.base import Tool
from jarvis.tools.context import ToolContext


class AgentProvider(Protocol):
    """Protocolo para provedor de LLM usado pelo agente."""

    async def chat(self, request: LLMRequest, provider_name: str | None = None) -> LLMResponse: ...

    def stream(
        self, request: LLMRequest, provider_name: str | None = None
    ) -> AsyncIterator[tuple[str, str, str]]: ...


class AgentLoop(Protocol):
    """Protocolo para loop de execucao do agente."""

    async def run_stream(
        self,
        messages: list[Message],
        tools: list[Tool],
        ctx: ToolContext,
        *,
        provider_name: str | None = None,
    ) -> AsyncIterator[AgentEvent]: ...


class AgentFactory(Protocol):
    """Factory para criar instancias de AgentLoop."""

    def create(
        self,
        router: AgentProvider,
        config: Any,  # AgentConfig
        *,
        event_emitter: Any = None,
        container: Any = None,
    ) -> AgentLoop: ...
