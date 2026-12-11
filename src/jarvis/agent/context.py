from __future__ import annotations
from typing import Any
from dataclasses import dataclass, field
from jarvis.config import AgentConfig
from jarvis.tools.context import ToolContext
from jarvis.database import Database


@dataclass
class AgentContext:
    """
    Contexto enriquecido para o agente, encapsulando ToolContext
    e dependencias opcionais (Container, EventBus, etc.).

    Permite injetar dependencias sem alterar a assinatura do ToolContext.
    """

    config: AgentConfig
    confirm: Any  # Callable[[str], Awaitable[bool]]
    database: Database | None = None
    vision: Any = None
    describe_image: Any = None
    emit_media: Any = None
    container: Any = None
    event_emitter: Any = None

    # Metadados internos
    _metadata: dict[str, Any] = field(default_factory=dict, init=False)

    def to_tool_context(self) -> ToolContext:
        """Converte para ToolContext compatível com ferramentas existentes."""
        return ToolContext(
            config=self.config,
            confirm=self.confirm,
            database=self.database,
            vision=self.vision,
            describe_image=self.describe_image,
            emit_media=self.emit_media,
        )

    def set_metadata(self, key: str, value: Any) -> None:
        """Armazena metadado arbitrario no contexto."""
        self._metadata[key] = value

    def get_metadata(self, key: str, default: Any = None) -> Any:
        """Recupera metadado do contexto."""
        return self._metadata.get(key, default)

    @classmethod
    def from_tool_context(cls, ctx: ToolContext, **extras: Any) -> AgentContext:
        """Cria AgentContext a partir de um ToolContext existente."""
        return cls(
            config=ctx.config,
            confirm=ctx.confirm,
            database=ctx.database,
            vision=ctx.vision,
            describe_image=ctx.describe_image,
            emit_media=ctx.emit_media,
            **extras,
        )
