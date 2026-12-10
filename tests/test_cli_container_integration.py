"""Testes de integração CLI → Application → JarvisAssistant."""

from __future__ import annotations

from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from jarvis.cli import _chat, async_main
from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.container import Container
from jarvis.core.application import Application, create_application_container
from jarvis.assistant import JarvisAssistant
from jarvis.router import ModelRouter
from jarvis.tools.registry import ToolRegistry


class TestCLIContainerIntegration(IsolatedAsyncioTestCase):
    """Testes da integração Stage 2: CLI → ApplicationContainer → JarvisAssistant."""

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

    def _mock_assistant(self, ask_stream_return=None):
        """Cria mock do JarvisAssistant com ask_stream como async generator."""
        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.initialize = AsyncMock()

        if ask_stream_return is None:

            async def empty_gen(*args, **kwargs):
                return
                yield

            mock_assistant.ask_stream = empty_gen
        else:

            async def gen(*args, **kwargs):
                for item in ask_stream_return:
                    yield item

            mock_assistant.ask_stream = gen

        mock_assistant.active_conversation_id = 1
        mock_assistant.last_stream = MagicMock()
        mock_assistant.last_stream.response.provider = "test"
        mock_assistant.last_stream.response.model = "test-model"
        return mock_assistant

    @patch("jarvis.cli.Application")
    @patch("jarvis.cli.JarvisAssistant")
    async def test_chat_creates_application_container(
        self, mock_assistant_cls, mock_application_cls
    ):
        """_chat() deve criar Application e chamar initialize()."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_app = MagicMock(spec=Application)
        mock_app.container = mock_container
        mock_app.initialize = AsyncMock()
        mock_app.shutdown = AsyncMock()
        mock_application_cls.return_value = mock_app

        mock_assistant = self._mock_assistant()
        mock_assistant_cls.return_value = mock_assistant

        config = self._minimal_app_config()

        # Execute
        await _chat(config, "teste", None)

        # Verify
        mock_application_cls.assert_called_once_with(config)
        mock_app.initialize.assert_awaited_once()

    @patch("jarvis.cli.Application")
    @patch("jarvis.cli.JarvisAssistant")
    async def test_chat_passes_container_to_assistant(
        self, mock_assistant_cls, mock_application_cls
    ):
        """_chat() deve passar container do Application ao JarvisAssistant."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_app = MagicMock(spec=Application)
        mock_app.container = mock_container
        mock_app.initialize = AsyncMock()
        mock_app.shutdown = AsyncMock()
        mock_application_cls.return_value = mock_app

        mock_assistant = self._mock_assistant()
        mock_assistant_cls.return_value = mock_assistant

        config = self._minimal_app_config()

        # Execute
        await _chat(config, "teste", None)

        # Verify
        mock_assistant_cls.assert_called_once()
        args, kwargs = mock_assistant_cls.call_args
        self.assertIs(args[0], config)
        self.assertIs(kwargs.get("container"), mock_container)

    @patch("jarvis.cli.Application")
    @patch("jarvis.cli.JarvisAssistant")
    async def test_chat_initializes_assistant(self, mock_assistant_cls, mock_application_cls):
        """_chat() não deve mais chamar assistant.initialize() (feito pelo Application)."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_app = MagicMock(spec=Application)
        mock_app.container = mock_container
        mock_app.initialize = AsyncMock()
        mock_app.shutdown = AsyncMock()
        mock_application_cls.return_value = mock_app

        mock_assistant = self._mock_assistant()
        mock_assistant_cls.return_value = mock_assistant

        config = self._minimal_app_config()

        # Execute
        await _chat(config, "teste", None)

        # Verify - assistant.initialize() NÃO deve mais ser chamado (Application faz isso)
        mock_assistant.initialize.assert_not_awaited()

    @patch("jarvis.cli.Application")
    @patch("jarvis.cli.JarvisAssistant")
    async def test_chat_handles_application_initialization_failure(
        self, mock_assistant_cls, mock_application_cls
    ):
        """_chat() deve propagar erro se Application.initialize() falhar."""
        # Setup mock to raise exception
        mock_app = MagicMock(spec=Application)
        mock_app.initialize = AsyncMock(side_effect=RuntimeError("Falha na inicialização"))
        mock_application_cls.return_value = mock_app

        mock_assistant = self._mock_assistant()
        mock_assistant_cls.return_value = mock_assistant

        config = self._minimal_app_config()

        # Execute & Verify
        with self.assertRaises(RuntimeError) as cm:
            await _chat(config, "teste", None)

        self.assertIn("Falha na inicialização", str(cm.exception))

    @patch("jarvis.cli.Application")
    @patch("jarvis.cli.JarvisAssistant")
    async def test_chat_single_prompt_mode(self, mock_assistant_cls, mock_application_cls):
        """_chat() com prompt deve executar send() uma vez e retornar."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_app = MagicMock(spec=Application)
        mock_app.container = mock_container
        mock_app.initialize = AsyncMock()
        mock_app.shutdown = AsyncMock()
        mock_application_cls.return_value = mock_app

        mock_assistant = self._mock_assistant(["resposta"])
        mock_assistant_cls.return_value = mock_assistant

        config = self._minimal_app_config()

        # Execute
        result = await _chat(config, "prompt único", None)

        # Verify
        self.assertEqual(result, 0)
        mock_app.shutdown.assert_awaited_once()

    @patch("jarvis.cli.Application")
    @patch("jarvis.cli.JarvisAssistant")
    async def test_chat_interactive_mode_eof(self, mock_assistant_cls, mock_application_cls):
        """_chat() sem prompt deve lidar com EOFError graciosamente."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_app = MagicMock(spec=Application)
        mock_app.container = mock_container
        mock_app.initialize = AsyncMock()
        mock_app.shutdown = AsyncMock()
        mock_application_cls.return_value = mock_app

        mock_assistant = self._mock_assistant()
        mock_assistant_cls.return_value = mock_assistant

        config = self._minimal_app_config()

        # Mock input para levantar EOFError na primeira chamada
        with patch("builtins.input", side_effect=EOFError):
            result = await _chat(config, None, None)

        # Verify
        self.assertEqual(result, 0)
        mock_app.shutdown.assert_awaited_once()


class TestCLIContainerSharedResolution(IsolatedAsyncioTestCase):
    """Testes de resolução compartilhada via container real (sem mocks pesados)."""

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

        tools_from_container = container.resolve(ToolRegistry)
        self.assertIs(assistant._tool_registry, tools_from_container)

    async def test_container_singleton_behavior(self):
        """Container deve retornar mesma instância para singleton."""
        config = self._minimal_app_config()
        container = create_application_container(config)

        router1 = container.resolve(ModelRouter)
        router2 = container.resolve(ModelRouter)
        self.assertIs(router1, router2)

        tools1 = container.resolve(ToolRegistry)
        tools2 = container.resolve(ToolRegistry)
        self.assertIs(tools1, tools2)


class TestAsyncMainRegression(IsolatedAsyncioTestCase):
    """Testes de regressão dos comandos CLI não-chat."""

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

    @patch("jarvis.cli.load_config")
    @patch("jarvis.cli.Database")
    async def test_init_db_unchanged(self, mock_database, mock_load_config):
        """init-db não deve usar ApplicationContainer."""
        config = self._minimal_app_config()
        mock_load_config.return_value = config

        mock_db_instance = MagicMock()
        mock_db_instance.initialize = AsyncMock()
        mock_db_instance.sync_providers = AsyncMock()
        mock_database.return_value = mock_db_instance

        result = await async_main(["init-db"])

        self.assertEqual(result, 0)
        mock_database.assert_called_once_with(config.database_path)
        mock_db_instance.initialize.assert_called_once()
        mock_db_instance.sync_providers.assert_called_once_with(config.providers)

    @patch("jarvis.cli.load_config")
    async def test_providers_unchanged(self, mock_load_config):
        """providers não deve usar ApplicationContainer."""
        config = self._minimal_app_config()
        mock_load_config.return_value = config

        result = await async_main(["providers"])

        self.assertEqual(result, 0)
        # Apenas verifica que não explodiu e load_config foi chamado

    @patch("jarvis.cli.load_config")
    @patch("jarvis.cli.create_provider")
    async def test_doctor_unchanged(self, mock_create_provider, mock_load_config):
        """doctor não deve usar ApplicationContainer."""
        config = self._minimal_app_config()
        mock_load_config.return_value = config

        mock_provider = AsyncMock()
        mock_provider.health_check = AsyncMock(return_value=(True, "OK"))
        mock_create_provider.return_value = mock_provider

        result = await async_main(["doctor"])

        self.assertEqual(result, 0)
        mock_create_provider.assert_called()

    @patch("jarvis.cli.load_config")
    @patch("jarvis.cli.JarvisAssistant")
    @patch("jarvis.cli.Application")
    async def test_chat_command_uses_container(
        self, mock_application_cls, mock_assistant_cls, mock_load_config
    ):
        """async_main('chat') deve criar Application e passar container ao Assistant."""
        config = self._minimal_app_config()
        mock_load_config.return_value = config

        mock_container = MagicMock(spec=Container)
        mock_app = MagicMock(spec=Application)
        mock_app.container = mock_container
        mock_app.initialize = AsyncMock()
        mock_app.shutdown = AsyncMock()
        mock_application_cls.return_value = mock_app

        # Helper inline para evitar duplicação
        def _mock_assistant(ask_stream_return=None):
            mock_assistant = MagicMock(spec=JarvisAssistant)
            mock_assistant.initialize = AsyncMock()
            if ask_stream_return is None:

                async def empty_gen(*args, **kwargs):
                    return
                    yield

                mock_assistant.ask_stream = empty_gen
            else:

                async def gen(*args, **kwargs):
                    for item in ask_stream_return:
                        yield item

                mock_assistant.ask_stream = gen
            mock_assistant.active_conversation_id = 1
            mock_assistant.last_stream = MagicMock()
            mock_assistant.last_stream.response.provider = "test"
            mock_assistant.last_stream.response.model = "test-model"
            return mock_assistant

        mock_assistant = _mock_assistant(["resposta"])
        mock_assistant_cls.return_value = mock_assistant

        result = await async_main(["chat", "teste"])

        self.assertEqual(result, 0)
        mock_application_cls.assert_called_once_with(config)
        mock_app.initialize.assert_awaited_once()
        mock_app.shutdown.assert_awaited_once()
        mock_assistant_cls.assert_called_once()
        args, kwargs = mock_assistant_cls.call_args
        self.assertIs(kwargs.get("container"), mock_container)


if __name__ == "__main__":
    import unittest

    unittest.main()
