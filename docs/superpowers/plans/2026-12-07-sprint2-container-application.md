# Sprint 2: Container & Application Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement centralized dependency injection, application lifecycle management, and Sandbox integration while preserving Phase 0 security guarantees.

**Architecture:** Build on existing Container, ApplicationContainer factory, and JarvisAssistant DI support. Add Application class for lifecycle management, enhance Container with health checks and shutdown, register SandboxExecutor in DI, fully migrate JarvisAssistant to container-only dependencies, and clean up module imports.

**Tech Stack:** Python 3.12, Windows Job Objects (sandbox), asyncio, pytest, mypy, ruff

**Spec:** User authorization for Sprint 2 (pasted content in conversation)

---

## Global Constraints

- **No removal of existing functionality** — backward compatibility must be maintained
- **No weakening of Sandbox** — all Phase 0 security guarantees preserved
- **No modifying approved Phase 0 security controls** without specific analysis
- **No deletion of backups**
- **No package rename** (jarvis → skynet) yet
- **No auto-advance to Sprint 3**
- **Preserve existing interfaces** — CLI, tools, tests must continue working
- **All tests must pass** (615 baseline)
- **MyPy and Ruff must pass** (current: Ruff passes, MyPy has pre-existing errors in non-core files)
- **No circular imports**

---

## Review Focus

| Input / Condition | Expected Behavior | Test Location |
|-------------------|-------------------|---------------|
| Application shutdown via SIGINT/Ctrl+C | All services cleaned up in reverse init order, no orphan processes | `test_application_lifecycle.py` |
| Container child override of core service (Database) | RuntimeError raised, shared identity preserved | `test_container_security.py` |
| SandboxExecutor resolved from container | Uses same capabilities, limits respected | `test_sandbox_container_integration.py` |
| JarvisAssistant with only container param | All dependencies resolved from container, no explicit fallbacks | `test_assistant_shared_resolution.py` |
| Multiple Application instances | Independent containers, no cross-contamination | `test_application_lifecycle.py` |

---

## File Structure

```
src/jarvis/core/
├── container.py          # MODIFY: Add shutdown, health checks, scoped containers
├── application.py        # MODIFY: Add Application class, lifecycle management
├── events.py             # READ: EventBus shutdown integration
├── sandbox.py            # READ: SandboxExecutor for container registration
└── __init__.py           # MODIFY: Export Application, updated container

src/jarvis/
├── assistant.py          # MODIFY: Full DI migration, remove explicit params
├── cli.py                # MODIFY: Use Application class for chat command
└── config.py             # READ: AppConfig for container creation

tests/
├── test_application_lifecycle.py         # CREATE: Application startup/shutdown tests
├── test_sandbox_container_integration.py # CREATE: Sandbox + Container integration tests
├── test_container_scoped.py              # CREATE: Scoped container tests
└── test_assistant_shared_resolution.py   # EXTEND: Full DI migration tests
```

---

## Task 1: Add Container Shutdown & Health Checks

**Files:**
- Modify: `src/jarvis/core/container.py`
- Test: `tests/test_container_lifecycle.py` (create)

**Interfaces:**
- Consumes: Existing `Container` class, `Provider` type
- Produces: `Container.shutdown() -> None`, `Container.health_check() -> dict[str, bool]`, `Container.create_scope() -> Container`

- [ ] **Step 1: Write failing test for Container.shutdown()**

```python
# tests/test_container_lifecycle.py
def test_container_shutdown_calls_singleton_cleanup():
    container = Container()
    cleanup_called = []
    
    def factory(c):
        class Service:
            def shutdown(self):
                cleanup_called.append(True)
        return Service()
    
    container.register(Service, factory, singleton=True)
    svc = container.resolve(Service)
    container.shutdown()
    assert cleanup_called == [True]
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_container_lifecycle.py::test_container_shutdown_calls_singleton_cleanup -v`
  Expected: FAIL - `shutdown` method not found

- [ ] **Step 3: Implement `Container.shutdown()` in `src/jarvis/core/container.py`**

Add method that:
- Iterates all singletons in reverse registration order
- Calls `shutdown()` if method exists (duck typing)
- Calls `close()` if method exists (context manager style)
- Clears `_singletons`, `_singleton_providers`, `_providers`
- Sets `_parent = None` to break reference cycles
- Idempotent (can call multiple times)

- [ ] **Step 4: Implement `Container.health_check()`**

Returns `dict[service_type, bool]` indicating if each singleton is healthy (has no exception when accessed)

- [ ] **Step 5: Implement `Container.create_scope()`**

Creates child container with same parent but marked as "scoped" — shutdown only clears scoped singletons, not parent

- [ ] **Step 6: Run test to verify it passes**
  Run: `pytest tests/test_container_lifecycle.py::test_container_shutdown_calls_singleton_cleanup -v`
  Expected: PASS

- [ ] **Step 7: Add tests for health_check and create_scope**

- [ ] **Step 8: Commit**

```bash
git add src/jarvis/core/container.py tests/test_container_lifecycle.py
git commit -m "feat(container): add shutdown, health_check, and scoped containers"
```

---

## Task 2: Create Application Class with Lifecycle Management

**Files:**
- Modify: `src/jarvis/core/application.py`
- Create: `tests/test_application_lifecycle.py`

**Interfaces:**
- Consumes: `create_application_container()`, `Container`, `AppConfig`, `EventBus`
- Produces: `Application` class with `initialize()`, `run()`, `shutdown()`, `health_check()`

- [ ] **Step 1: Write failing test for Application.initialize()**

```python
# tests/test_application_lifecycle.py
async def test_application_initialize_creates_container_and_inits_db():
    from jarvis.config import AppConfig
    from jarvis.core.application import Application
    
    config = AppConfig(database_path=":memory:")
    app = Application(config)
    await app.initialize()
    
    assert app.container is not None
    db = app.container.resolve(Database)
    assert db._initialized  # Database.initialize_async was called
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_application_lifecycle.py::test_application_initialize_creates_container_and_inits_db -v`
  Expected: FAIL - `Application` class not found

- [ ] **Step 3: Implement `Application` class in `src/jarvis/core/application.py`**

```python
class Application:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.container: Container | None = None
        self._shutdown_emitted = False
    
    async def initialize(self) -> None:
        # 1. Create container
        self.container = create_application_container(self.config)
        # 2. Initialize Database (async)
        db = self.container.resolve(Database)
        await db.initialize_async()
        await db.sync_providers_async(self.config.providers)
        # 3. Initialize other async services (MCPManager, etc.)
        mcp = self.container.resolve(MCPManager)
        await mcp.initialize_async()  # if exists
        # 4. Emit application.initialized event
        bus = self.container.resolve(EventBus)
        bus.publish_threadsafe("application.initialized", {"version": "2.0"})
    
    async def run(self) -> None:
        # Main loop - for CLI chat, this runs the REPL
        # For GUI, this runs the Qt event loop
        pass
    
    async def shutdown(self) -> None:
        if not self.container:
            return
        # 1. Emit application.shutdown event
        bus = self.container.resolve(EventBus)
        if not self._shutdown_emitted:
            bus.publish_threadsafe("application.shutdown", {})
            self._shutdown_emitted = True
        # 2. Shutdown services in reverse order
        # MCPManager, CognitiveEngine, Database, EventBus
        # 3. Call container.shutdown()
        self.container.shutdown()
        self.container = None
    
    def health_check(self) -> dict[str, bool]:
        if not self.container:
            return {"container": False}
        return self.container.health_check()
```

- [ ] **Step 4: Add signal handling (SIGINT, SIGTERM)**

In `initialize()`, register signal handlers that call `shutdown()` gracefully

- [ ] **Step 5: Run test to verify it passes**
  Run: `pytest tests/test_application_lifecycle.py::test_application_initialize_creates_container_and_inits_db -v`
  Expected: PASS

- [ ] **Step 6: Add tests for shutdown, health_check, signal handling**

- [ ] **Step 7: Commit**

```bash
git add src/jarvis/core/application.py tests/test_application_lifecycle.py
git commit -m "feat(application): add Application class with lifecycle management"
```

---

## Task 3: Register SandboxExecutor in Application Container

**Files:**
- Modify: `src/jarvis/core/application.py`
- Create: `tests/test_sandbox_container_integration.py`

**Interfaces:**
- Consumes: `create_application_container()`, `SandboxExecutor`, `create_sandbox_executor()`, `create_default_capabilities()`
- Produces: `SandboxExecutor` registered as singleton in container

- [ ] **Step 1: Write failing test for SandboxExecutor in container**

```python
# tests/test_sandbox_container_integration.py
def test_sandbox_executor_registered_in_container():
    from jarvis.config import AppConfig
    from jarvis.core.application import create_application_container
    from jarvis.core.sandbox import SandboxExecutor
    
    config = AppConfig(database_path=":memory:")
    container = create_application_container(config)
    
    executor = container.resolve(SandboxExecutor)
    assert isinstance(executor, SandboxExecutor)
    assert len(executor._capabilities) == 3  # default capabilities
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_sandbox_container_integration.py::test_sandbox_executor_registered_in_container -v`
  Expected: FAIL - `SandboxExecutor` not registered

- [ ] **Step 3: Add SandboxExecutor registration in `create_application_container()`**

In `src/jarvis/core/application.py`:
- Import `SandboxExecutor`, `create_sandbox_executor`, `create_default_capabilities`
- Register `SandboxExecutor` as singleton using factory that calls `create_sandbox_executor()`
- Add to core services protection: `Container.register_core_service(SandboxExecutor)`

- [ ] **Step 4: Run test to verify it passes**
  Run: `pytest tests/test_sandbox_container_integration.py::test_sandbox_executor_registered_in_container -v`
  Expected: PASS

- [ ] **Step 5: Add integration test for sandbox execution via container**

```python
def test_sandbox_execution_via_container():
    config = AppConfig(database_path=":memory:")
    container = create_application_container(config)
    executor = container.resolve(SandboxExecutor)
    
    result = executor.execute("executar_comando", ["cmd.exe", "/c", "echo hello"],
                              limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100))
    assert result.returncode == 0
    assert "hello" in result.stdout
```

- [ ] **Step 6: Verify sandbox security guarantees preserved** — run all sandbox tests
  Run: `pytest tests/test_sandbox.py -v`
  Expected: All 85 tests pass, 4 skipped

- [ ] **Step 7: Commit**

```bash
git add src/jarvis/core/application.py tests/test_sandbox_container_integration.py
git commit -m "feat(container): register SandboxExecutor in application container"
```

---

## Task 4: Full DI Migration for JarvisAssistant

**Files:**
- Modify: `src/jarvis/assistant.py`
- Modify: `tests/test_assistant_shared_resolution.py` (extend)

**Interfaces:**
- Consumes: `Container` (with all services registered), `AppConfig`
- Produces: `JarvisAssistant` that ONLY accepts `config` and `container` parameters

- [ ] **Step 1: Write failing test for full DI migration**

```python
# tests/test_assistant_shared_resolution.py (add to existing)
async def test_assistant_full_di_only_container_param():
    from jarvis.config import AppConfig
    from jarvis.core.application import create_application_container
    from jarvis.assistant import JarvisAssistant
    
    config = AppConfig(database_path=":memory:")
    container = create_application_container(config)
    
    # ONLY container param - no explicit database, router, etc.
    assistant = JarvisAssistant(config, container=container)
    await assistant.initialize()
    
    # All services from container
    assert assistant.database is container.resolve(Database)
    assert assistant.router is container.resolve(ModelRouter)
    assert assistant._tool_registry is container.resolve(ToolRegistry)
    assert assistant.cognition is container.resolve(CognitiveEngine)
    assert assistant.mcp is container.resolve(MCPManager)
    assert assistant.event_emitter._event_bus is container.resolve(EventBus)
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_assistant_shared_resolution.py::test_assistant_full_di_only_container_param -v`
  Expected: FAIL - explicit params still accepted/required

- [ ] **Step 3: Modify `JarvisAssistant.__init__` in `src/jarvis/assistant.py`**

Change signature to:
```python
def __init__(
    self,
    config: AppConfig,
    container: Container,
    *,
    on_media: MediaSink | None = None,
) -> None:
```

- Remove all explicit params: `database`, `router`, `tool_registry`, `cognition`, `mcp`
- Resolve ALL from container (raise if not found — no fallbacks)
- Remove consistency validation logic (container is source of truth)
- Remove `_get_event_bus()` / `_get_event_bus_and_events()` helpers — use container-resolved EventBus
- Update `initialize()` to use container-resolved Database
- Update `shutdown()` to use container-resolved MCPManager, EventBus

- [ ] **Step 4: Update `cli.py` to match new signature**

In `_chat()` function:
```python
assistant = JarvisAssistant(config, container=container)
```

- [ ] **Step 5: Run test to verify it passes**
  Run: `pytest tests/test_assistant_shared_resolution.py::test_assistant_full_di_only_container_param -v`
  Expected: PASS

- [ ] **Step 6: Run all assistant resolution tests**
  Run: `pytest tests/test_assistant_shared_resolution.py -v`
  Expected: All pass (update any broken tests)

- [ ] **Step 7: Run full test suite**
  Run: `pytest tests/ -v --tb=short`
  Expected: 615+ tests pass

- [ ] **Step 8: Commit**

```bash
git add src/jarvis/assistant.py src/jarvis/cli.py tests/test_assistant_shared_resolution.py
git commit -m "feat(assistant): full DI migration - container-only dependencies"
```

---

## Task 5: Update CLI to Use Application Class

**Files:**
- Modify: `src/jarvis/cli.py`

**Interfaces:**
- Consumes: `Application` class, `AppConfig`
- Produces: Chat command uses `Application.initialize()` and `Application.shutdown()`

- [ ] **Step 1: Modify `_chat()` in `src/jarvis/cli.py`**

Replace manual container creation + assistant.initialize/shutdown with:
```python
from jarvis.core.application import Application

app = Application(config)
await app.initialize()
try:
    assistant = JarvisAssistant(config, container=app.container)
    # ... existing chat loop ...
finally:
    await app.shutdown()
```

- [ ] **Step 2: Run CLI integration tests**
  Run: `pytest tests/test_cli_container_integration.py -v`
  Expected: All pass

- [ ] **Step 3: Test manual CLI run**
  Run: `python -m jarvis chat --prompt "test" --config test_config.toml`
  Expected: Works without errors

- [ ] **Step 4: Commit**

```bash
git add src/jarvis/cli.py
git commit -m "feat(cli): use Application class for lifecycle management"
```

---

## Task 6: Module Dependency Cleanup

**Files:**
- Modify: `src/jarvis/assistant.py` (remove late imports)
- Modify: `src/jarvis/core/events.py` (ensure no cycles)
- Check: All imports in core modules

**Interfaces:**
- Consumes: Existing import structure
- Produces: Clean import graph, no circular dependencies

- [ ] **Step 1: Remove late imports in `assistant.py`**

Replace `_get_event_bus()` and `_get_event_bus_and_events()` with container-resolved EventBus
Remove `from jarvis.core.events import event_bus, Events` late imports

- [ ] **Step 2: Verify no circular imports**

Run: `python -c "import sys; sys.path.insert(0, 'src'); import jarvis.assistant; import jarvis.core.container; import jarvis.core.application; import jarvis.core.events; import jarvis.core.sandbox; print('OK')"`

- [ ] **Step 3: Run mypy on core modules**
  Run: `python -m mypy src/jarvis/core --ignore-missing-imports`
  Expected: No new errors (pre-existing errors in non-core files OK)

- [ ] **Step 4: Commit**

```bash
git add src/jarvis/assistant.py
git commit -m "refactor: cleanup module dependencies and late imports"
```

---

## Task 7: Comprehensive Testing & Validation

**Files:**
- Run: All tests
- Run: MyPy, Ruff

**Interfaces:**
- Consumes: All previous tasks
- Produces: Verified working system

- [ ] **Step 1: Run full test suite**
  Run: `pytest tests/ -v --tb=short`
  Expected: 615+ tests pass (may have new tests added)

- [ ] **Step 2: Run MyPy on core modules**
  Run: `python -m mypy src/jarvis/core src/jarvis/assistant src/jarvis/cli --ignore-missing-imports`
  Expected: No new errors in modified files

- [ ] **Step 3: Run Ruff**
  Run: `python -m ruff check src/jarvis`
  Expected: Pass (only pre-existing warning)

- [ ] **Step 4: Test application lifecycle manually**
  Run: `python -m jarvis chat --prompt "hello" --config test_config.toml`
  Expected: Works, shuts down cleanly

- [ ] **Step 5: Test sandbox via container**
  Run: `python -c "
import sys; sys.path.insert(0, 'src')
from jarvis.config import AppConfig
from jarvis.core.application import create_application_container
from jarvis.core.sandbox import SandboxLimits
config = AppConfig(database_path=':memory:')
c = create_application_container(config)
ex = c.resolve(__import__('jarvis.core.sandbox', fromlist=['SandboxExecutor']).SandboxExecutor)
r = ex.execute('executar_comando', ['cmd.exe', '/c', 'echo hello'], limits=SandboxLimits(timeout_seconds=5, max_memory_mb=64, max_cpu_percent=100))
print(r.returncode, r.stdout)
"`
  Expected: Returns 0, "hello"

- [ ] **Step 6: Verify no regressions in sandbox tests**
  Run: `pytest tests/test_sandbox.py -v`
  Expected: All 85 pass, 4 skipped

- [ ] **Step 7: Commit final validation**

```bash
git add -A
git commit -m "test: sprint 2 validation - all tests pass, linting clean"
```

---

## Execution Order Summary

1. **Container Shutdown & Health** — Foundation for lifecycle
2. **Application Class** — Uses container shutdown, manages lifecycle
3. **Sandbox in Container** — Registers executor, preserves security
4. **Assistant Full DI** — Removes explicit params, uses container
5. **CLI Uses Application** — Integrates lifecycle management
6. **Dependency Cleanup** — Removes late imports, cleans cycles
7. **Validation** — Full test suite, linting, manual verification

---

## Self-Review Checklist

- [x] Spec coverage: All 7 Sprint 2 objectives addressed
- [x] Step scan: Each step is single action with checkable result
- [x] Type consistency: Interfaces match across tasks
- [x] Review Focus: 5 critical failure modes identified with test locations
- [x] Proportion: Plan is concise, signatures not bodies

---

**Plan complete.** Ready for review and execution approach selection.

**Recommended execution:** **Native** (implement in this session) because:
- Tasks are highly sequential (each depends on previous interfaces)
- Total scope is moderate (~7 tasks, ~30 steps)
- Fast feedback loop with existing test suite
- Single reviewer at end is sufficient for this refactoring