"""Testes de hierarquia de containers e proteção de serviços core (Fase 1B)."""

from __future__ import annotations

from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.container import Container
from jarvis.core.application import create_application_container
from jarvis.database import Database
from jarvis.cognition import CognitiveEngine
from jarvis.mcp import MCPManager
from jarvis.core.events import EventBus
from jarvis.router import ModelRouter
from jarvis.tools.registry import ToolRegistry
from jarvis.providers.registry import ProviderRegistry


class TestContainerChildHierarchy(IsolatedAsyncioTestCase):
    """Testes de herança de container filho para serviços core (T1-T6)."""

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

    # T1: Child sem overrides mantém identidade única para todos os serviços core
    def test_child_inherits_all_core_services_shared_identity(self) -> None:
        """Child sem overrides mantém identidade única para Database, CognitiveEngine, MCPManager, EventBus."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Todos os serviços core devem ser a mesma instância (herdada do parent)
        db_parent = parent.resolve(Database)
        cog_parent = parent.resolve(CognitiveEngine)
        mcp_parent = parent.resolve(MCPManager)
        event_bus_parent = parent.resolve(EventBus)

        db_child = child.resolve(Database)
        cog_child = child.resolve(CognitiveEngine)
        mcp_child = child.resolve(MCPManager)
        event_bus_child = child.resolve(EventBus)

        # Verifica identidade compartilhada
        self.assertIs(db_child, db_parent)
        self.assertIs(cog_child, cog_parent)
        self.assertIs(mcp_child, mcp_parent)
        self.assertIs(event_bus_child, event_bus_parent)

        # Verifica que CognitiveEngine e MCPManager usam o Database compartilhado
        self.assertIs(cog_child.database, db_parent)
        self.assertIs(mcp_child.database, db_parent)

    # T2: Override de serviço periférico não afeta serviços core
    def test_child_override_peripheral_service_isolation(self) -> None:
        """Override de ModelRouter/ToolRegistry/ProviderRegistry não afeta serviços core."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Override serviços periféricos (permitido)
        custom_router = ModelRouter(config)
        custom_tools = ToolRegistry()
        custom_prov = ProviderRegistry()

        child.register_instance(ModelRouter, custom_router)
        child.register_instance(ToolRegistry, custom_tools)
        child.register_instance(ProviderRegistry, custom_prov)

        # Serviços core devem permanecer herdados do parent
        db_parent = parent.resolve(Database)
        cog_parent = parent.resolve(CognitiveEngine)
        mcp_parent = parent.resolve(MCPManager)
        event_bus_parent = parent.resolve(EventBus)

        db_child = child.resolve(Database)
        cog_child = child.resolve(CognitiveEngine)
        mcp_child = child.resolve(MCPManager)
        event_bus_child = child.resolve(EventBus)

        self.assertIs(db_child, db_parent)
        self.assertIs(cog_child, cog_parent)
        self.assertIs(mcp_child, mcp_parent)
        self.assertIs(event_bus_child, event_bus_parent)

        # Serviços periféricos devem ser os customizados
        self.assertIs(child.resolve(ModelRouter), custom_router)
        self.assertIs(child.resolve(ToolRegistry), custom_tools)
        self.assertIs(child.resolve(ProviderRegistry), custom_prov)

    # T3: Override de CognitiveEngine é BLOQUEADO (proteção core service)
    def test_child_override_cognitive_engine_blocked(self) -> None:
        """Override de CognitiveEngine em child container é bloqueado (proteção core service)."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)

        # Tentativa de override deve ser bloqueada
        def custom_cog_factory(c: Container) -> CognitiveEngine:
            return CognitiveEngine(c.resolve(Database))

        with self.assertRaises(RuntimeError) as cm:
            child.register(CognitiveEngine, custom_cog_factory, singleton=True)

        self.assertIn(
            "Override de 'CognitiveEngine' não permitido em child container", str(cm.exception)
        )

        # Herança normal continua funcionando
        cog_child = child.resolve(CognitiveEngine)
        cog_parent = parent.resolve(CognitiveEngine)
        self.assertIs(cog_child, cog_parent)
        self.assertIs(cog_child.database, db_parent)

    # T4: Override de MCPManager é BLOQUEADO (proteção core service)
    def test_child_override_mcp_manager_blocked(self) -> None:
        """Override de MCPManager em child container é bloqueado (proteção core service)."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)

        # Tentativa de override deve ser bloqueada
        def custom_mcp_factory(c: Container) -> MCPManager:
            return MCPManager(c.resolve(Database))

        with self.assertRaises(RuntimeError) as cm:
            child.register(MCPManager, custom_mcp_factory, singleton=True)

        self.assertIn(
            "Override de 'MCPManager' não permitido em child container", str(cm.exception)
        )

        # Herança normal continua funcionando
        mcp_child = child.resolve(MCPManager)
        mcp_parent = parent.resolve(MCPManager)
        self.assertIs(mcp_child, mcp_parent)
        self.assertIs(mcp_child.database, db_parent)

    # T5: Herança de 3 níveis mantém identidade
    def test_grandchild_transitive_inheritance(self) -> None:
        """Herança de 3 níveis (parent -> child -> grandchild) mantém identidade."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()
        grandchild = child.create_child()

        # Resolve no grandchild sem overrides
        db_g = grandchild.resolve(Database)
        cog_g = grandchild.resolve(CognitiveEngine)
        mcp_g = grandchild.resolve(MCPManager)
        event_bus_g = grandchild.resolve(EventBus)

        db_p = parent.resolve(Database)
        cog_p = parent.resolve(CognitiveEngine)
        mcp_p = parent.resolve(MCPManager)
        event_bus_p = parent.resolve(EventBus)

        # Todos devem ser as mesmas instâncias do parent
        self.assertIs(db_g, db_p)
        self.assertIs(cog_g, cog_p)
        self.assertIs(mcp_g, mcp_p)
        self.assertIs(event_bus_g, event_bus_p)

        # E CognitiveEngine/MCPManager devem usar o Database compartilhado
        self.assertIs(cog_g.database, db_p)
        self.assertIs(mcp_g.database, db_p)

    # T6: No container raiz, serviços core são singletons compartilhados
    def test_root_container_shared_core_services_contract(self) -> None:
        """No container raiz, Database/CognitiveEngine/MCPManager/EventBus são singletons compartilhados."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        db = container.resolve(Database)
        cog = container.resolve(CognitiveEngine)
        mcp = container.resolve(MCPManager)
        event_bus = container.resolve(EventBus)

        # Múltiplas resoluções retornam a mesma instância
        self.assertIs(container.resolve(Database), db)
        self.assertIs(container.resolve(CognitiveEngine), cog)
        self.assertIs(container.resolve(MCPManager), mcp)
        self.assertIs(container.resolve(EventBus), event_bus)

        # CognitiveEngine e MCPManager usam o mesmo Database
        self.assertIs(cog.database, db)
        self.assertIs(mcp.database, db)


class TestContainerCoreServicesOverrideBlocking(IsolatedAsyncioTestCase):
    """Testes de bloqueio de override para serviços core (T7-T12)."""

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

    # T7: register(CognitiveEngine, ...) em child deve levantar RuntimeError
    def test_child_override_cognitive_engine_blocked(self) -> None:
        """register(CognitiveEngine, ...) em child container deve levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        with self.assertRaises(RuntimeError) as cm:
            child.register(
                CognitiveEngine, lambda c: CognitiveEngine(c.resolve(Database)), singleton=True
            )

        self.assertIn(
            "Override de 'CognitiveEngine' não permitido em child container", str(cm.exception)
        )
        self.assertIn("identidade compartilhada", str(cm.exception))

    # T8: register_instance(CognitiveEngine, ...) em child deve levantar RuntimeError
    def test_child_override_cognitive_engine_register_instance_blocked(self) -> None:
        """register_instance(CognitiveEngine, ...) em child container deve levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        custom_cog = MagicMock(spec=CognitiveEngine)

        with self.assertRaises(RuntimeError) as cm:
            child.register_instance(CognitiveEngine, custom_cog)

        self.assertIn(
            "Override de 'CognitiveEngine' não permitido em child container", str(cm.exception)
        )

    # T9: register(MCPManager, ...) em child deve levantar RuntimeError
    def test_child_override_mcp_manager_blocked(self) -> None:
        """register(MCPManager, ...) em child container deve levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        with self.assertRaises(RuntimeError) as cm:
            child.register(MCPManager, lambda c: MCPManager(c.resolve(Database)), singleton=True)

        self.assertIn(
            "Override de 'MCPManager' não permitido em child container", str(cm.exception)
        )
        self.assertIn("identidade compartilhada", str(cm.exception))

    # T10: register_instance(MCPManager, ...) em child deve levantar RuntimeError
    def test_child_override_mcp_manager_register_instance_blocked(self) -> None:
        """register_instance(MCPManager, ...) em child container deve levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        custom_mcp = MagicMock(spec=MCPManager)

        with self.assertRaises(RuntimeError) as cm:
            child.register_instance(MCPManager, custom_mcp)

        self.assertIn(
            "Override de 'MCPManager' não permitido em child container", str(cm.exception)
        )

    # T11: register(EventBus, ...) / register_instance(EventBus, ...) em child deve levantar RuntimeError
    def test_child_override_event_bus_blocked(self) -> None:
        """register(EventBus, ...) e register_instance(EventBus, ...) em child devem levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Testa register
        with self.assertRaises(RuntimeError) as cm:
            child.register(EventBus, lambda c: EventBus(), singleton=True)
        self.assertIn("Override de 'EventBus' não permitido em child container", str(cm.exception))

        # Testa register_instance
        custom_bus = EventBus()
        with self.assertRaises(RuntimeError) as cm:
            child.register_instance(EventBus, custom_bus)
        self.assertIn("Override de 'EventBus' não permitido em child container", str(cm.exception))

    # T12: Todos os serviços core bloqueados consistentemente
    def test_child_override_all_core_services_blocked(self) -> None:
        """Tentar override de qualquer serviço em CORE_SERVICES falha consistentemente."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        core_services = [
            (Database, lambda c: Database(Path("data/custom.db"))),
            (CognitiveEngine, lambda c: CognitiveEngine(c.resolve(Database))),
            (MCPManager, lambda c: MCPManager(c.resolve(Database))),
            (EventBus, lambda c: EventBus()),
        ]

        for service_type, factory in core_services:
            with self.subTest(service=service_type.__name__):
                with self.assertRaises(RuntimeError) as cm:
                    child.register(service_type, factory, singleton=True)
                self.assertIn(
                    f"Override de '{service_type.__name__}' não permitido", str(cm.exception)
                )

                # Testa register_instance também
                with self.assertRaises(RuntimeError) as cm:
                    child.register_instance(service_type, MagicMock(spec=service_type))
                self.assertIn(
                    f"Override de '{service_type.__name__}' não permitido", str(cm.exception)
                )


class TestContainerChildOverrideDatabaseBehavior(IsolatedAsyncioTestCase):
    """Testes de comportamento atual do override de Database (T13-T15 - documentam risco R1)."""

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

    # T13: Override de Database faz CognitiveEngine usar parent.Database
    def test_child_override_database_breaks_cognitive_engine_sharing(self) -> None:
        """Override de Database faz CognitiveEngine usar parent.Database (R1 confirmado)."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)

        # Database NÃO está mais bloqueado para override (apenas core services via register_core_service)
        # Este teste documenta o comportamento atual de RISCO
        # NOTA: Com a nova implementação, Database TAMBÉM está bloqueado via register_core_service
        # Portanto, este teste agora espera que o override seja BLOQUEADO

        custom_db = Database(Path("data/custom.db"))
        with self.assertRaises(RuntimeError) as cm:
            child.register_instance(Database, custom_db)

        self.assertIn("Override de 'Database' não permitido em child container", str(cm.exception))

        # Verifica que herança normal ainda funciona
        db_child = child.resolve(Database)
        self.assertIs(db_child, db_parent)

    # T14: Override de Database faz MCPManager usar parent.Database
    def test_child_override_database_breaks_mcp_manager_sharing(self) -> None:
        """Override de Database faz MCPManager usar parent.Database (R1 confirmado)."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)

        custom_db = Database(Path("data/custom.db"))
        with self.assertRaises(RuntimeError):
            child.register_instance(Database, custom_db)

        # Herança normal
        mcp_child = child.resolve(MCPManager)
        mcp_parent = parent.resolve(MCPManager)
        self.assertIs(mcp_child, mcp_parent)
        self.assertIs(mcp_child.database, db_parent)

    # T15: Override de Database criaria instâncias duplicadas (agora bloqueado)
    def test_child_override_database_creates_duplicate_database_instances(self) -> None:
        """Override de Database criaria instâncias duplicadas no mesmo arquivo (agora bloqueado)."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)

        # Tentativa de override deve ser bloqueada
        custom_db = Database(Path("data/custom.db"))
        with self.assertRaises(RuntimeError):
            child.register_instance(Database, custom_db)

        # Apenas UMA instância existe na hierarquia
        db_child = child.resolve(Database)
        self.assertIs(db_child, db_parent)

        # Verifica que não há instância customizada acessível
        self.assertIsNot(db_child, custom_db)


if __name__ == "__main__":
    import unittest

    unittest.main()
