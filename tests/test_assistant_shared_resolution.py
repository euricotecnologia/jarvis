"""Testes de resolução compartilhada Stage 6: JarvisAssistant resolve Database, CognitiveEngine, MCPManager do ApplicationContainer."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.application import create_application_container
from jarvis.assistant import JarvisAssistant
from jarvis.cognition import CognitiveEngine
from jarvis.mcp import MCPManager
from jarvis.database import Database
from jarvis.router import ModelRouter
from jarvis.tools.registry import ToolRegistry


class TestAssistantSharedResolution(IsolatedAsyncioTestCase):
    """Testes de resolução compartilhada via container real (Stage 6)."""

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

    async def test_assistant_resolves_cognitive_engine_from_container(self):
        """JarvisAssistant deve resolver CognitiveEngine do container quando não injetado explicitamente."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        cog_from_container = container.resolve(CognitiveEngine)
        self.assertIs(assistant.cognition, cog_from_container)

    async def test_assistant_resolves_mcp_manager_from_container(self):
        """JarvisAssistant deve resolver MCPManager do container quando não injetado explicitamente."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        mcp_from_container = container.resolve(MCPManager)
        self.assertIs(assistant.mcp, mcp_from_container)

    async def test_assistant_resolves_database_from_container(self):
        """JarvisAssistant deve resolver Database do container quando não injetado explicitamente."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        db_from_container = container.resolve(Database)
        self.assertIs(assistant.database, db_from_container)

    async def test_shared_database_across_services(self):
        """Database, CognitiveEngine e MCPManager devem compartilhar a mesma instância de Database."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        # Verifica que todos usam a mesma instância de Database
        db_from_container = container.resolve(Database)
        cog_from_container = container.resolve(CognitiveEngine)
        mcp_from_container = container.resolve(MCPManager)

        # Assistant usa as instâncias do container
        self.assertIs(assistant.database, db_from_container)
        self.assertIs(assistant.cognition, cog_from_container)
        self.assertIs(assistant.mcp, mcp_from_container)

        # CognitiveEngine e MCPManager internamente usam o mesmo Database
        self.assertIs(cog_from_container.database, db_from_container)
        self.assertIs(mcp_from_container.database, db_from_container)

    async def test_container_singleton_shared_across_assistants(self):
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

    async def test_assistant_resolves_router_from_container(self):
        """JarvisAssistant deve resolver ModelRouter do container."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        router_from_container = container.resolve(ModelRouter)
        self.assertIs(assistant.router, router_from_container)

    async def test_assistant_resolves_tool_registry_from_container(self):
        """JarvisAssistant deve resolver ToolRegistry do container."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        tool_registry_from_container = container.resolve(ToolRegistry)
        self.assertIs(assistant._tool_registry, tool_registry_from_container)


class TestAssistantSharedResolutionWithLifecycle(IsolatedAsyncioTestCase):
    """Testes de resolução compartilhada com ciclo de vida (initialize/shutdown)."""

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

    async def test_initialize_calls_database_initialize_once_for_shared_db(self):
        """initialize() deve chamar database.initialize_async uma vez para Database compartilhado."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        # Mock database.initialize_async
        assistant.database.initialize_async = AsyncMock()
        assistant.database.sync_providers_async = AsyncMock()

        await assistant.initialize()
        await assistant.initialize()  # Segunda chamada - idempotente

        # Deve ter sido chamado apenas uma vez (idempotente)
        self.assertEqual(assistant.database.initialize_async.call_count, 1)

    async def test_shutdown_does_not_close_shared_database(self):
        """shutdown() NÃO deve fechar Database compartilhado (gerenciado pelo container)."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        assistant.database.close = AsyncMock()
        assistant.mcp.shutdown = MagicMock()

        await assistant.shutdown()
        await assistant.shutdown()  # Segunda chamada - idempotente

        # Database NÃO deve ser fechado
        assistant.database.close.assert_not_called()
        # MCP deve ser desligado
        self.assertTrue(assistant.mcp.shutdown.called)

    async def test_shutdown_emits_event(self):
        """shutdown() deve emitir evento assistant.shutdown."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        from jarvis.core.events import Events

        received = []

        async def handler(payload):
            received.append(payload)

        self.global_event_bus.subscribe(Events.ASSISTANT_SHUTDOWN, handler)
        try:
            await assistant.shutdown()
            await asyncio.sleep(0.01)

            self.assertEqual(len(received), 1)
            self.assertIn("active_conversation_id", received[0])
        finally:
            self.global_event_bus.unsubscribe(Events.ASSISTANT_SHUTDOWN, handler)


class TestAssistantWithoutContainerBackwardCompatibility(IsolatedAsyncioTestCase):
    """Testes de compatibilidade retroativa: Assistant sem container funciona como antes."""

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

    async def test_assistant_without_container_creates_own_database(self):
        """Assistant sem container cria próprio Database."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)

        self.assertIsInstance(assistant.database, Database)
        self.assertEqual(assistant.database.path, config.database_path)

    async def test_assistant_without_container_creates_own_cognition(self):
        """Assistant sem container cria próprio CognitiveEngine."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)

        self.assertIsInstance(assistant.cognition, CognitiveEngine)
        self.assertIs(assistant.cognition.database, assistant.database)

    async def test_assistant_without_container_creates_own_mcp(self):
        """Assistant sem container cria próprio MCPManager."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)

        self.assertIsInstance(assistant.mcp, MCPManager)
        self.assertIs(assistant.mcp.database, assistant.database)

    async def test_assistant_without_container_creates_own_router(self):
        """Assistant sem container cria próprio ModelRouter."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)

        from jarvis.router import ModelRouter

        self.assertIsInstance(assistant.router, ModelRouter)

    async def test_assistant_without_container_uses_global_tool_registry(self):
        """Assistant sem container usa ToolRegistry global."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)

        from jarvis.tools.registry import tool_registry

        self.assertIs(assistant._tool_registry, tool_registry)

    async def test_multiple_assistants_without_container_are_independent(self):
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

    async def test_on_media_callback_passed_to_tool_context(self):
        """Callback on_media deve ser passado para ToolContext."""
        config = self._minimal_app_config()
        media_callback = MagicMock()
        assistant = JarvisAssistant(config, on_media=media_callback)
        self.assertIs(assistant.on_media, media_callback)


if __name__ == "__main__":
    import unittest

    unittest.main()
