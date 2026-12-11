"""Testes de integração DI para ToolRegistry."""

import unittest
from jarvis.config import AgentConfig, AppConfig
from jarvis.core.container import Container
from jarvis.core.application import create_application_container
from jarvis.tools.registry import (
    ToolRegistry,
    tool_registry,
    create_tool_registry,
    register_tool_registry_in_container,
    build_tools,
)
from jarvis.assistant import JarvisAssistant


class ToolRegistryDIFactoryTests(unittest.TestCase):
    """Testes da factory create_tool_registry()."""

    def test_create_tool_registry_returns_populated_registry(self) -> None:
        registry = create_tool_registry()
        self.assertIsInstance(registry, ToolRegistry)
        # Verifica que tools essenciais estão registradas
        self.assertIn("calculadora", registry.names())
        self.assertIn("consultar_agenda", registry.names())
        self.assertIn("ler_arquivo", registry.names())
        self.assertIn("escrever_arquivo", registry.names())

    def test_create_tool_registry_creates_new_instance_each_call(self) -> None:
        r1 = create_tool_registry()
        r2 = create_tool_registry()
        self.assertIsNot(r1, r2)
        # Ambos devem ter as mesmas tools
        self.assertEqual(set(r1.names()), set(r2.names()))

    def test_create_tool_registry_independent_from_global(self) -> None:
        registry = create_tool_registry()
        self.assertIsNot(registry, tool_registry)
        # Modificar o registry criado não afeta o global
        registry.register("test_tool", lambda c, ctx: None, category="test")
        self.assertIn("test_tool", registry.names())
        self.assertNotIn("test_tool", tool_registry.names())


class ToolRegistryDIRegistrationTests(unittest.TestCase):
    """Testes do registro no Container."""

    def test_register_tool_registry_in_container(self) -> None:
        container = Container()
        register_tool_registry_in_container(container)
        resolved = container.resolve(ToolRegistry)
        self.assertIsInstance(resolved, ToolRegistry)
        self.assertIn("calculadora", resolved.names())

    def test_register_tool_registry_singleton_behavior(self) -> None:
        container = Container()
        register_tool_registry_in_container(container, singleton=True)
        r1 = container.resolve(ToolRegistry)
        r2 = container.resolve(ToolRegistry)
        self.assertIs(r1, r2)

    def test_register_tool_registry_non_singleton(self) -> None:
        container = Container()
        register_tool_registry_in_container(container, singleton=False)
        r1 = container.resolve(ToolRegistry)
        r2 = container.resolve(ToolRegistry)
        self.assertIsNot(r1, r2)

    def test_register_tool_registry_raises_on_wrong_type(self) -> None:
        class FakeContainer:
            pass

        with self.assertRaises(TypeError):
            register_tool_registry_in_container(FakeContainer())

    def test_child_container_inherits_registry(self) -> None:
        parent = Container()
        register_tool_registry_in_container(parent)
        child = parent.create_child()
        resolved = child.resolve(ToolRegistry)
        self.assertIsInstance(resolved, ToolRegistry)
        self.assertIn("calculadora", resolved.names())

    def test_child_container_can_override_registry(self) -> None:
        parent = Container()
        register_tool_registry_in_container(parent)
        child = parent.create_child()

        # Override no child
        custom_registry = ToolRegistry()
        custom_registry.register("custom", lambda c, ctx: None, category="test")
        child.register_instance(ToolRegistry, custom_registry)

        resolved = child.resolve(ToolRegistry)
        self.assertIs(resolved, custom_registry)
        self.assertIn("custom", resolved.names())
        self.assertNotIn("custom", parent.resolve(ToolRegistry).names())


class ToolRegistryDIResolutionPriorityTests(unittest.TestCase):
    """Testes de prioridade de resolução no JarvisAssistant (nova API)."""

    def _minimal_app_config(self) -> AppConfig:
        from jarvis.config import ProviderConfig
        from pathlib import Path

        return AppConfig(
            database_path=Path("data/jarvis.db"),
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

    def test_container_resolution_when_no_explicit(self) -> None:
        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant = JarvisAssistant(config, container=container)
        resolved = container.resolve(ToolRegistry)
        self.assertIs(assistant._tool_registry, resolved)

    def test_global_fallback_when_no_container_no_explicit(self) -> None:
        assistant = JarvisAssistant(config=self._minimal_app_config())
        self.assertIs(assistant._tool_registry, tool_registry)

    def test_global_fallback_when_container_has_no_registry(self) -> None:
        """Testa que sem container, usa tool_registry global."""
        config = self._minimal_app_config()
        assistant = JarvisAssistant(config)  # Sem container
        self.assertIs(assistant._tool_registry, tool_registry)


class ToolRegistryDICreationTests(unittest.TestCase):
    """Testes de criação de tools via registry resolvido."""

    def _minimal_app_config(self) -> AppConfig:
        from jarvis.config import ProviderConfig
        from pathlib import Path

        return AppConfig(
            database_path=Path("data/jarvis.db"),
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
            agent=AgentConfig(enabled=True, filesystem_read=True),
        )

    def test_create_all_works_on_container_resolved_registry(self) -> None:
        container = Container()
        register_tool_registry_in_container(container)
        registry = container.resolve(ToolRegistry)

        config = AgentConfig(enabled=True, filesystem_read=True)
        from jarvis.tools.context import ToolContext

        async def _auto_deny(_msg: str) -> bool:
            return False

        ctx = ToolContext(config=config, confirm=_auto_deny)
        tools = registry.create_all(config, ctx, categories=["core", "filesystem"])
        tool_names = {t.name for t in tools}
        self.assertIn("calculadora", tool_names)
        self.assertIn("ler_arquivo", tool_names)
        self.assertNotIn("escrever_arquivo", tool_names)

    def test_jarvis_assistant_uses_resolved_registry(self) -> None:
        config = self._minimal_app_config()
        container = create_application_container(config)

        assistant = JarvisAssistant(config, container=container)

        # Verifica que o registry resolvido funciona
        from jarvis.tools.context import ToolContext

        async def _auto_deny(_msg: str) -> bool:
            return False

        ctx = ToolContext(config=assistant.config.agent, confirm=_auto_deny)
        tools = assistant._tool_registry.create_all(
            assistant.config.agent,
            ctx,
            categories=["core", "filesystem"],
        )
        tool_names = {t.name for t in tools}
        self.assertIn("calculadora", tool_names)
        self.assertIn("ler_arquivo", tool_names)


class BuildToolsCompatibilityTests(unittest.TestCase):
    """Testes de compatibilidade da função build_tools() (não alterada)."""

    def test_build_tools_still_works(self) -> None:
        tools = build_tools(AgentConfig(enabled=True, filesystem_read=True))
        tool_names = {t.name for t in tools}
        self.assertIn("calculadora", tool_names)
        self.assertIn("ler_arquivo", tool_names)
        self.assertNotIn("escrever_arquivo", tool_names)

    def test_build_tools_with_all_permissions(self) -> None:
        tools = build_tools(
            AgentConfig(
                enabled=True,
                filesystem_read=True,
                filesystem_write=True,
                shell=True,
                browser=True,
            )
        )
        tool_names = {t.name for t in tools}
        self.assertIn("escrever_arquivo", tool_names)
        self.assertIn("executar_comando", tool_names)
        self.assertIn("abrir_site", tool_names)
        self.assertIn("pesquisar_web", tool_names)


if __name__ == "__main__":
    unittest.main()
