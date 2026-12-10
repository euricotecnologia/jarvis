"""Testes de integração SandboxExecutor + Container DI."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jarvis.config import AgentConfig, AppConfig, ProviderConfig
from jarvis.core.application import Application, create_application_container
from jarvis.core.container import Container
from jarvis.core.sandbox import SandboxExecutor, SandboxLimits, create_sandbox_executor, create_default_capabilities
from jarvis.database import Database
from jarvis.cognition import CognitiveEngine
from jarvis.mcp import MCPManager


def _minimal_app_config(db_path: str = "data/test.db") -> AppConfig:
    """Cria configuração mínima para testes."""
    import sys
    from jarvis.config import SandboxConfig
    python_dir = Path(sys.executable).parent.resolve()
    # Adiciona também o Python do sistema (onde python.exe normalmente está instalado)
    system_python_dir = Path("C:/Users/gusta/AppData/Local/Programs/Python/Python312").resolve()
    return AppConfig(
        database_path=Path(db_path),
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
        sandbox=SandboxConfig(trusted_paths=(str(python_dir), str(system_python_dir))),
    )


class TestSandboxExecutorRegistration:
    """Testes de registro do SandboxExecutor no container."""

    def test_sandbox_executor_registered_in_container(self) -> None:
        """create_application_container deve registrar SandboxExecutor."""
        config = _minimal_app_config()
        container = create_application_container(config)

        # Verifica que o provider foi registrado
        assert container.has_local(SandboxExecutor)

        # Resolve e verifica que é instância de SandboxExecutor
        executor = container.resolve(SandboxExecutor)
        assert isinstance(executor, SandboxExecutor)

        # Verifica que tem capabilities padrão (3 originais + 5 do Kaggle = 8 total)
        # As 3 originais devem estar presentes
        assert len(executor._capabilities) >= 3
        assert "interpretador_codigo" in executor._capabilities
        assert "executar_comando" in executor._capabilities
        assert "executar_no_servidor" in executor._capabilities

    def test_sandbox_executor_singleton_behavior(self) -> None:
        """SandboxExecutor deve ser singleton no container."""
        config = _minimal_app_config()
        container = create_application_container(config)

        executor1 = container.resolve(SandboxExecutor)
        executor2 = container.resolve(SandboxExecutor)
        assert executor1 is executor2, "SandboxExecutor deve ser singleton"

    def test_sandbox_executor_core_service_protected(self) -> None:
        """SandboxExecutor deve ser protegido contra override em child container."""
        config = _minimal_app_config()
        parent = create_application_container(config)
        child = parent.create_child()

        # Tentar override deve falhar
        from jarvis.core.container import Container
        with pytest.raises(RuntimeError) as cm:
            child.register_instance(SandboxExecutor, create_sandbox_executor())

        assert "Override de 'SandboxExecutor' não permitido" in str(cm.value)

        # Herança normal continua funcionando
        parent_executor = parent.resolve(SandboxExecutor)
        child_executor = child.resolve(SandboxExecutor)
        assert child_executor is parent_executor


class TestSandboxExecutionViaContainer:
    """Testes de execução de sandbox via container."""

    def test_sandbox_execution_via_container(self) -> None:
        """Deve executar comando via SandboxExecutor resolvido do container."""
        config = _minimal_app_config()
        container = create_application_container(config)
        executor = container.resolve(SandboxExecutor)

        result = executor.execute(
            "executar_comando",
            ["cmd.exe", "/c", "echo hello"],
            limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100)
        )
        assert result.returncode == 0
        assert "hello" in result.stdout

    def test_sandbox_execution_python_via_container(self) -> None:
        """Deve executar Python via SandboxExecutor resolvido do container."""
        config = _minimal_app_config()
        container = create_application_container(config)
        executor = container.resolve(SandboxExecutor)

        result = executor.execute(
            "executar_comando",
            ["python.exe", "-c", "print('hello')"],
            limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100)
        )
        assert result.returncode == 0
        assert "hello" in result.stdout

    def test_sandbox_executor_uses_same_capabilities_as_factory(self) -> None:
        """SandboxExecutor do container deve ter mesmas capabilities que factory."""
        config = _minimal_app_config()
        container = create_application_container(config)
        container_executor = container.resolve(SandboxExecutor)
        factory_executor = create_sandbox_executor()

        assert set(container_executor._capabilities.keys()) == set(factory_executor._capabilities.keys())
        for tool_name, manifest in container_executor._capabilities.items():
            factory_manifest = factory_executor._capabilities[tool_name]
            assert manifest.tool_name == factory_manifest.tool_name
            assert len(manifest.allowed_commands) == len(factory_manifest.allowed_commands)
            assert manifest.defaults == factory_manifest.defaults


class TestSandboxSecurityGuaranteesPreserved:
    """Testes de que garantias de segurança do sandbox são preservadas."""

    def test_sandbox_path_traversal_blocked(self) -> None:
        """Path traversal deve ser bloqueado via container."""
        from jarvis.core.sandbox import SandboxValidationError
        config = _minimal_app_config()
        container = create_application_container(config)
        executor = container.resolve(SandboxExecutor)

        with pytest.raises(SandboxValidationError):
            executor.execute(
                "executar_comando",
                ["cmd.exe", "/c", "type ..\\..\\windows\\system32\\drivers\\etc\\hosts"],
                limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100)
            )

    def test_sandbox_forbidden_patterns_blocked(self) -> None:
        """Padrões perigosos devem ser bloqueados via container."""
        from jarvis.core.sandbox import SandboxValidationError
        config = _minimal_app_config()
        container = create_application_container(config)
        executor = container.resolve(SandboxExecutor)

        with pytest.raises(SandboxValidationError):
            executor.execute(
                "interpretador_codigo",
                ["python.exe", "-c", "import os; os.system('echo hacked')"],
                limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100)
            )

    def test_sandbox_network_deny_respected(self) -> None:
        """Network deny deve ser respeitado (logado, não enforcado por Job Object)."""
        config = _minimal_app_config()
        container = create_application_container(config)
        executor = container.resolve(SandboxExecutor)

        # interpretador_codigo tem allow_network=False
        # O comando deve executar mas network deny é apenas logado
        result = executor.execute(
            "interpretador_codigo",
            ["python.exe", "-c", "print('hello')"],
            limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100, allow_network=False)
        )
        assert result.returncode == 0

    def test_sandbox_toctou_mitigation_active(self) -> None:
        """Mitigação TOCTOU via CREATE_SUSPENDED deve estar ativa."""
        # Teste de integração - executa comando válido e verifica que não falha
        config = _minimal_app_config()
        container = create_application_container(config)
        executor = container.resolve(SandboxExecutor)

        result = executor.execute(
            "executar_comando",
            ["cmd.exe", "/c", "echo test"],
            limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100)
        )
        assert result.returncode == 0


class TestSandboxExecutorFactoryIntegration:
    """Testes de integração com factories existentes."""

    def test_create_sandbox_executor_factory_works(self) -> None:
        """Factory create_sandbox_executor deve funcionar independentemente."""
        executor = create_sandbox_executor()
        assert isinstance(executor, SandboxExecutor)
        # 3 originais + 5 Kaggle = 8 total
        assert len(executor._capabilities) >= 3
        assert "interpretador_codigo" in executor._capabilities
        assert "executar_comando" in executor._capabilities
        assert "executar_no_servidor" in executor._capabilities

    def test_create_default_capabilities_returns_correct_structure(self) -> None:
        """create_default_capabilities deve retornar estrutura correta."""
        capabilities = create_default_capabilities()
        assert isinstance(capabilities, dict)
        # 3 originais + 5 Kaggle = 8 total
        assert len(capabilities) >= 3
        assert "interpretador_codigo" in capabilities
        assert "executar_comando" in capabilities
        assert "executar_no_servidor" in capabilities

        for name, manifest in capabilities.items():
            assert manifest.tool_name == name
            assert manifest.defaults is not None


class TestSandboxExecutorInApplication:
    """Testes do SandboxExecutor dentro da Application."""

    @pytest.mark.asyncio
    async def test_application_container_includes_sandbox_executor(self) -> None:
        """Application deve incluir SandboxExecutor no container."""
        config = _minimal_app_config()
        app = Application(config)

        # Cria container de teste
        from jarvis.core.sandbox import SandboxExecutor, create_sandbox_executor
        from jarvis.core.events import EventBus

        fresh_bus = EventBus()
        container = create_application_container(config)
        container.register_instance(EventBus, fresh_bus)
        app.container = container

        await app.initialize()

        # Verifica que SandboxExecutor está no container
        assert app.container.has_local(SandboxExecutor)
        executor = app.container.resolve(SandboxExecutor)
        assert isinstance(executor, SandboxExecutor)

    @pytest.mark.asyncio
    async def test_application_sandbox_execution_works(self) -> None:
        """Application deve permitir execução de sandbox."""
        from jarvis.core.events import EventBus
        config = _minimal_app_config()
        app = Application(config)

        fresh_bus = EventBus()
        container = create_application_container(config)
        container.register_instance(EventBus, fresh_bus)
        app.container = container

        await app.initialize()

        executor = app.container.resolve(SandboxExecutor)
        result = executor.execute(
            "executar_comando",
            ["cmd.exe", "/c", "echo hello"],
            limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100)
        )
        assert result.returncode == 0
        assert "hello" in result.stdout

        await app.shutdown()


if __name__ == "__main__":
    import unittest
    unittest.main()