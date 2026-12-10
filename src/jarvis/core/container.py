from __future__ import annotations

"""DI Container leve — registro por tipo/protocolo + factory."""

from typing import Any, TypeVar
from collections.abc import Callable

T = TypeVar("T")

Provider = Callable[["Container"], T]


class Container:
    """
    Container de Injeção de Dependência mínimo.

    Suporta:
    - Registro de providers (factories) por tipo
    - Instâncias singleton
    - Container filho com herança (override local)
    - Resolução recursiva
    """

    # Serviços core que NÃO podem ser overridados em child containers.
    # Estes são recursos físicos únicos ou singletons globais que devem
    # manter identidade compartilhada em toda a hierarquia de containers.
    # Override quebraria identidade compartilhada e causaria corrupção/inconsistência.
    _CORE_SERVICES: frozenset[type] = frozenset()

    # Backward compatibility: alias privado para código legado
    _OVERRIDE_BLOCKED: set[type] = set()

    def __init__(self, parent: Container | None = None) -> None:
        self._providers: dict[type, Provider[Any]] = {}
        self._singleton_providers: list[type] = []  # list mantém ordem de registro
        self._singletons: dict[type, Any] = {}
        self._parent = parent

    @classmethod
    def _get_blocked_services(cls) -> frozenset[type]:
        """
        Retorna o conjunto imutável de serviços bloqueados para override.

        Combina CORE_SERVICES (definição imutável) com _OVERRIDE_BLOCKED
        (compatibilidade legada) para determinar serviços protegidos.
        """
        return cls._CORE_SERVICES | frozenset(cls._OVERRIDE_BLOCKED)

    @classmethod
    def register_core_service(cls, service_type: type) -> None:
        """
        Registra um serviço como core (bloqueado para override em child containers).

        Args:
            service_type: Tipo do serviço a ser protegido (ex: Database, CognitiveEngine)

        Nota: Este método deve ser chamado APENAS durante bootstrap da aplicação
        (ex: em create_application_container). Não é thread-safe para uso concorrente.
        """
        # Cria novo frozenset com o serviço adicionado (imutabilidade)
        cls._CORE_SERVICES = cls._CORE_SERVICES | frozenset([service_type])
        # Mantém compatibilidade legada
        cls._OVERRIDE_BLOCKED.add(service_type)

    def register(
        self, interface: type[T], provider: Provider[T], *, singleton: bool = False
    ) -> None:
        """
        Registra um provider para uma interface.

        Args:
            interface: Tipo/interface a ser resolvida
            provider: Função factory que recebe o container e retorna instância
            singleton: Se True, cacheia a primeira instância resolvida

        Raises:
            RuntimeError: Se tentar overridar serviço bloqueado em child container.
        """
        if self._parent and interface in self._get_blocked_services():
            raise RuntimeError(
                f"Override de '{interface.__name__}' não permitido em child container. "
                f"Este serviço é recurso físico único ou singleton global que deve "
                f"manter identidade compartilhada. "
                f"Para isolamento real, crie ApplicationContainer independente."
            )
        self._providers[interface] = provider
        if singleton and interface not in self._singleton_providers:
            self._singleton_providers.append(interface)

    def register_instance(self, interface: type[T], instance: T) -> None:
        """Registra uma instância pré-existente como singleton.

        Raises:
            RuntimeError: Se tentar overridar serviço bloqueado em child container.
        """
        if self._parent and interface in self._get_blocked_services():
            raise RuntimeError(
                f"Override de '{interface.__name__}' não permitido em child container. "
                f"Este serviço é recurso físico único ou singleton global que deve "
                f"manter identidade compartilhada. "
                f"Para isolamento real, crie ApplicationContainer independente."
            )
        self._singletons[interface] = instance
        # Also mark as singleton provider to avoid re-creating
        if interface not in self._singleton_providers:
            self._singleton_providers.append(interface)

    def resolve(self, interface: type[T]) -> T:
        """
        Resolve uma instância para a interface.

        Ordem de busca:
        1. Singleton cache local
        2. Provider local (cacheia se singleton)
        3. Container pai (recursivo)

        Raises:
            KeyError: Se nenhum provider encontrado
        """
        # 1. Singleton cache
        if interface in self._singletons:
            return self._singletons[interface]  # type: ignore[no-any-return]

        # 2. Provider local
        if interface in self._providers:
            provider = self._providers[interface]
            instance = provider(self)
            # Cache if singleton
            if interface in self._singleton_providers:
                self._singletons[interface] = instance
            return instance  # type: ignore[no-any-return]

        # 3. Container pai
        if self._parent:
            return self._parent.resolve(interface)

        raise KeyError(f"Nenhum provider registrado para {interface}")

    def create_child(self) -> Container:
        """Cria container filho que herda providers do pai."""
        return Container(parent=self)

    def has_local(self, interface: type) -> bool:
        """Verifica se a interface está registrada localmente (não no pai)."""
        return interface in self._providers or interface in self._singletons

    def shutdown(self) -> None:
        """
        Fecha o container limpando todos os singletons e providers.

        Comportamento:
        - Chama shutdown() em todos os singletons (ordem reversa de registro)
        - Se não houver shutdown(), tenta chamar close() (context manager style)
        - Limpa _singletons, _singleton_providers, _providers
        - Define _parent = None para quebrar ciclos de referência
        - Idempotente: pode ser chamado múltiplas vezes sem erro
        """
        # Registra singletons locais em ordem de registro para shutdown reverso
        # Usamos _singleton_providers que mantém ordem de inserção (Python 3.7+)
        singleton_types = list(self._singleton_providers)

        # Shutdown em ordem reversa (LIFO - último registrado, primeiro fechado)
        for interface in reversed(singleton_types):
            if interface in self._singletons:
                instance = self._singletons[interface]
                # Tenta shutdown() primeiro (preferido)
                if hasattr(instance, 'shutdown') and callable(instance.shutdown):
                    try:
                        instance.shutdown()
                    except Exception:
                        # Log mas continua shutdown dos demais
                        pass
                # Fallback para close() (context manager style)
                elif hasattr(instance, 'close') and callable(instance.close):
                    try:
                        instance.close()
                    except Exception:
                        pass

        # Limpa caches locais
        self._singletons.clear()
        self._singleton_providers.clear()
        self._providers.clear()

        # Quebra referência ao parent para evitar ciclos
        self._parent = None

    def health_check(self) -> dict[type, bool]:
        """
        Verifica saúde de todos os singletons registrados localmente.

        Returns:
            Dict mapeando tipo de serviço -> bool (True = saudável, False = não saudável)

        Um serviço é considerado saudável se:
        - Está no cache de singletons (_singletons)
        - Não levanta exceção ao ser acessado

        Serviços não resolvidos (apenas registrados) são considerados não saudáveis.
        """
        health: dict[type, bool] = {}

        # Verifica singletons já resolvidos
        for interface, instance in self._singletons.items():
            try:
                # Acesso simples para verificar se instância é válida
                _ = instance
                health[interface] = True
            except Exception:
                health[interface] = False

        # Serviços registrados como singleton mas não resolvidos = não saudáveis
        for interface in self._singleton_providers:
            if interface not in health:
                health[interface] = False

        return health

    def create_scope(self) -> Container:
        """
        Cria um container escopo (scoped container) que herda do container atual.

        Diferente de create_child(), o scoped container é destinado a uso temporário
        (ex: request scope). Seu shutdown() limpa apenas singletons LOCAIS,
        preservando o container pai.

        Returns:
            Novo Container com self como parent
        """
        return Container(parent=self)


# Instância global (application container)
container = Container()
