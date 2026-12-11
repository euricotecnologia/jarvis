from __future__ import annotations

"""Registry de Providers — desacopla factory de implementações concretas."""

from collections.abc import Callable
from jarvis.config import ProviderConfig
from jarvis.http import HttpClient
from jarvis.providers.base import LLMProvider


ProviderFactory = Callable[[ProviderConfig, HttpClient | None], LLMProvider]


class ProviderRegistry:
    """
    Registry de factories de providers.

    Permite registrar novos tipos de provider sem modificar o factory central.
    """

    def __init__(self) -> None:
        self._factories: dict[str, ProviderFactory] = {}

    def register(self, kind: str, factory: ProviderFactory) -> None:
        """Registra uma factory para um tipo de provider."""
        self._factories[kind] = factory

    def create(
        self, kind: str, config: ProviderConfig, http: HttpClient | None = None
    ) -> LLMProvider:
        """Cria uma instância do provider para o tipo especificado."""
        factory = self._factories.get(kind)
        if factory is None:
            raise ValueError(f"Tipo de provider não registrado: {kind}")
        return factory(config, http)

    def has(self, kind: str) -> bool:
        """Verifica se um tipo está registrado."""
        return kind in self._factories

    def kinds(self) -> list[str]:
        """Lista todos os tipos registrados."""
        return list(self._factories.keys())


# Instância global (singleton de processo)
provider_registry = ProviderRegistry()
