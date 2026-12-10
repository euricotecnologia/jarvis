"""Testes de segurança do mecanismo de proteção de container (Fase 1B - T16)."""

from __future__ import annotations

from pathlib import Path
from unittest import IsolatedAsyncioTestCase

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.container import Container
from jarvis.core.application import create_application_container
from jarvis.database import Database
from jarvis.cognition import CognitiveEngine
from jarvis.mcp import MCPManager
from jarvis.core.events import EventBus


class TestContainerSecurity(IsolatedAsyncioTestCase):
    """Testes de segurança do mecanismo de proteção (T16)."""

    def _minimal_app_config(self) -> AppConfig:
        return AppConfig(
            database_path=Path("data/test.db"),
            default_provider="test",
            fallback_order=("test",),
            system_prompt="Test prompt",
            providers={
                "test": ProviderConfig(
                    name="test",
                    kind="openai",
                    model="test-model",
                    enabled=True,
                    base_url="http://localhost:1234",
                )
            },
            agent=AgentConfig(enabled=False),
        )

    # T16: Modificar _OVERRIDE_BLOCKED em runtime não deve permitir override
    def test_override_blocked_cannot_be_bypassed_via_class_attribute(self) -> None:
        """Modificar Container._OVERRIDE_BLOCKED em runtime não deve permitir override de serviços core."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Tenta bypass: limpar _OVERRIDE_BLOCKED (método antigo)
        Container._OVERRIDE_BLOCKED.clear()

        # Mesmo com _OVERRIDE_BLOCKED limpo, CORE_SERVICES (frozenset) ainda protege
        core_services = [
            (Database, lambda c: Database(Path("data/custom.db"))),
            (CognitiveEngine, lambda c: CognitiveEngine(c.resolve(Database))),
            (MCPManager, lambda c: MCPManager(c.resolve(Database))),
            (EventBus, lambda c: EventBus()),
        ]

        for service_type, factory in core_services:
            with self.subTest(service=service_type.__name__):
                # Deve ainda falhar porque CORE_SERVICES é imutável e verificado
                with self.assertRaises(RuntimeError) as cm:
                    child.register(service_type, factory, singleton=True)
                self.assertIn(
                    f"Override de '{service_type.__name__}' não permitido", str(cm.exception)
                )

    def test_core_services_immutable_after_registration(self) -> None:
        """CORE_SERVICES deve ser imutável após registro (frozenset)."""
        # Verifica que _CORE_SERVICES é frozenset
        self.assertIsInstance(Container._CORE_SERVICES, frozenset)

        # Tenta modificar diretamente (deve falhar ou não ter efeito)
        original_core = Container._CORE_SERVICES

        # Tentativa de adição direta (frozenset não suporta add) - causa AttributeError
        with self.assertRaises(AttributeError):
            Container._CORE_SERVICES.add(Database)  # type: ignore[attr-defined]

        # Verifica que não mudou
        self.assertIs(Container._CORE_SERVICES, original_core)

    def test_override_blocked_legacy_still_works(self) -> None:
        """_OVERRIDE_BLOCKED legada ainda funciona para compatibilidade."""
        # Cria container sem usar create_application_container
        parent = Container()
        child = parent.create_child()

        # Registra serviço na legada _OVERRIDE_BLOCKED
        Container._OVERRIDE_BLOCKED.add(Database)

        try:
            # Deve bloquear via _OVERRIDE_BLOCKED
            with self.assertRaises(RuntimeError) as cm:
                child.register(Database, lambda c: Database(Path("data/custom.db")), singleton=True)
            self.assertIn("Override de 'Database' não permitido", str(cm.exception))
        finally:
            # Limpa para não afetar outros testes
            Container._OVERRIDE_BLOCKED.discard(Database)

    def test_register_core_service_idempotent(self) -> None:
        """register_core_service deve ser idempotente (não duplicar)."""
        # Usa um serviço que NÃO está nos core services padrão
        from jarvis.tools.registry import ToolRegistry

        original_len = len(Container._CORE_SERVICES)
        self.assertNotIn(ToolRegistry, Container._CORE_SERVICES)

        # Chama múltiplas vezes
        Container.register_core_service(ToolRegistry)
        Container.register_core_service(ToolRegistry)
        Container.register_core_service(ToolRegistry)

        # Deve ter adicionado apenas uma vez
        self.assertEqual(len(Container._CORE_SERVICES), original_len + 1)
        self.assertIn(ToolRegistry, Container._CORE_SERVICES)

        # Limpa para não afetar outros testes (cria novo frozenset sem o serviço)
        Container._CORE_SERVICES = frozenset(
            s for s in Container._CORE_SERVICES if s != ToolRegistry
        )
        Container._OVERRIDE_BLOCKED.discard(ToolRegistry)

    def test_get_blocked_services_combines_both_sources(self) -> None:
        """_get_blocked_services deve combinar CORE_SERVICES e _OVERRIDE_BLOCKED."""
        # Adiciona serviço apenas na legada
        Container._OVERRIDE_BLOCKED.add(ModelRouter)

        try:
            blocked = Container._get_blocked_services()
            self.assertIn(Database, blocked)  # Do CORE_SERVICES
            self.assertIn(ModelRouter, blocked)  # Do _OVERRIDE_BLOCKED
        finally:
            Container._OVERRIDE_BLOCKED.discard(ModelRouter)

    def test_independent_container_can_register_anything(self) -> None:
        """Container independente (sem pai) pode registrar qualquer serviço."""
        # Container raiz (sem parent) não deve ser bloqueado
        root = Container()

        # Deve conseguir registrar todos os serviços core
        root.register(Database, lambda c: Database(Path("data/test.db")), singleton=True)
        root.register(
            CognitiveEngine, lambda c: CognitiveEngine(c.resolve(Database)), singleton=True
        )
        root.register(MCPManager, lambda c: MCPManager(c.resolve(Database)), singleton=True)
        root.register(EventBus, lambda c: EventBus(), singleton=True)

        # Deve resolver sem erro
        db = root.resolve(Database)
        cog = root.resolve(CognitiveEngine)
        mcp = root.resolve(MCPManager)
        event_bus = root.resolve(EventBus)

        self.assertIsInstance(db, Database)
        self.assertIsInstance(cog, CognitiveEngine)
        self.assertIsInstance(mcp, MCPManager)
        self.assertIsInstance(event_bus, EventBus)

    def test_child_of_independent_container_inherits_protection(self) -> None:
        """Child de container independente herda proteção se parent registrar core services."""
        root = Container()
        root.register(Database, lambda c: Database(Path("data/test.db")), singleton=True)

        # Registra como core service no parent
        Container.register_core_service(Database)

        try:
            child = root.create_child()

            # Child deve ser bloqueado para override
            with self.assertRaises(RuntimeError):
                child.register(Database, lambda c: Database(Path("data/custom.db")), singleton=True)

            # Mas herança normal funciona
            db_child = child.resolve(Database)
            db_root = root.resolve(Database)
            self.assertIs(db_child, db_root)
        finally:
            # Limpa (embora frozenset seja imutável, register_core_service cria novo)
            pass


# Import necessário para o teste
from jarvis.router import ModelRouter


if __name__ == "__main__":
    import unittest

    unittest.main()
