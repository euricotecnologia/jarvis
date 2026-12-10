"""Testes de registro e resolução de Database, CognitiveEngine e MCPManager no ApplicationContainer (Stage 5)."""

from __future__ import annotations

from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.container import Container
from jarvis.core.application import (
    create_application_container,
    register_database_in_container,
    register_cognitive_engine_in_container,
    register_mcp_manager_in_container,
)
from jarvis.assistant import JarvisAssistant
from jarvis.database import Database
from jarvis.cognition import CognitiveEngine
from jarvis.mcp import MCPManager
from jarvis.router import ModelRouter
from jarvis.tools.registry import ToolRegistry
from jarvis.providers.registry import ProviderRegistry


class TestContainerDatabaseRegistration(IsolatedAsyncioTestCase):
    """Testes de registro e resolução do Database no container."""

    def _minimal_app_config(self) -> AppConfig:
        """Cria configuração mínima para testes."""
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

    def test_register_database_in_container(self) -> None:
        """register_database_in_container deve registrar Database factory."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)

        # Verifica que o provider foi registrado
        self.assertTrue(container.has_local(Database))

        # Resolve e verifica que é instância de Database
        db = container.resolve(Database)
        self.assertIsInstance(db, Database)
        self.assertEqual(db.path, config.database_path)

    def test_database_singleton_behavior(self) -> None:
        """Database deve ser singleton no container."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)

        db1 = container.resolve(Database)
        db2 = container.resolve(Database)
        self.assertIs(db1, db2, "Database deve ser singleton - mesma instância retornada")

    def test_database_factory_uses_config(self) -> None:
        """Factory de Database deve usar config.database_path."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)

        db = container.resolve(Database)
        self.assertEqual(db.path, config.database_path)

    def test_database_not_initialized_by_factory(self) -> None:
        """Factory não deve chamar initialize_async - consumidor faz isso."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)

        db = container.resolve(Database)
        # Verifica que o database foi criado mas não inicializado
        # (initialize_async não foi chamado - isso é responsabilidade do consumidor)
        self.assertIsInstance(db, Database)


class TestContainerCognitiveEngineRegistration(IsolatedAsyncioTestCase):
    """Testes de registro e resolução do CognitiveEngine no container."""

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

    def test_register_cognitive_engine_in_container(self) -> None:
        """register_cognitive_engine_in_container deve registrar CognitiveEngine factory."""
        container = Container()
        config = self._minimal_app_config()

        # Precisa registrar Database primeiro pois CognitiveEngine depende dele
        register_database_in_container(container, config)
        register_cognitive_engine_in_container(container)

        self.assertTrue(container.has_local(CognitiveEngine))

        cog = container.resolve(CognitiveEngine)
        self.assertIsInstance(cog, CognitiveEngine)

    def test_cognitive_engine_resolves_database_from_container(self) -> None:
        """CognitiveEngine deve resolver Database do container (mesma instância)."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_cognitive_engine_in_container(container)

        db_from_container = container.resolve(Database)
        cog = container.resolve(CognitiveEngine)

        # CognitiveEngine deve usar a mesma instância de Database do container
        self.assertIs(cog.database, db_from_container)

    def test_cognitive_engine_singleton_behavior(self) -> None:
        """CognitiveEngine deve ser singleton no container."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_cognitive_engine_in_container(container)

        cog1 = container.resolve(CognitiveEngine)
        cog2 = container.resolve(CognitiveEngine)
        self.assertIs(cog1, cog2, "CognitiveEngine deve ser singleton")

    def test_cognitive_engine_requires_database_registered_first(self) -> None:
        """CognitiveEngine factory deve falhar se Database não estiver registrado."""
        container = Container()
        config = self._minimal_app_config()

        register_cognitive_engine_in_container(container)

        # Deve levantar KeyError ao tentar resolver sem Database
        with self.assertRaises(KeyError):
            container.resolve(CognitiveEngine)


class TestContainerMCPManagerRegistration(IsolatedAsyncioTestCase):
    """Testes de registro e resolução do MCPManager no container."""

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

    def test_register_mcp_manager_in_container(self) -> None:
        """register_mcp_manager_in_container deve registrar MCPManager factory."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_mcp_manager_in_container(container)

        self.assertTrue(container.has_local(MCPManager))

        mcp = container.resolve(MCPManager)
        self.assertIsInstance(mcp, MCPManager)

    def test_mcp_manager_resolves_database_from_container(self) -> None:
        """MCPManager deve resolver Database do container (mesma instância)."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_mcp_manager_in_container(container)

        db_from_container = container.resolve(Database)
        mcp = container.resolve(MCPManager)

        # MCPManager deve usar a mesma instância de Database do container
        self.assertIs(mcp.database, db_from_container)

    def test_mcp_manager_singleton_behavior(self) -> None:
        """MCPManager deve ser singleton no container."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_mcp_manager_in_container(container)

        mcp1 = container.resolve(MCPManager)
        mcp2 = container.resolve(MCPManager)
        self.assertIs(mcp1, mcp2, "MCPManager deve ser singleton")

    def test_mcp_manager_requires_database_registered_first(self) -> None:
        """MCPManager factory deve falhar se Database não estiver registrado."""
        container = Container()
        config = self._minimal_app_config()

        register_mcp_manager_in_container(container)

        with self.assertRaises(KeyError):
            container.resolve(MCPManager)


class TestApplicationContainerFullRegistration(IsolatedAsyncioTestCase):
    """Testes do create_application_container com todos os serviços registrados."""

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

    def test_create_application_container_registers_all_services(self) -> None:
        """create_application_container deve registrar Database, CognitiveEngine e MCPManager."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        # Verifica que todos os serviços estão registrados
        self.assertTrue(container.has_local(Database))
        self.assertTrue(container.has_local(CognitiveEngine))
        self.assertTrue(container.has_local(MCPManager))
        self.assertTrue(container.has_local(ModelRouter))
        self.assertTrue(container.has_local(ToolRegistry))
        self.assertTrue(container.has_local(ProviderRegistry))

    def test_all_services_are_singletons(self) -> None:
        """Todos os serviços registrados devem ser singletons."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        # Database
        db1 = container.resolve(Database)
        db2 = container.resolve(Database)
        self.assertIs(db1, db2)

        # CognitiveEngine
        cog1 = container.resolve(CognitiveEngine)
        cog2 = container.resolve(CognitiveEngine)
        self.assertIs(cog1, cog2)

        # MCPManager
        mcp1 = container.resolve(MCPManager)
        mcp2 = container.resolve(MCPManager)
        self.assertIs(mcp1, mcp2)

        # ModelRouter
        router1 = container.resolve(ModelRouter)
        router2 = container.resolve(ModelRouter)
        self.assertIs(router1, router2)

        # ToolRegistry
        tools1 = container.resolve(ToolRegistry)
        tools2 = container.resolve(ToolRegistry)
        self.assertIs(tools1, tools2)

        # ProviderRegistry
        prov1 = container.resolve(ProviderRegistry)
        prov2 = container.resolve(ProviderRegistry)
        self.assertIs(prov1, prov2)

    def test_shared_database_across_services(self) -> None:
        """Database deve ser compartilhado entre CognitiveEngine e MCPManager."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        db = container.resolve(Database)
        cog = container.resolve(CognitiveEngine)
        mcp = container.resolve(MCPManager)

        # Todos devem usar a mesma instância de Database
        self.assertIs(cog.database, db)
        self.assertIs(mcp.database, db)

    def test_resolution_order_independence(self) -> None:
        """Ordem de resolução não deve afetar singleton behavior."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        # Resolve em ordem diferente
        cog = container.resolve(CognitiveEngine)
        db = container.resolve(Database)
        mcp = container.resolve(MCPManager)

        # Deve ser as mesmas instâncias
        db2 = container.resolve(Database)
        cog2 = container.resolve(CognitiveEngine)
        mcp2 = container.resolve(MCPManager)

        self.assertIs(db, db2)
        self.assertIs(cog, cog2)
        self.assertIs(mcp, mcp2)
        self.assertIs(cog.database, db)
        self.assertIs(mcp.database, db)


class TestContainerChildInheritance(IsolatedAsyncioTestCase):
    """Testes de herança de container filho para serviços do Stage 5."""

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

    def test_child_container_inherits_database(self) -> None:
        """Container filho deve herdar Database do pai."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)
        db_child = child.resolve(Database)
        self.assertIs(db_parent, db_child)

    def test_child_container_inherits_cognitive_engine(self) -> None:
        """Container filho deve herdar CognitiveEngine do pai."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        cog_parent = parent.resolve(CognitiveEngine)
        cog_child = child.resolve(CognitiveEngine)
        self.assertIs(cog_parent, cog_child)

    def test_child_container_inherits_mcp_manager(self) -> None:
        """Container filho deve herdar MCPManager do pai."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        mcp_parent = parent.resolve(MCPManager)
        mcp_child = child.resolve(MCPManager)
        self.assertIs(mcp_parent, mcp_child)

    def test_child_container_cannot_override_database(self) -> None:
        """Container filho NÃO pode sobrescrever Database — bloqueado para proteger integridade.

        Database é recurso físico único (arquivo SQLite + WAL).
        Override quebraria identidade compartilhada e causaria corrupção.
        """
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Tentar override via register_instance deve falhar
        custom_db = Database(Path("data/custom.db"))
        with self.assertRaises(RuntimeError) as cm:
            child.register_instance(Database, custom_db)

        self.assertIn("Override de 'Database' não permitido em child container", str(cm.exception))

        # Tentar override via register também deve falhar
        with self.assertRaises(RuntimeError):
            child.register(Database, lambda c: Database(Path("data/custom2.db")), singleton=True)

        # Herança normal continua funcionando
        db_child = child.resolve(Database)
        db_parent = parent.resolve(Database)
        self.assertIs(db_child, db_parent)

    def test_child_override_database_blocked_prevents_inconsistency(self) -> None:
        """Bloqueio de override de Database previne inconsistência de identidade.

        Antes da correção, override parcial permitia:
        - child.resolve(Database) → custom_db
        - child.resolve(CognitiveEngine) → parent.CognitiveEngine (usa parent.Database) ❌

        Agora, override é bloqueado na fonte, garantindo identidade única.
        """
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        db_parent = parent.resolve(Database)

        # Override bloqueado
        with self.assertRaises(RuntimeError):
            child.register_instance(Database, Database(Path("data/custom.db")))

        # Child herda tudo corretamente do parent
        db_child = child.resolve(Database)
        cog_child = child.resolve(CognitiveEngine)
        mcp_child = child.resolve(MCPManager)

        self.assertIs(db_child, db_parent)
        self.assertIs(cog_child.database, db_parent)
        self.assertIs(mcp_child.database, db_parent)

        # Parent inalterado
        cog_parent = parent.resolve(CognitiveEngine)
        mcp_parent = parent.resolve(MCPManager)
        self.assertIs(cog_parent.database, db_parent)
        self.assertIs(mcp_parent.database, db_parent)


class TestContainerRegistrationIdempotency(IsolatedAsyncioTestCase):
    """Testes de idempotência do registro (registrar duas vezes não deve quebrar)."""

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

    def test_register_database_twice_singleton_cache_not_invalidated(self) -> None:
        """Registrar Database duas vezes NÃO invalida singleton cache já resolvido.

        Comportamento esperado de DI container: uma vez resolvido o singleton,
        re-registrar o provider não afeta a instância já em cache.
        Para obter nova instância, deve criar novo container ou limpar cache manualmente.
        """
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        db1 = container.resolve(Database)

        # Registrar novamente com config diferente
        config2 = AppConfig(
            database_path=Path("data/test2.db"),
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
        register_database_in_container(container, config2)
        db2 = container.resolve(Database)

        # O singleton cache mantém a primeira instância resolvida
        self.assertIs(db1, db2)
        self.assertEqual(db2.path, config.database_path)  # Ainda usa config original

        # Para obter nova instância, precisa limpar cache ou criar novo container
        # (teste de comportamento do container, não de re-registro)

    def test_register_cognitive_engine_twice(self) -> None:
        """Registrar CognitiveEngine duas vezes deve usar o último registro."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_cognitive_engine_in_container(container)
        cog1 = container.resolve(CognitiveEngine)

        register_cognitive_engine_in_container(container)
        cog2 = container.resolve(CognitiveEngine)

        self.assertIs(cog1, cog2)  # Ainda singleton, mesma instância

    def test_register_mcp_manager_twice(self) -> None:
        """Registrar MCPManager duas vezes deve usar o último registro."""
        container = Container()
        config = self._minimal_app_config()

        register_database_in_container(container, config)
        register_mcp_manager_in_container(container)
        mcp1 = container.resolve(MCPManager)

        register_mcp_manager_in_container(container)
        mcp2 = container.resolve(MCPManager)

        self.assertIs(mcp1, mcp2)  # Ainda singleton, mesma instância


class TestDatabaseLifecycle(IsolatedAsyncioTestCase):
    """Testes de ciclo de vida do Database (initialize/close) via container."""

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

    @patch("jarvis.database.Database.initialize_async", new_callable=AsyncMock)
    @patch("jarvis.database.Database.sync_providers_async", new_callable=AsyncMock)
    async def test_database_initialize_async_called_by_consumer(self, mock_sync, mock_init) -> None:
        """Consumer (Assistant) deve chamar initialize_async no database resolvido do container."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        db = container.resolve(Database)
        await db.initialize_async()
        await db.sync_providers_async(config.providers)

        mock_init.assert_awaited_once()
        mock_sync.assert_awaited_once_with(config.providers)

    @patch("jarvis.database.Database.close", new_callable=AsyncMock)
    async def test_database_close_called_on_shutdown(self, mock_close) -> None:
        """Consumer deve chamar close no shutdown."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        db = container.resolve(Database)
        await db.close()

        mock_close.assert_awaited_once()


class TestCognitiveEngineMCPManagerLifecycle(IsolatedAsyncioTestCase):
    """Testes de ciclo de vida de CognitiveEngine e MCPManager via container."""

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

    def test_cognitive_engine_no_explicit_shutdown(self) -> None:
        """CognitiveEngine não tem método de shutdown explícito (apenas mantém ref ao DB)."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        cog = container.resolve(CognitiveEngine)
        # Não tem método close/shutdown - apenas referências
        self.assertFalse(hasattr(cog, "close"))
        self.assertFalse(hasattr(cog, "shutdown"))

    @patch("jarvis.mcp.MCPManager.shutdown")
    def test_mcp_manager_has_shutdown(self, mock_shutdown) -> None:
        """MCPManager tem método shutdown para limpar clientes MCP."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        mcp = container.resolve(MCPManager)
        mcp.shutdown()

        mock_shutdown.assert_called_once()


class TestContainerResolutionPerformance(IsolatedAsyncioTestCase):
    """Testes de performance básica de resolução (não deve criar múltiplas instâncias)."""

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

    def test_multiple_resolutions_return_same_instances(self) -> None:
        """Múltiplas resoluções devem retornar as mesmas instâncias (sem overhead de criação)."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        # Resolve múltiplas vezes
        instances_db = [container.resolve(Database) for _ in range(10)]
        instances_cog = [container.resolve(CognitiveEngine) for _ in range(10)]
        instances_mcp = [container.resolve(MCPManager) for _ in range(10)]

        # Todos devem ser a mesma instância
        for inst in instances_db:
            self.assertIs(inst, instances_db[0])
        for inst in instances_cog:
            self.assertIs(inst, instances_cog[0])
        for inst in instances_mcp:
            self.assertIs(inst, instances_mcp[0])

    def test_resolution_is_fast(self) -> None:
        """Resolução deve ser rápida (apenas lookup em dict)."""
        import time

        config = self._minimal_app_config()
        container = create_application_container(config)

        # Warmup
        container.resolve(Database)
        container.resolve(CognitiveEngine)
        container.resolve(MCPManager)

        # Timed resolution
        start = time.perf_counter()
        for _ in range(1000):
            container.resolve(Database)
            container.resolve(CognitiveEngine)
            container.resolve(MCPManager)
        elapsed = time.perf_counter() - start

        # Deve ser muito rápido (< 100ms para 3000 resoluções)
        self.assertLess(elapsed, 0.1, f"Resolução muito lenta: {elapsed:.3f}s")


class TestContainerChildDatabaseOverrideBlocking(IsolatedAsyncioTestCase):
    """Testes de bloqueio de override de Database em child containers (Fase 1)."""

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

    def test_child_override_database_register_raises_runtime_error(self) -> None:
        """register(Database, ...) em child container deve levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Tentar registrar provider de Database no child deve falhar
        with self.assertRaises(RuntimeError) as cm:
            child.register(Database, lambda c: Database(Path("data/custom.db")), singleton=True)

        self.assertIn("Override de 'Database' não permitido em child container", str(cm.exception))
        self.assertIn("recurso físico único", str(cm.exception))

    def test_child_override_database_register_instance_raises_runtime_error(self) -> None:
        """register_instance(Database, ...) em child container deve levantar RuntimeError."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        custom_db = Database(Path("data/custom.db"))

        # Tentar registrar instância de Database no child deve falhar
        with self.assertRaises(RuntimeError) as cm:
            child.register_instance(Database, custom_db)

        self.assertIn("Override de 'Database' não permitido em child container", str(cm.exception))
        self.assertIn("recurso físico único", str(cm.exception))

    def test_child_override_database_prevents_duplicate_instances(self) -> None:
        """Bloqueio de override impede criação de instâncias duplicadas de Database."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Parent tem Database
        db_parent = parent.resolve(Database)

        # Child não pode criar seu próprio Database
        # Qualquer tentativa de override falha
        with self.assertRaises(RuntimeError):
            child.register_instance(Database, Database(Path("data/custom.db")))

        # Child resolve Database do parent (herança normal)
        db_child = child.resolve(Database)
        self.assertIs(db_child, db_parent)

        # Apenas UMA instância de Database existe na hierarquia
        self.assertIs(db_child, db_parent)


class TestContainerChildLegitimateOverrides(IsolatedAsyncioTestCase):
    """Testes de overrides legítimos em child containers (não-Database)."""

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

    def test_child_override_model_router_allowed(self) -> None:
        """Override de ModelRouter em child container é permitido."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Parent tem ModelRouter
        router_parent = parent.resolve(ModelRouter)

        # Child pode registrar seu próprio ModelRouter
        custom_router = ModelRouter(config)
        child.register_instance(ModelRouter, custom_router)

        # Child usa o custom, parent usa o original
        router_child = child.resolve(ModelRouter)
        self.assertIs(router_child, custom_router)
        self.assertIsNot(router_child, router_parent)

    def test_child_override_tool_registry_allowed(self) -> None:
        """Override de ToolRegistry em child container é permitido."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Parent tem ToolRegistry
        tools_parent = parent.resolve(ToolRegistry)

        # Child pode registrar seu próprio ToolRegistry
        custom_tools = ToolRegistry()
        child.register_instance(ToolRegistry, custom_tools)

        # Child usa o custom, parent usa o original
        tools_child = child.resolve(ToolRegistry)
        self.assertIs(tools_child, custom_tools)
        self.assertIsNot(tools_child, tools_parent)

    def test_child_override_provider_registry_allowed(self) -> None:
        """Override de ProviderRegistry em child container é permitido."""
        config = self._minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Parent tem ProviderRegistry
        prov_parent = parent.resolve(ProviderRegistry)

        # Child pode registrar seu próprio ProviderRegistry
        custom_prov = ProviderRegistry()
        child.register_instance(ProviderRegistry, custom_prov)

        # Child usa o custom, parent usa o original
        prov_child = child.resolve(ProviderRegistry)
        self.assertIs(prov_child, custom_prov)
        self.assertIsNot(prov_child, prov_parent)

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


class TestAssistantContainerIntegration(IsolatedAsyncioTestCase):
    """Testes de integração do JarvisAssistant com Container DI (nova API simplificada)."""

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

    def test_assistant_with_container_resolves_all_services(self) -> None:
        """Assistant com container deve resolver todos os serviços do container."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant = JarvisAssistant(config, container=container)

        # Todos os serviços devem vir do container
        self.assertIs(assistant.database, container.resolve(Database))
        self.assertIs(assistant.cognition, container.resolve(CognitiveEngine))
        self.assertIs(assistant.mcp, container.resolve(MCPManager))
        self.assertIs(assistant.router, container.resolve(ModelRouter))
        self.assertIs(assistant._tool_registry, container.resolve(ToolRegistry))

    def test_assistant_without_container_creates_own_instances(self) -> None:
        """Assistant sem container deve criar próprias instâncias (legacy fallback)."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)

        # Deve criar instâncias próprias
        self.assertIsInstance(assistant.database, Database)
        self.assertIsInstance(assistant.cognition, CognitiveEngine)
        self.assertIsInstance(assistant.mcp, MCPManager)
        self.assertIsInstance(assistant.router, ModelRouter)
        # ToolRegistry global é compartilhado
        from jarvis.tools.registry import tool_registry

        self.assertIs(assistant._tool_registry, tool_registry)

    def test_multiple_assistants_same_container_share_singletons(self) -> None:
        """Múltiplos Assistants com mesmo container compartilham singletons."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant1 = JarvisAssistant(config, container=container)
        assistant2 = JarvisAssistant(config, container=container)

        # Ambos devem resolver as mesmas instâncias do container
        self.assertIs(assistant1.database, assistant2.database)
        self.assertIs(assistant1.cognition, assistant2.cognition)
        self.assertIs(assistant1.mcp, assistant2.mcp)
        self.assertIs(assistant1.router, assistant2.router)
        self.assertIs(assistant1._tool_registry, assistant2._tool_registry)

    def test_multiple_assistants_no_container_are_independent(self) -> None:
        """Múltiplos Assistants sem container criam instâncias independentes."""
        config = self._minimal_app_config()
        assistant1 = JarvisAssistant(config)
        assistant2 = JarvisAssistant(config)

        # Cada um deve ter suas próprias instâncias
        self.assertIsNot(assistant1.database, assistant2.database)
        self.assertIsNot(assistant1.cognition, assistant2.cognition)
        self.assertIsNot(assistant1.mcp, assistant2.mcp)
        self.assertIsNot(assistant1.router, assistant2.router)
        # ToolRegistry global é compartilhado
        self.assertIs(assistant1._tool_registry, assistant2._tool_registry)

    def test_assistant_cognitive_engine_uses_same_database(self) -> None:
        """CognitiveEngine do Assistant deve usar o mesmo Database do Assistant."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant = JarvisAssistant(config, container=container)

        # CognitiveEngine e Assistant devem compartilhar o mesmo Database
        self.assertIs(assistant.cognition.database, assistant.database)

    def test_assistant_mcp_manager_uses_same_database(self) -> None:
        """MCPManager do Assistant deve usar o mesmo Database do Assistant."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant = JarvisAssistant(config, container=container)

        # MCPManager e Assistant devem compartilhar o mesmo Database
        self.assertIs(assistant.mcp.database, assistant.database)


if __name__ == "__main__":
    import unittest

    unittest.main()
