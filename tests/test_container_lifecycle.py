"""Testes de ciclo de vida do Container: shutdown, health_check, create_scope."""

from __future__ import annotations

from jarvis.core.container import Container


class TestContainerShutdown:
    """Testes do método Container.shutdown()."""

    def test_container_shutdown_calls_singleton_cleanup(self) -> None:
        """shutdown() deve chamar shutdown() em todos os singletons (ordem reversa)."""
        container = Container()
        cleanup_order = []

        class ServiceA:
            def shutdown(self):
                cleanup_order.append("A")

        class ServiceB:
            def shutdown(self):
                cleanup_order.append("B")

        class ServiceC:
            def shutdown(self):
                cleanup_order.append("C")

        container.register(ServiceA, lambda c: ServiceA(), singleton=True)
        container.register(ServiceB, lambda c: ServiceB(), singleton=True)
        container.register(ServiceC, lambda c: ServiceC(), singleton=True)

        # Resolve all to create singletons
        container.resolve(ServiceA)
        container.resolve(ServiceB)
        container.resolve(ServiceC)

        container.shutdown()

        # Deve chamar shutdown em ordem reversa de registro (C, B, A)
        assert cleanup_order == ["C", "B", "A"]

    def test_container_shutdown_calls_close_if_no_shutdown(self) -> None:
        """shutdown() deve chamar close() se não houver shutdown() (context manager style)."""
        container = Container()
        close_called = []

        class ServiceWithClose:
            def close(self):
                close_called.append(True)

        container.register(ServiceWithClose, lambda c: ServiceWithClose(), singleton=True)
        container.resolve(ServiceWithClose)

        container.shutdown()

        assert close_called == [True]

    def test_container_shutdown_idempotent(self) -> None:
        """shutdown() deve ser idempotente (pode chamar múltiplas vezes)."""
        container = Container()
        shutdown_count = []

        class Service:
            def shutdown(self):
                shutdown_count.append(True)

        container.register(Service, lambda c: Service(), singleton=True)
        container.resolve(Service)

        container.shutdown()
        container.shutdown()
        container.shutdown()

        # Deve chamar shutdown apenas uma vez
        assert shutdown_count == [True]

    def test_container_shutdown_clears_caches(self) -> None:
        """shutdown() deve limpar _singletons, _singleton_providers, _providers."""
        container = Container()

        class Service:
            pass

        container.register(Service, lambda c: Service(), singleton=True)
        container.resolve(Service)

        assert len(container._singletons) == 1
        assert len(container._singleton_providers) == 1
        assert len(container._providers) == 1

        container.shutdown()

        assert len(container._singletons) == 0
        assert len(container._singleton_providers) == 0
        assert len(container._providers) == 0

    def test_container_shutdown_breaks_parent_reference(self) -> None:
        """shutdown() deve definir _parent = None para quebrar ciclos de referência."""
        parent = Container()
        child = Container(parent=parent)

        class Service:
            pass

        parent.register(Service, lambda c: Service(), singleton=True)
        child.resolve(Service)  # Resolve from parent

        assert child._parent is parent

        child.shutdown()

        assert child._parent is None

    def test_container_shutdown_without_singletons(self) -> None:
        """shutdown() não deve falhar se não houver singletons."""
        container = Container()
        # Não registra nada

        # Não deve levantar exceção
        container.shutdown()


class TestContainerHealthCheck:
    """Testes do método Container.health_check()."""

    def test_container_health_check_returns_dict(self) -> None:
        """health_check() deve retornar dict[service_type, bool]."""
        container = Container()

        class HealthyService:
            pass

        class UnhealthyService:
            def __init__(self):
                raise RuntimeError("Failed to create")

        container.register(HealthyService, lambda c: HealthyService(), singleton=True)
        container.register(UnhealthyService, lambda c: UnhealthyService(), singleton=True)

        container.resolve(HealthyService)
        # UnhealthyService não resolvido propositalmente

        health = container.health_check()

        assert isinstance(health, dict)
        assert health[HealthyService] is True
        assert health[UnhealthyService] is False  # Não resolvido = não saudável

    def test_container_health_check_empty_container(self) -> None:
        """health_check() em container vazio deve retornar dict vazio."""
        container = Container()
        health = container.health_check()
        assert health == {}

    def test_container_health_check_after_shutdown(self) -> None:
        """health_check() após shutdown deve retornar dict vazio."""
        container = Container()

        class Service:
            pass

        container.register(Service, lambda c: Service(), singleton=True)
        container.resolve(Service)

        container.shutdown()
        health = container.health_check()

        assert health == {}


class TestContainerCreateScope:
    """Testes do método Container.create_scope()."""

    def test_container_create_scope_returns_child_container(self) -> None:
        """create_scope() deve retornar Container filho."""
        container = Container()
        scoped = container.create_scope()

        assert isinstance(scoped, Container)
        assert scoped._parent is container

    def test_container_create_scope_inherits_providers(self) -> None:
        """Container scoped deve herdar providers do pai."""
        parent = Container()

        class Service:
            pass

        parent.register(Service, lambda c: Service(), singleton=True)
        scoped = parent.create_scope()

        # Deve resolver do pai
        svc = scoped.resolve(Service)
        assert isinstance(svc, Service)

    def test_container_create_scope_scoped_shutdown_only_clears_local(self) -> None:
        """shutdown() em container scoped deve limpar apenas singletons locais, não do pai."""
        parent = Container()

        class ParentService:
            def shutdown(self):
                parent_shutdowns.append(True)

        class ChildService:
            def shutdown(self):
                child_shutdowns.append(True)

        parent_shutdowns = []
        child_shutdowns = []

        parent.register(ParentService, lambda c: ParentService(), singleton=True)
        parent.resolve(ParentService)

        scoped = parent.create_scope()
        scoped.register(ChildService, lambda c: ChildService(), singleton=True)
        scoped.resolve(ChildService)

        # Shutdown no scoped
        scoped.shutdown()

        # Child service deve ter shutdown chamado
        assert child_shutdowns == [True]
        # Parent service NÃO deve ter shutdown chamado
        assert parent_shutdowns == []

        # Parent ainda funcional
        parent_svc = parent.resolve(ParentService)
        assert isinstance(parent_svc, ParentService)

    def test_container_create_scope_isolated_singletons(self) -> None:
        """Singletons criados no scoped não devem vazar para o pai."""
        parent = Container()

        class Service:
            pass

        parent.register(Service, lambda c: Service(), singleton=True)

        scoped = parent.create_scope()
        scoped_svc = scoped.resolve(Service)  # Resolve from parent

        # Resolve again in scoped - should be same instance
        scoped_svc2 = scoped.resolve(Service)
        assert scoped_svc is scoped_svc2

        # Parent should have same instance
        parent_svc = parent.resolve(Service)
        assert scoped_svc is parent_svc

    def test_container_create_scope_can_override_non_core(self) -> None:
        """Container scoped deve permitir override de serviços não-core."""
        parent = Container()

        class Service:
            def __init__(self, name: str):
                self.name = name

        parent.register(Service, lambda c: Service("parent"), singleton=True)

        scoped = parent.create_scope()
        scoped.register(Service, lambda c: Service("scoped"), singleton=True)

        parent_svc = parent.resolve(Service)
        scoped_svc = scoped.resolve(Service)

        assert parent_svc.name == "parent"
        assert scoped_svc.name == "scoped"
        assert parent_svc is not scoped_svc


class TestContainerChildIntegration:
    """Testes de integração entre create_child e create_scope."""

    def test_create_scope_is_alias_for_create_child(self) -> None:
        """create_scope() deve comportar-se como create_child() para herança."""
        container = Container()

        class Service:
            pass

        container.register(Service, lambda c: Service(), singleton=True)

        child1 = container.create_child()
        child2 = container.create_scope()

        # Ambos devem herdar do parent
        svc1 = child1.resolve(Service)
        svc2 = child2.resolve(Service)

        # Ambos devem ser a mesma instância do parent
        parent_svc = container.resolve(Service)
        assert svc1 is parent_svc
        assert svc2 is parent_svc
