"""Testes de eventos de ciclo de vida do Assistant (Stage 4)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.application import create_application_container
from jarvis.assistant import JarvisAssistant
from jarvis.core.events import event_bus, Events
from jarvis.models import LLMResponse


class TestAssistantLifecycleEvents(IsolatedAsyncioTestCase):
    """Testes de emissão de eventos de ciclo de vida do Assistant."""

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
                    base_url="http://localhost:1234"
                )
            },
            agent=AgentConfig(enabled=False),
        )

    def _setup_mock_assistant(self, assistant: JarvisAssistant) -> None:
        """Configura mocks completos para o assistant."""
        assistant.database.initialize_async = AsyncMock()
        assistant.database.sync_providers_async = AsyncMock()
        assistant.database.create_conversation_async = AsyncMock(return_value=42)
        assistant.database.add_message_async = AsyncMock()
        assistant.database.get_messages_async = AsyncMock(return_value=[])
        # Mock sync methods used in finally block
        assistant.database.create_conversation = MagicMock(return_value=42)
        assistant.database.add_message = MagicMock()
        assistant.database.get_messages = MagicMock(return_value=[])
        assistant.database.list_user_memories = MagicMock(return_value=[])
        assistant.database.get_behavior_profile = MagicMock(return_value={})
        assistant.database.get_assistant_persona = MagicMock(return_value={})

        # Mock router.stream
        async def mock_stream(*args, **kwargs):
            yield "resposta", "test", "test-model"
        assistant.router.stream = mock_stream

        # Mock cognition
        assistant.cognition.build_cognitive_context = MagicMock(return_value="")
        assistant.cognition.process_user_turn = MagicMock()
        assistant.cognition.consolidator.consolidate = AsyncMock(return_value=[])

        # Mock MCP
        assistant.mcp.load_active_mcp_tools = MagicMock(return_value=[])
        assistant.mcp.shutdown = MagicMock()

    async def test_initialize_emits_initialized_event(self):
        """initialize() deve emitir assistant.initialized após concluir."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)

        # Subscribe to event BEFORE calling initialize
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_INITIALIZED, handler)

        try:
            await assistant.initialize()
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            # Verify event was emitted
            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("config_default_provider", payload)
            self.assertIn("agent_enabled", payload)
            self.assertEqual(payload["config_default_provider"], "test")
            self.assertEqual(payload["agent_enabled"], False)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_INITIALIZED, handler)

    async def test_ask_stream_emits_conversation_started(self):
        """ask_stream() deve emitir assistant.conversation.started ao criar conversa."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Subscribe to event BEFORE calling ask_stream
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_CONVERSATION_STARTED, handler)

        try:
            # Consume the stream
            parts = []
            async for delta in assistant.ask_stream("teste"):
                parts.append(delta)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            # Verify event was emitted
            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("conversation_id", payload)
            self.assertIn("title", payload)
            self.assertEqual(payload["conversation_id"], 42)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_CONVERSATION_STARTED, handler)

    async def test_ask_stream_emits_user_message_received(self):
        """ask_stream() deve emitir assistant.user_message.received com texto."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Subscribe to event BEFORE calling ask_stream
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_USER_MESSAGE_RECEIVED, handler)

        try:
            parts = []
            async for delta in assistant.ask_stream("mensagem de teste"):
                parts.append(delta)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("conversation_id", payload)
            self.assertIn("message_length", payload)
            self.assertIn("has_attachments", payload)
            self.assertEqual(payload["conversation_id"], 42)
            self.assertEqual(payload["message_length"], len("mensagem de teste"))
            self.assertEqual(payload["has_attachments"], False)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_USER_MESSAGE_RECEIVED, handler)

    async def test_ask_stream_emits_response_started(self):
        """ask_stream() deve emitir assistant.response.started antes de stream."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Subscribe to event BEFORE calling ask_stream
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_RESPONSE_STARTED, handler)

        try:
            parts = []
            async for delta in assistant.ask_stream("teste"):
                parts.append(delta)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("conversation_id", payload)
            self.assertIn("provider", payload)
            self.assertIn("model", payload)
            self.assertIn("streaming", payload)
            self.assertEqual(payload["conversation_id"], 42)
            self.assertEqual(payload["streaming"], True)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_RESPONSE_STARTED, handler)

    async def test_ask_stream_emits_response_completed(self):
        """ask_stream() deve emitir assistant.response.completed ao persistir."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Subscribe to event BEFORE calling ask_stream
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_RESPONSE_COMPLETED, handler)

        try:
            parts = []
            async for delta in assistant.ask_stream("teste"):
                parts.append(delta)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("conversation_id", payload)
            self.assertIn("provider", payload)
            self.assertIn("model", payload)
            self.assertIn("response_length", payload)
            self.assertIn("tool_calls_count", payload)
            self.assertEqual(payload["conversation_id"], 42)
            self.assertEqual(payload["provider"], "test")
            self.assertEqual(payload["model"], "test-model")
            self.assertEqual(payload["response_length"], len("resposta"))
            self.assertEqual(payload["tool_calls_count"], 0)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_RESPONSE_COMPLETED, handler)

    async def test_shutdown_emits_shutdown_event(self):
        """shutdown() deve emitir assistant.shutdown."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Subscribe to event BEFORE calling shutdown
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_SHUTDOWN, handler)

        try:
            await assistant.shutdown()
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("active_conversation_id", payload)
            self.assertEqual(payload["active_conversation_id"], None)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_SHUTDOWN, handler)

    async def test_shutdown_idempotent(self):
        """shutdown() deve ser idempotente (pode ser chamado múltiplas vezes)."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Call shutdown twice - should not raise
        await assistant.shutdown()
        await assistant.shutdown()  # Second call should not fail

        # Verify mcp.shutdown was called (at least once)
        self.assertTrue(assistant.mcp.shutdown.called)

    async def test_events_only_published_when_subscribers_exist(self):
        """has_subscribers() check deve evitar overhead quando ninguém escuta."""
        config = self._minimal_app_config()
        container = create_application_container(config)
        assistant = JarvisAssistant(config, container=container)

        self._setup_mock_assistant(assistant)
        await assistant.initialize()

        # Verify no subscribers initially
        self.assertFalse(event_bus.has_subscribers(Events.ASSISTANT_RESPONSE_COMPLETED))

        # Should not raise even with no subscribers
        parts = []
        async for delta in assistant.ask_stream("teste"):
            parts.append(delta)

        # Still no subscribers
        self.assertFalse(event_bus.has_subscribers(Events.ASSISTANT_RESPONSE_COMPLETED))


class TestToolAgentLifecycleEvents(IsolatedAsyncioTestCase):
    """Testes de eventos de ferramentas do ToolAgent."""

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
                    base_url="http://localhost:1234"
                )
            },
            agent=AgentConfig(enabled=True, shell=False, browser=False),
        )

    def _make_tool_call(self, name: str, call_id: str = "call_1", arguments: dict | None = None):
        """Cria um objeto tool_call compatível com o que o router retorna."""
        from types import SimpleNamespace
        call = SimpleNamespace()
        call.id = call_id
        call.name = name
        call.arguments = arguments or {}
        return call

    async def test_tool_executing_event_emitted(self):
        """ToolAgent deve emitir assistant.tool.executing antes de executar tool."""
        from jarvis.agent.loop import ToolAgent
        from jarvis.agent.events import AgentEventEmitter
        from jarvis.router import ModelRouter
        from jarvis.tools.registry import ToolRegistry
        from jarvis.tools.context import ToolContext
        from jarvis.tools.base import Tool, ToolResult, Risk

        config = self._minimal_app_config()
        container = create_application_container(config)
        router = container.resolve(ModelRouter)
        tool_registry = container.resolve(ToolRegistry)

        # Create a simple test tool
        class TestTool(Tool):
            name = "test_tool"
            description = "Test tool"
            parameters = {"type": "object", "properties": {}}
            risk = Risk.SAFE

            async def execute(self, args, ctx):
                return ToolResult(ok=True, content="ok", display="ok")

        # Mock router.chat to return a response with tool call
        call_count = 0

        async def mock_chat(request, provider_name=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # First call: return tool call
                return LLMResponse(
                    provider="test",
                    model="test-model",
                    content="",
                    tool_calls=[self._make_tool_call("test_tool")]
                )
            else:
                # Second call: return final response
                return LLMResponse(
                    provider="test",
                    model="test-model",
                    content="Done",
                    tool_calls=[]
                )

        router.chat = mock_chat

        # Create agent with test tool
        tools = [TestTool()]
        event_emitter = AgentEventEmitter()
        agent = ToolAgent(router, config.agent, event_emitter=event_emitter)

        context = ToolContext(config=config.agent)

        # Subscribe to tool executing event
        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_TOOL_EXECUTING, handler)

        try:
            events = []
            async for event in agent.run_stream([], tools, context):
                events.append(event)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            # Verify tool executing event was emitted
            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("tool_name", payload)
            self.assertIn("arguments_preview", payload)
            self.assertEqual(payload["tool_name"], "test_tool")
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_TOOL_EXECUTING, handler)

    async def test_tool_completed_event_emitted(self):
        """ToolAgent deve emitir assistant.tool.completed após tool sucesso."""
        from jarvis.agent.loop import ToolAgent
        from jarvis.agent.events import AgentEventEmitter
        from jarvis.router import ModelRouter
        from jarvis.tools.registry import ToolRegistry
        from jarvis.tools.context import ToolContext
        from jarvis.tools.base import Tool, ToolResult, Risk

        config = self._minimal_app_config()
        container = create_application_container(config)
        router = container.resolve(ModelRouter)
        tool_registry = container.resolve(ToolRegistry)

        class TestTool(Tool):
            name = "test_tool"
            description = "Test tool"
            parameters = {"type": "object", "properties": {}}
            risk = Risk.SAFE

            async def execute(self, args, ctx):
                return ToolResult(ok=True, content="ok", display="ok")

        call_count = 0

        async def mock_chat(request, provider_name=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return LLMResponse(
                    provider="test",
                    model="test-model",
                    content="",
                    tool_calls=[self._make_tool_call("test_tool")]
                )
            else:
                return LLMResponse(
                    provider="test",
                    model="test-model",
                    content="Done",
                    tool_calls=[]
                )

        router.chat = mock_chat

        tools = [TestTool()]
        event_emitter = AgentEventEmitter()
        agent = ToolAgent(router, config.agent, event_emitter=event_emitter)

        context = ToolContext(config=config.agent)

        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_TOOL_COMPLETED, handler)

        try:
            events = []
            async for event in agent.run_stream([], tools, context):
                events.append(event)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("tool_name", payload)
            self.assertIn("success", payload)
            self.assertEqual(payload["tool_name"], "test_tool")
            self.assertEqual(payload["success"], True)
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_TOOL_COMPLETED, handler)

    async def test_tool_failed_event_emitted(self):
        """ToolAgent deve emitir assistant.tool.failed quando tool falha."""
        from jarvis.agent.loop import ToolAgent
        from jarvis.agent.events import AgentEventEmitter
        from jarvis.router import ModelRouter
        from jarvis.tools.registry import ToolRegistry
        from jarvis.tools.context import ToolContext
        from jarvis.tools.base import Tool, Risk

        config = self._minimal_app_config()
        container = create_application_container(config)
        router = container.resolve(ModelRouter)
        tool_registry = container.resolve(ToolRegistry)

        class FailingTool(Tool):
            name = "failing_tool"
            description = "Failing tool"
            parameters = {"type": "object", "properties": {}}
            risk = Risk.SAFE

            async def execute(self, args, ctx):
                raise RuntimeError("Tool failed!")

        call_count = 0

        async def mock_chat(request, provider_name=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return LLMResponse(
                    provider="test",
                    model="test-model",
                    content="",
                    tool_calls=[self._make_tool_call("failing_tool")]
                )
            else:
                return LLMResponse(
                    provider="test",
                    model="test-model",
                    content="Done",
                    tool_calls=[]
                )

        router.chat = mock_chat

        tools = [FailingTool()]
        event_emitter = AgentEventEmitter()
        agent = ToolAgent(router, config.agent, event_emitter=event_emitter)

        context = ToolContext(config=config.agent)

        received_events = []
        async def handler(payload):
            received_events.append(payload)

        event_bus.subscribe(Events.ASSISTANT_TOOL_FAILED, handler)

        try:
            events = []
            async for event in agent.run_stream([], tools, context):
                events.append(event)
            await asyncio.sleep(0.01)  # Allow event loop to process publish_threadsafe

            self.assertEqual(len(received_events), 1)
            payload = received_events[0]
            self.assertIn("tool_name", payload)
            self.assertIn("error", payload)
            self.assertEqual(payload["tool_name"], "failing_tool")
            self.assertIn("Tool failed!", payload["error"])
        finally:
            event_bus.unsubscribe(Events.ASSISTANT_TOOL_FAILED, handler)


if __name__ == "__main__":
    import unittest
    unittest.main()
