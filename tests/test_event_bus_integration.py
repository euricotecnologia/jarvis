"""Testes de integração do EventBus com componentes do sistema."""

import asyncio
import threading
import unittest

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.container import Container
from jarvis.core.events import (
    EventBus,
    Events,
    event_bus,
    register_event_bus_in_container,
)
from jarvis.agent.events import AgentEvent, AgentEventEmitter
from jarvis.cognition import CognitiveEngine
from jarvis.database import Database
from jarvis.telemetry import SystemMonitor


class EventBusCoreTests(unittest.TestCase):
    """Testes básicos do EventBus."""

    def test_event_bus_singleton(self) -> None:
        """Verifica que event_bus é singleton."""
        from jarvis.core.events import event_bus as eb1
        from jarvis.core.events import event_bus as eb2

        self.assertIs(eb1, eb2)

    def test_subscribe_and_publish(self) -> None:
        """Testa subscribe e publish básico."""
        bus = EventBus()
        received = []

        async def handler(payload):
            received.append(payload)

        bus.subscribe("test.event", handler)

        async def run():
            await bus.publish("test.event", {"data": "hello"})

        asyncio.run(run())
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["data"], "hello")

    def test_publish_threadsafe(self) -> None:
        """Testa publish_threadsafe com event loop."""
        bus = EventBus()
        received = []
        done = threading.Event()

        async def handler(payload):
            received.append(payload)
            done.set()

        bus.subscribe("test.event", handler)

        # Cria e inicia o loop em uma thread
        loop = asyncio.new_event_loop()
        bus.set_loop(loop)
        loop_ready = threading.Event()

        def run_loop():
            loop_ready.set()
            loop.run_forever()
            loop.close()

        loop_thread = threading.Thread(target=run_loop, daemon=True)
        loop_thread.start()

        # Aguarda loop estar rodando
        loop_ready.wait(timeout=1.0)

        # Agora chama publish_threadsafe de outra thread
        def run_in_loop():
            bus.publish_threadsafe("test.event", {"thread": "data"})

        t = threading.Thread(target=run_in_loop)
        t.start()
        t.join()

        # Aguarda o handler ser chamado
        done.wait(timeout=1.0)

        # Para o loop
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=1.0)

        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["thread"], "data")

    def test_has_subscribers(self) -> None:
        """Testa verificação de subscribers."""
        bus = EventBus()
        self.assertFalse(bus.has_subscribers("empty.event"))

        async def handler(payload):
            pass

        bus.subscribe("test.event", handler)
        self.assertTrue(bus.has_subscribers("test.event"))

    def test_unsubscribe(self) -> None:
        """Testa remoção de handler."""
        bus = EventBus()
        received = []

        async def handler(payload):
            received.append(payload)

        bus.subscribe("test.event", handler)
        bus.unsubscribe("test.event", handler)

        asyncio.run(bus.publish("test.event", {"data": "hello"}))
        self.assertEqual(len(received), 0)


class EventBusContainerRegistrationTests(unittest.TestCase):
    """Testes de registro do EventBus no Container."""

    def test_register_event_bus_in_container(self) -> None:
        """Testa registro do EventBus no container."""
        container = Container()
        register_event_bus_in_container(container)
        resolved = container.resolve(EventBus)
        self.assertIs(resolved, event_bus)

    def test_register_event_bus_singleton(self) -> None:
        """Testa comportamento singleton no container."""
        container = Container()
        register_event_bus_in_container(container, singleton=True)
        r1 = container.resolve(EventBus)
        r2 = container.resolve(EventBus)
        self.assertIs(r1, r2)

    def test_child_container_inherits_event_bus(self) -> None:
        """Testa que container filho herda EventBus."""
        parent = Container()
        register_event_bus_in_container(parent)
        child = parent.create_child()
        resolved = child.resolve(EventBus)
        self.assertIs(resolved, event_bus)


class EventBusCognitionIntegrationTests(unittest.TestCase):
    """Testes de integração EventBus com CognitiveEngine."""

    def _minimal_app_config(self) -> AppConfig:
        from pathlib import Path

        return AppConfig(
            database_path=Path("data/test.db"),
            default_provider="test",
            fallback_order=("test",),
            system_prompt="Test prompt",
            providers={
                "test": ProviderConfig(
                    name="test",
                    kind="openai",
                    model="test",
                    enabled=True,
                    base_url="http://localhost:1234",
                )
            },
            agent=AgentConfig(enabled=True),
        )

    def test_process_user_turn_publishes_event(self) -> None:
        """Testa que process_user_turn publica evento COGNITION_UPDATED."""
        received = []
        done = threading.Event()

        async def handler(payload):
            received.append(payload)
            done.set()

        event_bus.subscribe(Events.COGNITION_UPDATED, handler)

        # Cria engine com database real (em memória)
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name

        try:
            db = Database(db_path)
            db.initialize()
            engine = CognitiveEngine(db)

            engine.process_user_turn("Olá, sou o Gustavo", "Olá Gustavo!", "calculadora")

            # Aguarda o handler ser chamado
            done.wait(timeout=1.0)

            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["user_message"], "Olá, sou o Gustavo")
            self.assertEqual(received[0]["assistant_reply"], "Olá Gustavo!")
            self.assertEqual(received[0]["tool_used"], "calculadora")
        finally:
            event_bus.unsubscribe(Events.COGNITION_UPDATED, handler)
            import os

            try:
                os.unlink(db_path)
            except Exception:
                pass


class EventBusTelemetryIntegrationTests(unittest.TestCase):
    """Testes de integração EventBus com SystemMonitor."""

    def test_sample_publishes_telemetry_event(self) -> None:
        """Testa que sample() publica evento TELEMETRY_SAMPLE."""
        received = []
        done = threading.Event()

        async def handler(payload):
            received.append(payload)
            done.set()

        event_bus.subscribe(Events.TELEMETRY_SAMPLE, handler)

        try:
            monitor = SystemMonitor()
            stats = monitor.sample()

            # Aguarda o handler ser chamado
            done.wait(timeout=1.0)

            # Verifica que evento foi publicado (se psutil disponível)
            if stats.available:
                self.assertEqual(len(received), 1)
                self.assertIn("cpu", received[0])
                self.assertIn("memory", received[0])
                self.assertIn("health", received[0])
        finally:
            event_bus.unsubscribe(Events.TELEMETRY_SAMPLE, handler)


class EventBusAgentEventEmitterTests(unittest.TestCase):
    """Testes de integração AgentEventEmitter com EventBus global."""

    def test_agent_event_emitter_forwards_to_global_bus(self) -> None:
        """Testa que AgentEventEmitter encaminha para EventBus global."""
        received = []

        async def handler(payload):
            received.append(payload)

        event_bus.subscribe("agent.event", handler)

        try:
            emitter = AgentEventEmitter()
            emitter.set_event_bus(event_bus)

            event = AgentEvent(kind="tool", text="executar_comando: ls")
            asyncio.run(emitter.emit(event))

            self.assertEqual(len(received), 1)
            self.assertEqual(received[0].kind, "tool")
            self.assertEqual(received[0].text, "executar_comando: ls")
        finally:
            event_bus.unsubscribe("agent.event", handler)

    def test_agent_event_emitter_sync_forwards(self) -> None:
        """Testa emit_sync encaminha para EventBus."""
        received = []
        done = threading.Event()

        async def handler(payload):
            received.append(payload)
            done.set()

        event_bus.subscribe("agent.event", handler)

        try:
            emitter = AgentEventEmitter()
            emitter.set_event_bus(event_bus)

            event = AgentEvent(kind="delta", text="Olá")
            emitter.emit_sync(event)

            # Aguarda o handler ser chamado
            done.wait(timeout=1.0)

            self.assertEqual(len(received), 1)
            self.assertEqual(received[0].kind, "delta")
        finally:
            event_bus.unsubscribe("agent.event", handler)


class EventBusFullIntegrationTests(unittest.TestCase):
    """Testes de integração completa via Container."""

    def _minimal_app_config(self) -> AppConfig:
        from pathlib import Path

        return AppConfig(
            database_path=Path("data/test.db"),
            default_provider="test",
            fallback_order=("test",),
            system_prompt="Test prompt",
            providers={
                "test": ProviderConfig(
                    name="test",
                    kind="openai",
                    model="test",
                    enabled=True,
                    base_url="http://localhost:1234",
                )
            },
            agent=AgentConfig(enabled=True),
        )

    def setUp(self) -> None:
        event_bus._subscribers.clear()

    def test_container_provides_event_bus_to_assistant(self) -> None:
        """Testa que Assistant recebe EventBus via Container."""
        from jarvis.assistant import JarvisAssistant
        from jarvis.core.application import create_application_container

        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant = JarvisAssistant(config, container=container)

        # Verifica que event_emitter está conectado ao global bus
        self.assertIsNotNone(assistant.event_emitter)
        self.assertIs(assistant.event_emitter._event_bus, event_bus)


if __name__ == "__main__":
    unittest.main()
