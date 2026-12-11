from __future__ import annotations

"""Application Container — Bootstrap centralizado do Container DI com todos os serviços core.

Este módulo fornece a factory `create_application_container()` que configura
o Container com todos os serviços padrão da aplicação, seguindo o padrão
já estabelecido nos módulos core (events, tools, router).

Também fornece a classe `Application` para gerenciamento de ciclo de vida
(inicialização, execução, shutdown, health checks).
"""

import signal
from pathlib import Path
from typing import Any, TYPE_CHECKING

from jarvis.core.container import Container
from jarvis.database import Database
from jarvis.cognition import CognitiveEngine
from jarvis.mcp import MCPManager
from jarvis.providers.registry import ProviderRegistry
from jarvis.core.events import EventBus
from jarvis.core.sandbox import SandboxExecutor, create_sandbox_executor

if TYPE_CHECKING:
    from jarvis.config import AppConfig


def create_application_container(config: AppConfig) -> Container:
    """
    Cria e configura um Container DI com todos os serviços core da aplicação.

    Registra como singletons:
    - Database (instância única, inicializada assincronamente)
    - EventBus (instância global existente)
    - ProviderRegistry (instância global existente)
    - ModelRouter (factory que cria provedores baseados no config)
    - ToolRegistry (factory que popula com tools embutidas)
    - CognitiveEngine (depende de Database)
    - MCPManager (depende de Database)

    Serviços core (Database, CognitiveEngine, MCPManager, EventBus) são
    registrados como protegidos contra override em child containers,
    garantindo identidade compartilhada em toda a hierarquia.

    Args:
        config: Configuração da aplicação (AppConfig)

    Returns:
        Container configurado e pronto para uso
    """
    from jarvis.core.events import register_event_bus_in_container
    from jarvis.providers.registry import provider_registry
    from jarvis.tools.registry import register_tool_registry_in_container
    from jarvis.router import register_router_in_container

    container = Container()

    # Registra serviços core como protegidos contra override em child containers.
    # Estes serviços devem manter identidade única compartilhada:
    # - Database: recurso físico único (arquivo SQLite + WAL)
    # - CognitiveEngine: estado cognitivo compartilhado
    # - MCPManager: gerenciamento de conexões MCP
    # - EventBus: barramento de eventos global
    Container.register_core_service(Database)
    Container.register_core_service(CognitiveEngine)
    Container.register_core_service(MCPManager)
    Container.register_core_service(EventBus)

    # 1. Database — registra factory que cria e inicializa assincronamente
    def _database_factory(c: Container) -> Database:
        db = Database(config.database_path)
        # Nota: initialize_async() deve ser chamado pelo consumidor (ex: Assistant.initialize())
        return db

    container.register(Database, _database_factory, singleton=True)

    # 2. EventBus — reutiliza instância global singleton existente
    register_event_bus_in_container(container, singleton=True)

    # 3. ProviderRegistry — reutiliza instância global singleton existente
    def _provider_registry_factory(c: Container) -> ProviderRegistry:
        return provider_registry

    container.register(ProviderRegistry, _provider_registry_factory, singleton=True)

    # 4. ModelRouter — usa factory existente que aceita providers opcionais para testes
    register_router_in_container(container, config, singleton=True)

    # 5. ToolRegistry — usa factory existente que popula com tools embutidas
    register_tool_registry_in_container(container, singleton=True)

    # 6. SandboxExecutor — usa factory que cria com capabilities padrão
    def _sandbox_executor_factory(c: Container) -> SandboxExecutor:
        # Obtém trusted_paths da config
        trusted_paths = getattr(config, "sandbox", None)
        trusted_dirs = None
        if trusted_paths and hasattr(trusted_paths, "trusted_paths"):
            from pathlib import Path

            trusted_dirs = [
                Path(p).expanduser().resolve()
                for p in trusted_paths.trusted_paths
                if str(p).strip()
            ]
        return create_sandbox_executor(trusted_dirs=trusted_dirs)

    container.register(SandboxExecutor, _sandbox_executor_factory, singleton=True)

    # Registra SandboxExecutor como serviço core protegido contra override
    Container.register_core_service(SandboxExecutor)

    # 7. CognitiveEngine — depende de Database resolvido do container
    # EventBus é opcional (usa global como fallback se não registrado)
    def _cognitive_engine_factory(c: Container) -> CognitiveEngine:
        db = c.resolve(Database)
        event_bus = None
        try:
            event_bus = c.resolve(EventBus)
        except KeyError:
            pass
        return CognitiveEngine(db, event_bus=event_bus)

    container.register(CognitiveEngine, _cognitive_engine_factory, singleton=True)

    # 8. MCPManager — depende de Database resolvido do container
    def _mcp_manager_factory(c: Container) -> MCPManager:
        db = c.resolve(Database)
        return MCPManager(db)

    container.register(MCPManager, _mcp_manager_factory, singleton=True)

    return container


# =============================================================================
# Funções de registro individuais (para uso granular ou testes)
# =============================================================================


def register_database_in_container(
    container: Any,
    config: AppConfig,
    *,
    singleton: bool = True,
) -> None:
    """Registra o Database no Container de DI.

    Args:
        container: Instância do Container (jarvis.core.container.Container)
        config: Configuração da aplicação
        singleton: Se True, registra como singleton (padrão)
    """
    if not isinstance(container, Container):
        raise TypeError("container deve ser uma instância de jarvis.core.container.Container")

    def _database_factory(c: Container) -> Database:
        db = Database(config.database_path)
        return db

    container.register(Database, _database_factory, singleton=singleton)


def register_cognitive_engine_in_container(
    container: Any,
    *,
    singleton: bool = True,
) -> None:
    """Registra o CognitiveEngine no Container de DI.

    Requer que Database já esteja registrado no container (ou no pai).
    EventBus é opcional - se não estiver registrado, usa o global event_bus.

    Args:
        container: Instância do Container (jarvis.core.container.Container)
        singleton: Se True, registra como singleton (padrão)
    """
    if not isinstance(container, Container):
        raise TypeError("container deve ser uma instância de jarvis.core.container.Container")

    def _cognitive_engine_factory(c: Container) -> CognitiveEngine:
        db = c.resolve(Database)
        # EventBus é opcional - usa global como fallback
        event_bus = None
        try:
            event_bus = c.resolve(EventBus)
        except KeyError:
            pass
        return CognitiveEngine(db, event_bus=event_bus)

    container.register(CognitiveEngine, _cognitive_engine_factory, singleton=singleton)


def register_mcp_manager_in_container(
    container: Any,
    *,
    singleton: bool = True,
) -> None:
    """Registra o MCPManager no Container de DI.

    Requer que Database já esteja registrado no container (ou no pai).

    Args:
        container: Instância do Container (jarvis.core.container.Container)
        singleton: Se True, registra como singleton (padrão)
    """
    if not isinstance(container, Container):
        raise TypeError("container deve ser uma instância de jarvis.core.container.Container")

    def _mcp_manager_factory(c: Container) -> MCPManager:
        db = c.resolve(Database)
        return MCPManager(db)

    container.register(MCPManager, _mcp_manager_factory, singleton=singleton)


def register_sandbox_executor_in_container(
    container: Any,
    *,
    singleton: bool = True,
    trusted_dirs: list[Path] | None = None,
) -> None:
    """Registra o SandboxExecutor no Container de DI.

    Args:
        container: Instância do Container (jarvis.core.container.Container)
        singleton: Se True, registra como singleton (padrão)
        trusted_dirs: Lista opcional de diretórios confiáveis para validação de executáveis.
    """
    if not isinstance(container, Container):
        raise TypeError("container deve ser uma instância de jarvis.core.container.Container")

    def _sandbox_executor_factory(c: Container) -> SandboxExecutor:
        return create_sandbox_executor(trusted_dirs=trusted_dirs)

    container.register(SandboxExecutor, _sandbox_executor_factory, singleton=singleton)
    Container.register_core_service(SandboxExecutor)


__all__ = [
    "create_application_container",
    "register_database_in_container",
    "register_cognitive_engine_in_container",
    "register_mcp_manager_in_container",
    "register_sandbox_executor_in_container",
    "Application",
]


class Application:
    """
    Gerenciador de ciclo de vida da aplicação JARVIS.

    Encapsula o Container DI e fornece métodos para:
    - initialize(): Cria container, inicializa serviços assíncronos, emite eventos
    - run(): Loop principal (placeholder para CLI REPL ou Qt event loop)
    - shutdown(): Emite eventos, fecha serviços em ordem reversa, limpa container
    - health_check(): Verifica saúde dos serviços via container
    """

    def __init__(self, config: AppConfig, container: Container | None = None) -> None:
        self.config = config
        self.container = container
        self._shutdown_emitted = False
        self._signal_handler_installed = False

    async def initialize(self) -> None:
        """
        Inicializa a aplicação.

        Passos:
        1. Cria container via create_application_container() (se não fornecido)
        2. Inicializa Database (async) e sincroniza providers
        3. Inicializa MCPManager (se tiver initialize_async)
        4. Emite evento application.initialized
        5. Registra handlers de sinal (SIGINT, SIGTERM)
        """
        # 1. Cria container (apenas se não foi fornecido)
        if self.container is None:
            self.container = create_application_container(self.config)

        # 2. Inicializa Database (async)
        db = self.container.resolve(Database)
        await db.initialize_async()
        await db.sync_providers_async(self.config.providers)

        # 3. Inicializa MCPManager (se tiver initialize_async)
        mcp = self.container.resolve(MCPManager)
        if hasattr(mcp, "initialize_async"):
            await mcp.initialize_async()

        # 4. Emite evento application.initialized
        bus = self.container.resolve(EventBus)
        bus.publish_threadsafe("application.initialized", {"version": "2.0"})

        # 5. Registra handlers de sinal para shutdown gracioso
        self._install_signal_handlers()

    def _install_signal_handlers(self) -> None:
        """Instala handlers para SIGINT e SIGTERM."""
        if self._signal_handler_installed:
            return

        def signal_handler(signum: int, frame: Any) -> None:
            # Agenda shutdown assíncrono no event loop
            import asyncio

            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.shutdown())
            except RuntimeError:
                # Sem event loop rodando - ignora
                pass

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        self._signal_handler_installed = True

    async def run(self) -> None:
        """
        Loop principal da aplicação.

        Placeholder para:
        - CLI: REPL de chat
        - GUI: Qt event loop (QApplication.exec())

        Subclasses ou consumidores devem implementar o loop real.
        """
        # Placeholder - o consumidor implementa o loop real
        pass

    async def shutdown(self) -> None:
        """
        Finaliza a aplicação graciosamente.

        Passos:
        1. Emite evento application.shutdown (apenas uma vez)
        2. Fecha serviços em ordem reversa de inicialização
        3. Chama container.shutdown()
        4. Limpa referência ao container
        """
        if not self.container:
            return

        # 1. Emite evento application.shutdown (idempotente)
        if not self._shutdown_emitted:
            bus = self.container.resolve(EventBus)
            bus.publish_threadsafe("application.shutdown", {})
            self._shutdown_emitted = True

        # 2. Fecha serviços em ordem reversa
        # Ordem: MCPManager, CognitiveEngine, Database, EventBus
        # Nota: container.shutdown() já chama shutdown/close nos singletons
        # em ordem reversa de registro, que corresponde à ordem de init

        # 3. Chama container.shutdown()
        self.container.shutdown()

        # 4. Limpa referência
        self.container = None

    def health_check(self) -> dict[str, bool]:
        """
        Verifica saúde da aplicação.

        Returns:
            Dict com status dos serviços. Se container não inicializado,
            retorna {"container": False}.
        """
        if not self.container:
            return {"container": False}

        # Delega para container.health_check() mas converte keys para str
        container_health = self.container.health_check()
        return {k.__name__: v for k, v in container_health.items()}
