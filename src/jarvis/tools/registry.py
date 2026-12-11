from __future__ import annotations

"""Tool Registry — registro desacoplado com lazy loading e integração ao Core Container."""

from collections.abc import Callable
from typing import Any
from jarvis.config import AgentConfig
from jarvis.core.container import Container
from jarvis.tools.base import Tool
from jarvis.tools.context import ToolContext


ToolFactory = Callable[[AgentConfig, ToolContext], Tool]


class ToolRegistry:
    """
    Registry de ferramentas com suporte a lazy loading.

    Permite registrar factories de tools que são instanciadas sob demanda.
    Integra-se opcionalmente ao Core Container para resolução de dependências.
    """

    def __init__(self) -> None:
        self._factories: dict[str, ToolFactory] = {}
        self._categories: dict[str, set[str]] = {}
        self._default_category = "core"

    def register(
        self,
        name: str,
        factory: ToolFactory,
        *,
        category: str | None = None,
        enabled_when: Callable[[AgentConfig], bool] | None = None,
    ) -> None:
        """
        Registra uma factory de tool.

        Args:
            name: Nome único da tool (deve corresponder a tool.name)
            factory: Função que recebe (config, ctx) e retorna Tool
            category: Categoria para agrupamento (ex: "filesystem", "shell", "vision")
            enabled_when: Predicado opcional que determina se a tool está disponível
        """
        self._factories[name] = factory
        cat = category or self._default_category
        self._categories.setdefault(cat, set()).add(name)

        # Armaena metadados de ativação
        if enabled_when:
            self._enabled_predicates[name] = enabled_when

    def create(self, name: str, config: AgentConfig, ctx: ToolContext) -> Tool:
        """Instancia uma tool pelo nome (lazy loading)."""
        factory = self._factories.get(name)
        if factory is None:
            raise KeyError(f"Tool não registrada: {name}")
        return factory(config, ctx)

    def create_all(
        self,
        config: AgentConfig,
        ctx: ToolContext,
        *,
        categories: list[str] | None = None,
    ) -> list[Tool]:
        """
        Instancia todas as tools registradas (ou de categorias específicas).

        Usado para compatibilidade com build_tools() que retorna lista completa.
        """
        tools: list[Tool] = []

        if categories:
            # Filtra por categorias
            allowed_names = set()
            for cat in categories:
                allowed_names.update(self._categories.get(cat, set()))
            names_to_create = [n for n in self._factories if n in allowed_names]
        else:
            names_to_create = list(self._factories.keys())

        for name in names_to_create:
            # Verifica predicate de ativação
            predicate = self._enabled_predicates.get(name)
            if predicate and not predicate(config):
                continue
            tools.append(self.create(name, config, ctx))

        return tools

    def has(self, name: str) -> bool:
        """Verifica se uma tool está registrada."""
        return name in self._factories

    def names(self) -> list[str]:
        """Lista todos os nomes registrados."""
        return list(self._factories.keys())

    def categories(self) -> list[str]:
        """Lista todas as categorias."""
        return list(self._categories.keys())

    # Metadados internos
    _enabled_predicates: dict[str, Callable[[AgentConfig], bool]] = {}


# Instância global (tool registry padrão)
tool_registry = ToolRegistry()


def create_tool_registry() -> ToolRegistry:
    """Factory para criar ToolRegistry populado com tools embutidas.

    Útil para testes e integração com DI Container.
    """
    registry = ToolRegistry()
    _register_builtin_tools(registry)
    return registry


def register_tool_registry_in_container(
    container: Any,
    *,
    singleton: bool = True,
) -> None:
    """Registra o ToolRegistry no Container de DI.

    Args:
        container: Instância do Container (jarvis.core.container.Container)
        singleton: Se True, registra como singleton (padrão)
    """
    from jarvis.core.container import Container

    if not isinstance(container, Container):
        raise TypeError("container deve ser uma instância de jarvis.core.container.Container")

    def _registry_factory(c: Container) -> ToolRegistry:
        return create_tool_registry()

    container.register(ToolRegistry, _registry_factory, singleton=singleton)


def _register_builtin_tools(registry: ToolRegistry | None = None) -> None:
    """Registra as tools embutidas no registry.

    Args:
        registry: Registry alvo. Se None, usa o global `tool_registry`.
    """
    target = registry or tool_registry

    # Imports locais para evitar ciclos e carregamento eager
    from jarvis.tools.calc import Calculadora
    from jarvis.tools.agenda import (
        BuscarContato,
        ConsultarAgenda,
        SalvarCompromisso,
        SalvarContato,
    )
    from jarvis.tools.memory_recall import (
        ConsultarHistoricoConversas,
        ConsultarMemoriaLongoPrazo,
    )
    from jarvis.tools.system_control import (
        AbrirAplicativo,
        ControleConfiguracoesSistema,
        GerenciarJanelas,
    )
    from jarvis.tools.media_control import (
        AjustarVolume,
        ControleReproducao,
        TocarMusicaOuVideo,
    )
    from jarvis.tools.health import (
        BuscarCID,
        CalculadoraClinica,
        InteracoesMedicamentosas,
    )
    from jarvis.tools.filesystem_manager import (
        CompactarDescompactar,
        OrganizarPasta,
        PesquisarArquivosInteligente,
        RenomearArquivosLote,
    )
    from jarvis.tools.screen_reader import LerEAnalisarTela
    from jarvis.tools.code_interpreter import InterpretadorCodigo
    from jarvis.tools.code_assistant import (
        AnalisarRepositorio,
        DiagnosticarBug,
        EditarCodigoLocal,
        ExecutarTestesLocais,
    )

    # Tools sempre disponíveis (core)
    target.register("calculadora", lambda c, ctx: Calculadora(), category="core")
    target.register("consultar_agenda", lambda c, ctx: ConsultarAgenda(), category="core")
    target.register("salvar_compromisso", lambda c, ctx: SalvarCompromisso(), category="core")
    target.register("buscar_contato", lambda c, ctx: BuscarContato(), category="core")
    target.register("salvar_contato", lambda c, ctx: SalvarContato(), category="core")
    target.register(
        "consultar_historico_conversas",
        lambda c, ctx: ConsultarHistoricoConversas(),
        category="core",
    )
    target.register(
        "consultar_memoria_longo_prazo",
        lambda c, ctx: ConsultarMemoriaLongoPrazo(),
        category="core",
    )
    target.register("abrir_aplicativo", lambda c, ctx: AbrirAplicativo(), category="core")
    target.register("gerenciar_janelas", lambda c, ctx: GerenciarJanelas(), category="core")
    target.register(
        "controle_configuracoes_sistema",
        lambda c, ctx: ControleConfiguracoesSistema(),
        category="core",
    )
    target.register("controle_reproducao", lambda c, ctx: ControleReproducao(), category="core")
    target.register("ajustar_volume", lambda c, ctx: AjustarVolume(), category="core")
    target.register("tocar_musica_ou_video", lambda c, ctx: TocarMusicaOuVideo(), category="core")
    target.register(
        "interacoes_medicamentosas", lambda c, ctx: InteracoesMedicamentosas(), category="health"
    )
    target.register("buscar_cid", lambda c, ctx: BuscarCID(), category="health")
    target.register("calculadora_clinica", lambda c, ctx: CalculadoraClinica(), category="health")
    target.register("organizar_pasta", lambda c, ctx: OrganizarPasta(), category="filesystem")
    target.register(
        "pesquisar_arquivos_inteligente",
        lambda c, ctx: PesquisarArquivosInteligente(),
        category="filesystem",
    )
    target.register(
        "compactar_descompactar", lambda c, ctx: CompactarDescompactar(), category="filesystem"
    )
    target.register(
        "renomear_arquivos_lote", lambda c, ctx: RenomearArquivosLote(), category="filesystem"
    )
    target.register("ler_e_analisar_tela", lambda c, ctx: LerEAnalisarTela(), category="core")
    target.register("interpretador_codigo", lambda c, ctx: InterpretadorCodigo(), category="code")
    target.register("analisar_repositorio", lambda c, ctx: AnalisarRepositorio(), category="code")
    target.register("diagnosticar_bug", lambda c, ctx: DiagnosticarBug(), category="code")
    target.register("editar_codigo_local", lambda c, ctx: EditarCodigoLocal(), category="code")
    target.register(
        "executar_testes_locais", lambda c, ctx: ExecutarTestesLocais(), category="code"
    )

    # Tools condicionais (filesystem_read)
    from jarvis.tools.filesystem import (
        ListarPasta,
        LerArquivo,
        BuscarArquivos,
        ProcurarTexto,
        AbrirPasta,
    )

    target.register(
        "listar_pasta",
        lambda c, ctx: ListarPasta(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_read,
    )
    target.register(
        "ler_arquivo",
        lambda c, ctx: LerArquivo(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_read,
    )
    target.register(
        "buscar_arquivos",
        lambda c, ctx: BuscarArquivos(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_read,
    )
    target.register(
        "procurar_texto",
        lambda c, ctx: ProcurarTexto(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_read,
    )
    target.register(
        "abrir_pasta",
        lambda c, ctx: AbrirPasta(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_read,
    )

    # Tools condicionais (filesystem_write)
    from jarvis.tools.filesystem import (
        EscreverArquivo,
        AnexarArquivo,
        CriarPasta,
        Mover,
        Apagar,
    )

    target.register(
        "escrever_arquivo",
        lambda c, ctx: EscreverArquivo(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_write,
    )
    target.register(
        "anexar_arquivo",
        lambda c, ctx: AnexarArquivo(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_write,
    )
    target.register(
        "criar_pasta",
        lambda c, ctx: CriarPasta(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_write,
    )
    target.register(
        "mover",
        lambda c, ctx: Mover(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_write,
    )
    target.register(
        "apagar",
        lambda c, ctx: Apagar(),
        category="filesystem",
        enabled_when=lambda cfg: cfg.filesystem_write,
    )

    # Tools condicionais (shell)
    from jarvis.tools.shell import ExecutarComando
    from jarvis.tools.netsec_tools import InspecaoLocal, ReconRede

    target.register(
        "executar_comando",
        lambda c, ctx: ExecutarComando(),
        category="shell",
        enabled_when=lambda cfg: cfg.shell,
    )
    target.register(
        "recon_rede",
        lambda c, ctx: ReconRede(),
        category="netsec",
        enabled_when=lambda cfg: cfg.shell,
    )
    target.register(
        "inspecao_local",
        lambda c, ctx: InspecaoLocal(),
        category="netsec",
        enabled_when=lambda cfg: cfg.shell,
    )

    # Tools condicionais (browser)
    from jarvis.tools.browser import (
        AbrirSite,
        PesquisarWeb,
        GerenciarGuiasNavegador,
    )
    from jarvis.tools.web import BuscarNaWeb, LerPaginaWeb

    target.register(
        "abrir_site",
        lambda c, ctx: AbrirSite(),
        category="browser",
        enabled_when=lambda cfg: cfg.browser,
    )
    target.register(
        "pesquisar_web",
        lambda c, ctx: PesquisarWeb(),
        category="browser",
        enabled_when=lambda cfg: cfg.browser,
    )
    target.register(
        "gerenciar_guias_navegador",
        lambda c, ctx: GerenciarGuiasNavegador(),
        category="browser",
        enabled_when=lambda cfg: cfg.browser,
    )
    target.register(
        "buscar_na_web",
        lambda c, ctx: BuscarNaWeb(),
        category="browser",
        enabled_when=lambda cfg: cfg.browser,
    )
    target.register(
        "ler_pagina_web",
        lambda c, ctx: LerPaginaWeb(),
        category="browser",
        enabled_when=lambda cfg: cfg.browser,
    )

    # Tools condicionais (ssh)
    from jarvis.tools.ssh_tool import ExecutarNoServidor, ListarServidores

    target.register(
        "listar_servidores",
        lambda c, ctx: ListarServidores(),
        category="ssh",
        enabled_when=lambda cfg: getattr(cfg, "ssh", False) or cfg.shell,
    )
    target.register(
        "executar_no_servidor",
        lambda c, ctx: ExecutarNoServidor(),
        category="ssh",
        enabled_when=lambda cfg: getattr(cfg, "ssh", False),
    )

    # Tools condicionais (vision)
    from jarvis.tools.vision import TirarPrint, VerPelaWebcam

    target.register(
        "ver_pela_webcam",
        lambda c, ctx: VerPelaWebcam(),
        category="vision",
        enabled_when=lambda cfg: True,  # Controlado por vision_enabled no build_tools
    )
    target.register(
        "tirar_print",
        lambda c, ctx: TirarPrint(),
        category="vision",
        enabled_when=lambda cfg: True,  # Controlado por vision_enabled no build_tools
    )


# Registra tools embutidas na importação do módulo
_register_builtin_tools()


def build_tools(config: AgentConfig, *, vision_enabled: bool = False) -> list[Tool]:
    """
    Constrói a lista de ferramentas conforme as permissões ligadas.

    Mantém compatibilidade total com a API anterior.
    Agora usa ToolRegistry com lazy loading interno.
    """
    from jarvis.tools.context import ToolContext

    # Cria contexto temporário para instanciar tools
    # (o contexto real será passado na execução)
    async def _auto_deny(_message: str) -> bool:
        return False

    ctx = ToolContext(config=config, confirm=_auto_deny)

    # Categorias base sempre incluídas
    categories = ["core", "health", "filesystem", "code", "netsec"]

    # Adiciona categorias condicionais
    if vision_enabled:
        categories.append("vision")
    if config.shell:
        categories.extend(["shell", "netsec"])
    if config.browser:
        categories.append("browser")
    if getattr(config, "ssh", False) or config.shell:
        categories.append("ssh")

    return tool_registry.create_all(config, ctx, categories=categories)
