"""Fixtures compartilhadas para testes do JARVIS."""

import asyncio
import threading

import pytest

from jarvis.core.events import EventBus, event_bus as global_event_bus


def _create_event_bus_with_loop():
    """Cria EventBus com loop dedicado em thread separada."""
    bus = EventBus()
    loop = asyncio.new_event_loop()
    bus.set_loop(loop)

    ready = threading.Event()
    thread = threading.Thread(target=_run_loop, args=(loop, ready), daemon=True)
    thread.start()
    ready.wait(timeout=1.0)

    return bus, loop, thread


def _teardown_event_bus_with_loop(
    bus: EventBus, loop: asyncio.AbstractEventLoop, thread: threading.Thread
):
    """Teardown garantido do EventBus com loop."""
    bus.shutdown()
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=1.0)


def _reset_global_event_bus():
    """Reseta o event_bus global para uso em testes (limpa subscribers e loop)."""
    # Não chama shutdown() pois isso desabilita permanentemente o bus global
    # Em vez disso, limpa subscribers e reseta loop manualmente
    with global_event_bus._lock:
        global_event_bus._subscribers.clear()
        global_event_bus._loop = None


def _setup_global_event_bus_with_loop():
    """Configura o event_bus global com loop dedicado em thread separada."""
    _reset_global_event_bus()

    loop = asyncio.new_event_loop()
    global_event_bus.set_loop(loop)

    ready = threading.Event()
    thread = threading.Thread(target=_run_loop, args=(loop, ready), daemon=True)
    thread.start()
    ready.wait(timeout=1.0)

    return loop, thread


def _teardown_global_event_bus_loop(loop: asyncio.AbstractEventLoop, thread: threading.Thread):
    """Para o loop do event_bus global."""
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=1.0)
    _reset_global_event_bus()


def _run_loop(loop: asyncio.AbstractEventLoop, ready: threading.Event) -> None:
    """Executa o event loop e sinaliza quando pronto."""
    ready.set()
    loop.run_forever()
    loop.close()


@pytest.fixture
def isolated_event_bus():
    """
    EventBus isolado por teste com loop dedicado para publish_threadsafe.

    Cria nova instância EventBus(), configura loop em thread separada,
    e garante cleanup via shutdown() no teardown.
    """
    bus, loop, thread = _create_event_bus_with_loop()
    try:
        yield bus
    finally:
        _teardown_event_bus_with_loop(bus, loop, thread)


@pytest.fixture(autouse=True)
def _global_event_bus_for_unittest(request):
    """
    Fixture autouse para classes unittest.TestCase que usam event_bus global.

    Configura o event_bus global com loop dedicado e limpa subscribers
    antes e depois de cada teste.
    """
    # Só aplica a classes que herdam de unittest.TestCase
    if hasattr(request.cls, "__bases__"):
        from unittest import TestCase

        if issubclass(request.cls, TestCase):
            loop, thread = _setup_global_event_bus_with_loop()
            request.instance.global_event_bus = global_event_bus
            request.instance._global_event_bus_loop = loop
            request.instance._global_event_bus_thread = thread

            def finalizer():
                _teardown_global_event_bus_loop(loop, thread)

            request.addfinalizer(finalizer)
