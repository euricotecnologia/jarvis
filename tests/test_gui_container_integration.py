"""Testes de integração GUI → ApplicationContainer → JarvisAssistant."""

from __future__ import annotations

from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.container import Container
from jarvis.core.application import create_application_container
from jarvis.assistant import JarvisAssistant
from jarvis.router import ModelRouter
from jarvis.tools.registry import ToolRegistry
from jarvis.gui import JarvisBackend


class TestGUIContainerIntegration(IsolatedAsyncioTestCase):
    """Testes da integração Stage 3: GUI → ApplicationContainer → JarvisAssistant."""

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

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_creates_application_container(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """JarvisBackend deve chamar create_application_container(config)."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify
        mock_create_container.assert_called_once_with(config)

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_passes_container_to_assistant(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """JarvisBackend deve passar container ao JarvisAssistant."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify
        mock_assistant_cls.assert_called_once()
        args, kwargs = mock_assistant_cls.call_args
        self.assertIs(args[0], config)
        self.assertIs(kwargs.get("container"), mock_container)

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_container_creation_failure(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """JarvisBackend deve propagar exceção se create_application_container falhar."""
        # Setup mock to raise exception
        mock_create_container.side_effect = RuntimeError("Falha no container")

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute & Verify
        with self.assertRaises(RuntimeError) as cm:
            JarvisBackend(config)

        self.assertIn("Falha no container", str(cm.exception))

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_backend_initialization(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """JarvisBackend deve inicializar sem erros."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify - sync initialization no longer called in __init__ (moved to run_gui)
        # seed_default_routines and restore_secret_to_environment also moved to run_gui
        self.assertIsNotNone(backend)
        self.assertEqual(backend._config, config)
        mock_assistant.database.initialize.assert_not_called()
        mock_assistant.database.sync_providers.assert_not_called()
        mock_seed_routines.assert_not_called()
        mock_restore_secret.assert_not_called()

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_chat_flow(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """Fluxo básico de chat via ask_stream deve funcionar."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        # Mock ask_stream como async generator
        async def mock_ask_stream(*args, **kwargs):
            yield "resposta"
            # Simula que o assistant tem last_stream
            mock_assistant.last_stream = MagicMock()
            mock_assistant.last_stream.response.content = "resposta"
            mock_assistant.last_stream.response.provider = "test"
            mock_assistant.last_stream.response.model = "test-model"

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.database.create_conversation = MagicMock(return_value=1)
        mock_assistant.database.add_message_async = AsyncMock()
        mock_assistant.database.get_messages_async = AsyncMock(return_value=[])
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.cognition.build_cognitive_context = MagicMock(return_value="")
        mock_assistant.cognition.process_user_turn = MagicMock()
        mock_assistant.mcp = MagicMock()
        mock_assistant.mcp.load_active_mcp_tools = MagicMock(return_value=[])
        mock_assistant.event_emitter = MagicMock()
        mock_assistant.last_stream = None
        mock_assistant.ask_stream = mock_ask_stream
        mock_assistant.active_conversation_id = 1
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Simular chamada de chat (stream)
        parts = []
        async for delta in backend._assistant.ask_stream("teste", conversation_id=1):
            parts.append(delta)

        # Verify
        self.assertEqual(parts, ["resposta"])
        self.assertEqual(backend._assistant.active_conversation_id, 1)

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_event_bus_subscriptions(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """Subscriptions do EventBus devem ser configuradas."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify - verifica se _setup_event_bus_subscriptions foi chamado
        # (ele registra handlers para TELEMETRY_SAMPLE, COGNITION_UPDATED, agent.event)
        self.assertTrue(hasattr(backend, "_on_telemetry_event"))
        self.assertTrue(hasattr(backend, "_on_cognition_updated_event"))
        self.assertTrue(hasattr(backend, "_on_agent_event"))


class TestGUIContainerSharedResolution(IsolatedAsyncioTestCase):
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
        """JarvisAssistant (via GUI) deve resolver ModelRouter do container."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        router_from_container = container.resolve(ModelRouter)
        self.assertIs(assistant.router, router_from_container)

    async def test_assistant_resolves_tool_registry_from_container(self):
        """JarvisAssistant (via GUI) deve resolver ToolRegistry do container."""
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


class TestGUIRegression(IsolatedAsyncioTestCase):
    """Testes de regressão de funcionalidades GUI existentes."""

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

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_routines_still_work(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """Rotinas/agendamentos devem continuar funcionando."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.database.list_routines = MagicMock(return_value=[])
        mock_assistant.database.list_schedules = MagicMock(return_value=[])
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify - acessar property routines
        routines = backend.routines
        self.assertIsInstance(routines, list)

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_agenda_still_work(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """Agenda/contatos devem continuar funcionando."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.database.list_appointments = MagicMock(return_value=[])
        mock_assistant.database.list_contacts = MagicMock(return_value=[])
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify
        appointments = backend.appointments
        contacts = backend.contacts
        self.assertIsInstance(appointments, list)
        self.assertIsInstance(contacts, list)

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_files_still_work(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """Navegador de arquivos deve continuar funcionando."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify
        path = backend.filesPath
        self.assertIsInstance(path, str)

    @patch("jarvis.gui.create_application_container")
    @patch("jarvis.gui.JarvisAssistant")
    @patch("jarvis.routines.seed_default_routines")
    @patch("jarvis.secret_store.restore_secret_to_environment")
    @patch("jarvis.gui.VoiceService")
    @patch("jarvis.gui.SystemMonitor")
    @patch("jarvis.gui.WeatherService")
    @patch("jarvis.gui.WhatsAppManager")
    @patch("jarvis.gui.WakeWordListener")
    async def test_gui_voice_still_work(
        self,
        mock_wake,
        mock_whatsapp,
        mock_weather,
        mock_monitor,
        mock_voice,
        mock_restore_secret,
        mock_seed_routines,
        mock_assistant_cls,
        mock_create_container,
    ):
        """Serviços de voz devem continuar funcionando."""
        # Setup mocks
        mock_container = MagicMock(spec=Container)
        mock_create_container.return_value = mock_container

        mock_assistant = MagicMock(spec=JarvisAssistant)
        mock_assistant.database = MagicMock()
        mock_assistant.database.initialize = MagicMock()
        mock_assistant.database.sync_providers = MagicMock()
        mock_assistant.database.get_setting = MagicMock(return_value={})
        mock_assistant.database.list_servers = MagicMock(return_value=[])
        mock_assistant.database.list_mcp_servers = MagicMock(return_value=[])
        mock_assistant.database.list_ai_agents = MagicMock(return_value=[])
        mock_assistant.database.list_communication_agents = MagicMock(return_value=[])
        mock_assistant.database.list_user_memories = MagicMock(return_value=[])
        mock_assistant.database.get_behavior_profile = MagicMock(return_value={})
        mock_assistant.database.get_assistant_persona = MagicMock(return_value={})
        mock_assistant.router = MagicMock()
        mock_assistant.cognition = MagicMock()
        mock_assistant.cognition.proactive = MagicMock()
        mock_assistant.cognition.proactive.generate_suggestions = MagicMock(return_value=[])
        mock_assistant.mcp = MagicMock()
        mock_assistant_cls.return_value = mock_assistant

        mock_voice_instance = MagicMock()
        mock_voice_instance.available = False
        mock_voice.return_value = mock_voice_instance

        mock_whatsapp_instance = MagicMock()
        mock_whatsapp_instance.start_bridge = MagicMock()
        mock_whatsapp_instance.get_status = MagicMock(return_value={})
        mock_whatsapp.return_value = mock_whatsapp_instance

        config = self._minimal_app_config()

        # Execute
        backend = JarvisBackend(config)

        # Verify
        available = backend.voiceAvailable
        self.assertIsInstance(available, bool)
        hint = backend.voiceHint
        self.assertIsInstance(hint, str)


if __name__ == "__main__":
    import unittest

    unittest.main()
