# Kaggle Cloud Compute Engine Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate Kaggle Cloud Compute resources into JARVIS as a new compute provider, enabling execution of AI/ML workloads on Kaggle's cloud infrastructure (CPU, GPU, TPU) when local resources are insufficient, with full security, sandboxing, and authorization controls.

**Architecture:** The integration follows JARVIS's existing patterns:
- New provider registered in `jarvis.providers.registry` (like Ollama, LMStudio, OpenAI)
- New tools registered in `jarvis.tools.registry` with conditional enabling
- Sandbox integration via existing `SandboxExecutor` with custom capability manifest
- Configuration via TOML with new `kaggle` provider section
- Decision layer in `ModelRouter` or a new `ComputeRouter` to select local (Ollama/NVIDIA NIM) vs remote (Kaggle) execution
- All credentials managed via environment variables and secret store — never in code

**Tech Stack:** Python 3.12+, kaggle-api (official Python client), aiohttp for async API calls, existing JARVIS DI container, sandbox, event bus, and tool registry patterns.

**Spec:** User's mission document (pasted in conversation) + existing JARVIS architecture

---

## Global Constraints

- Python 3.12 minimum
- Ruff + MyPy must pass on all new code
- No credentials in code — use `api_key_env` pattern like other providers
- Preserve all existing security: V8 Firewall, V9 Filesystem Allowlist, Sandbox, permission controls
- No automatic external data transfer — explicit user authorization required
- Backward compatibility: existing providers/tools/configs must continue working
- Tests: new unit tests + existing test suite must pass
- Follow existing naming conventions: `KaggleProvider`, `KaggleNotebookTool`, etc.

---

## Review Focus

| Input / Condition | Expected Behavior | Task |
|---|---|---|
| Kaggle API credentials missing/invalid | Clear error, graceful fallback to local providers | Task 2 |
| Kaggle session interrupted (preemption) | Auto-recovery or clear error with partial results saved | Task 5 |
| User denies data transfer authorization | Operation cancelled, no data leaves local machine | Task 7 |
| Local hardware sufficient for task | Prefer local (Ollama/NIM), don't use Kaggle | Task 8 |
| Kaggle quota exhausted | Detect dynamically, fallback to local, inform user | Task 3 |
| Sandbox escape attempt via Kaggle tool | Blocked by existing capability manifest + validation | Task 4 |

---

## File Structure Overview

### New Files
```
src/jarvis/providers/kaggle.py                    # Kaggle LLMProvider implementation
src/jarvis/tools/kaggle_tools.py                  # Kaggle tool implementations
src/jarvis/tools/kaggle/
    __init__.py
    connector.py          # Kaggle API connector (auth, session management)
    notebook_manager.py   # Notebook CRUD, execution, monitoring
    resource_manager.py   # CPU/GPU/TPU discovery, quota tracking
    execution_engine.py   # Code execution, result retrieval
    storage_manager.py    # Dataset/model I/O, versioning
    monitoring.py         # Runtime monitoring, limits, alerts
    security.py           # Credential handling, data classification
    models.py             # Pydantic models for Kaggle API responses
```

### Modified Files
```
src/jarvis/providers/factory.py                   # Register Kaggle provider
src/jarvis/providers/registry.py                  # Register Kaggle in provider_registry
src/jarvis/tools/registry.py                      # Register Kaggle tools
src/jarvis/config.py                              # Add KaggleProviderConfig, KaggleConfig
src/jarvis/router.py                              # Add compute routing logic (local vs remote)
src/jarvis/core/sandbox.py                        # Add Kaggle capability manifest
src/jarvis/assistant.py                             # Integrate compute decision layer
tests/test_kaggle.py                              # New test file
tests/test_kaggle_integration.py                  # Integration tests
```

---

## Task Breakdown

### Task 1: Configuration & Data Models

**Files:**
- Create: `src/jarvis/tools/kaggle/models.py`
- Modify: `src/jarvis/config.py:85-130` (add Kaggle configs)

**Interfaces:**
- Consumes: `jarvis.config.ProviderConfig`, `jarvis.config.AgentConfig`
- Produces: `KaggleProviderConfig`, `KaggleConfig`, Pydantic models for API

- [ ] **Step 1: Write failing tests for config models**

```python
def test_kaggle_provider_config_creation():
    from jarvis.config import KaggleProviderConfig
    config = KaggleProviderConfig(
        name="kaggle",
        kind="kaggle",
        enabled=True,
        model="kaggle-gpu",
        base_url="https://www.kaggle.com/api/v1",
        api_key_env="KAGGLE_KEY",
        username_env="KAGGLE_USERNAME"
    )
    assert config.api_key() is None  # Not set in env
    assert config.username() is None

def test_kaggle_config_defaults():
    from jarvis.config import KaggleConfig
    config = KaggleConfig()
    assert config.enabled is False
    assert config.default_instance_type == "cpu"
    assert config.auto_select_accelerator is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_config.py::test_kaggle_provider_config_creation -v`
Expected: FAIL (classes don't exist)

- [ ] **Step 3: Implement KaggleProviderConfig and KaggleConfig in `src/jarvis/config.py`**

Add after `AgentConfig` (around line 105):
```python
@dataclass(frozen=True, slots=True)
class KaggleProviderConfig:
    """Configuração específica do provider Kaggle."""
    name: str
    kind: str = "kaggle"
    enabled: bool = False
    model: str = "kaggle-gpu"
    base_url: str = "https://www.kaggle.com/api/v1"
    api_key_env: str = "KAGGLE_KEY"
    username_env: str = "KAGGLE_USERNAME"
    timeout_seconds: float = 300.0

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env)

    def username(self) -> str | None:
        return os.environ.get(self.username_env)

@dataclass(frozen=True, slots=True)
class KaggleConfig:
    """Configuração global do Kaggle Cloud Compute."""
    enabled: bool = False
    default_instance_type: str = "cpu"  # cpu, gpu, tpu
    auto_select_accelerator: bool = True
    max_concurrent_sessions: int = 2
    session_timeout_minutes: int = 60
    auto_save_results: bool = True
    require_authorization: bool = True
    allowed_data_categories: tuple[str, ...] = ("public", "anonymized")
```

Update `AppConfig` to include `kaggle: KaggleConfig = field(default_factory=KaggleConfig)` and update `load_config()` to parse `[kaggle]` section from TOML.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_config.py::test_kaggle_provider_config_creation -v`
Expected: PASS

- [ ] **Step 5: Implement Pydantic models in `src/jarvis/tools/kaggle/models.py`**

```python
from pydantic import BaseModel, Field
from typing import Optional, List, Literal
from datetime import datetime
from enum import Enum

class InstanceType(str, Enum):
    CPU = "cpu"
    GPU = "gpu"
    TPU = "tpu"

class AcceleratorType(str, Enum):
    NONE = "none"
    TESLA_T4 = "t4"
    TESLA_P100 = "p100"
    TESLA_V100 = "v100"
    A100_40GB = "a100-40gb"
    A100_80GB = "a100-80gb"
    TPU_V3 = "tpu-v3"
    TPU_V4 = "tpu-v4"

class NotebookStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETE = "complete"
    ERROR = "error"
    CANCELLED = "cancelled"
    PREEMPTED = "preempted"

class KaggleKernel(BaseModel):
    id: str
    title: str
    slug: str
    status: NotebookStatus
    instance_type: InstanceType
    accelerator: AcceleratorType
    created_at: datetime
    updated_at: datetime
    last_run_time: Optional[datetime] = None
    execution_time_seconds: Optional[int] = None

class KaggleSession(BaseModel):
    kernel_id: str
    session_id: str
    status: NotebookStatus
    instance_type: InstanceType
    accelerator: AcceleratorType
    started_at: datetime
    expires_at: Optional[datetime] = None
    cpu_percent: float = 0.0
    memory_mb: int = 0
    gpu_percent: float = 0.0
    gpu_memory_mb: int = 0

class KaggleResourceQuota(BaseModel):
    cpu_hours_remaining: float
    gpu_hours_remaining: float
    tpu_hours_remaining: float
    concurrent_sessions: int
    max_concurrent_sessions: int

class ExecutionResult(BaseModel):
    success: bool
    output: str
    error: Optional[str] = None
    files: List[str] = Field(default_factory=list)
    execution_time_seconds: float
    peak_memory_mb: int
    peak_cpu_percent: float
```

- [ ] **Step 6: Add tests for Pydantic models and run**

- [ ] **Step 7: Commit**

```bash
git add src/jarvis/config.py src/jarvis/tools/kaggle/models.py tests/test_config.py
git commit -m "feat(config): add Kaggle provider and global config models"
```

---

### Task 2: Kaggle Connector (Authentication & API Client)

**Files:**
- Create: `src/jarvis/tools/kaggle/connector.py`
- Test: `tests/test_kaggle.py::TestKaggleConnector`

**Interfaces:**
- Consumes: `KaggleProviderConfig` (for credentials), `KaggleConfig`
- Produces: `KaggleConnector` class with async methods for API calls

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.asyncio
async def test_connector_auth_missing_raises():
    from jarvis.tools.kaggle.connector import KaggleConnector
    from jarvis.config import KaggleProviderConfig
    config = KaggleProviderConfig(name="kaggle", kind="kaggle", enabled=True,
                                  model="test", base_url="https://kaggle.com/api",
                                  api_key_env="NONEXISTENT_KEY", username_env="NONEXISTENT_USER")
    connector = KaggleConnector(config)
    with pytest.raises(AuthenticationError):
        await connector.authenticate()

@pytest.mark.asyncio
async def test_connector_list_kernels():
    # Mock test with authenticated connector
    pass
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `KaggleConnector` in `src/jarvis/tools/kaggle/connector.py`**

```python
from __future__ import annotations
import aiohttp
import asyncio
from typing import Optional
from dataclasses import dataclass
from jarvis.config import KaggleProviderConfig
from jarvis.tools.kaggle.models import KaggleKernel, KaggleSession, KaggleResourceQuota

class AuthenticationError(Exception):
    pass

class KaggleAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)

@dataclass
class KaggleConnector:
    config: KaggleProviderConfig
    _session: aiohttp.ClientSession | None = None
    _authenticated: bool = False

    async def __aenter__(self) -> KaggleConnector:
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.timeout_seconds)
        )
        await self.authenticate()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._session:
            await self._session.close()
            self._session = None

    async def authenticate(self) -> None:
        username = self.config.username()
        key = self.config.api_key()
        if not username or not key:
            raise AuthenticationError(
                f"Credenciais Kaggle não configuradas. Defina {self.config.username_env} e {self.config.api_key_env}"
            )
        # Store for request auth
        self._auth = aiohttp.BasicAuth(username, key)
        self._authenticated = True

    def _headers(self) -> dict:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        if not self._authenticated:
            raise AuthenticationError("Não autenticado. Chame authenticate() primeiro.")
        url = f"{self.config.base_url.rstrip('/')}/{path.lstrip('/')}"
        async with self._session.request(method, url, auth=self._auth, headers=self._headers(), **kwargs) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise KaggleAPIError(f"Kaggle API error {resp.status}: {text}", resp.status)
            return await resp.json()

    # Kernel/Notebook operations
    async def list_kernels(self, page: int = 1, page_size: int = 20) -> list[KaggleKernel]:
        data = await self._request("GET", "kernels/list", params={"page": page, "pageSize": page_size})
        return [KaggleKernel(**k) for k in data.get("kernels", [])]

    async def get_kernel(self, kernel_id: str) -> KaggleKernel:
        data = await self._request("GET", f"kernels/{kernel_id}")
        return KaggleKernel(**data)

    async def create_kernel(self, title: str, instance_type: str = "cpu", accelerator: str = "none") -> KaggleKernel:
        # Creates a new kernel via API
        pass

    async def push_kernel(self, kernel_id: str, local_path: str) -> KaggleKernel:
        # Pushes local notebook to Kaggle
        pass

    async def start_execution(self, kernel_id: str) -> KaggleSession:
        data = await self._request("POST", f"kernels/{kernel_id}/push")
        # Returns session info
        pass

    async def get_execution_status(self, kernel_id: str) -> KaggleSession:
        data = await self._request("GET", f"kernels/{kernel_id}/status")
        return KaggleSession(**data)

    async def get_output(self, kernel_id: str) -> dict:
        return await self._request("GET", f"kernels/{kernel_id}/output")

    async def cancel_execution(self, kernel_id: str) -> None:
        await self._request("POST", f"kernels/{kernel_id}/cancel")

    # Resource management
    async def get_quota(self) -> KaggleResourceQuota:
        data = await self._request("GET", "users/current/quota")
        return KaggleResourceQuota(**data)

    async def list_available_accelerators(self) -> list[str]:
        # Returns available accelerator types for current account
        pass
```

- [ ] **Step 4: Run tests to verify they pass**

- [ ] **Step 5: Commit**

```bash
git add src/jarvis/tools/kaggle/connector.py tests/test_kaggle.py
git commit -m "feat(kaggle): add KaggleConnector with authentication and API client"
```

---

### Task 3: Kaggle Notebook Manager

**Files:**
- Create: `src/jarvis/tools/kaggle/notebook_manager.py`
- Test: `tests/test_kaggle.py::TestNotebookManager`

**Interfaces:**
- Consumes: `KaggleConnector`
- Produces: `KaggleNotebookManager` with high-level notebook lifecycle operations

- [ ] **Step 1: Write failing tests for notebook CRUD operations**

```python
@pytest.mark.asyncio
async def test_notebook_manager_create_and_execute():
    from jarvis.tools.kaggle.notebook_manager import KaggleNotebookManager
    # Mock connector, test create -> push -> execute -> get results flow
    pass

@pytest.mark.asyncio
async def test_notebook_manager_auto_recovery_on_preemption():
    # Test that preempted sessions are detected and results recovered
    pass
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `KaggleNotebookManager`**

```python
from __future__ import annotations
import asyncio
import uuid
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from jarvis.tools.kaggle.connector import KaggleConnector
from jarvis.tools.kaggle.models import (
    KaggleKernel, KaggleSession, NotebookStatus, InstanceType, AcceleratorType
)

@dataclass
class NotebookSpec:
    title: str
    code: str
    instance_type: InstanceType = InstanceType.CPU
    accelerator: AcceleratorType = AcceleratorType.NONE
    requirements: list[str] = None  # pip requirements
    datasets: list[str] = None  # kaggle dataset slugs
    gpu_count: int = 1

class KaggleNotebookManager:
    def __init__(self, connector: KaggleConnector) -> None:
        self.connector = connector
        self._active_sessions: dict[str, KaggleSession] = {}

    async def create_notebook(self, spec: NotebookSpec) -> KaggleKernel:
        """Cria novo notebook no Kaggle com especificação."""
        kernel = await self.connector.create_kernel(
            title=spec.title,
            instance_type=spec.instance_type.value,
            accelerator=spec.accelerator.value
        )
        # Push code and requirements
        await self._push_notebook_content(kernel.id, spec)
        return kernel

    async def _push_notebook_content(self, kernel_id: str, spec: NotebookSpec) -> None:
        # Creates kernel-metadata.json and pushes code
        pass

    async def execute(self, kernel_id: str, timeout_seconds: float = 3600) -> KaggleSession:
        """Executa notebook e monitora até conclusão ou timeout."""
        session = await self.connector.start_execution(kernel_id)
        self._active_sessions[kernel_id] = session

        start_time = asyncio.get_event_loop().time()
        poll_interval = 10

        while session.status in (NotebookStatus.PENDING, NotebookStatus.RUNNING):
            if asyncio.get_event_loop().time() - start_time > timeout_seconds:
                await self.connector.cancel_execution(kernel_id)
                raise TimeoutError(f"Execução excedeu {timeout_seconds}s")

            await asyncio.sleep(poll_interval)
            session = await self.connector.get_execution_status(kernel_id)
            self._active_sessions[kernel_id] = session

            # Check for preemption
            if session.status == NotebookStatus.PREEMPTED:
                # Attempt recovery
                await self._handle_preemption(kernel_id, session)

        return session

    async def _handle_preemption(self, kernel_id: str, session: KaggleSession) -> None:
        """Tenta recuperar resultados de sessão preemptada."""
        # Get partial output, save, optionally restart
        output = await self.connector.get_output(kernel_id)
        # Save partial results to storage
        pass

    async def get_results(self, kernel_id: str) -> dict:
        """Recupera resultados (output, arquivos gerados, métricas)."""
        output = await self.connector.get_output(kernel_id)
        session = self._active_sessions.get(kernel_id)
        return {
            "output": output,
            "session": session,
            "files": output.get("files", []),
        }

    async def download_files(self, kernel_id: str, destination: Path) -> list[Path]:
        """Baixa arquivos gerados pelo notebook."""
        pass

    async def save_version(self, kernel_id: str, version_note: str) -> KaggleKernel:
        """Salva versão do notebook no Kaggle."""
        pass

    def get_active_sessions(self) -> dict[str, KaggleSession]:
        return self._active_sessions.copy()
```

- [ ] **Step 4: Run tests to verify they pass**

- [ ] **Step 5: Commit**

```bash
git add src/jarvis/tools/kaggle/notebook_manager.py tests/test_kaggle.py
git commit -m "feat(kaggle): add KaggleNotebookManager with lifecycle operations"
```

---

### Task 4: Kaggle Resource Manager (CPU/GPU/TPU Discovery)

**Files:**
- Create: `src/jarvis/tools/kaggle/resource_manager.py`
- Test: `tests/test_kaggle.py::TestResourceManager`

**Interfaces:**
- Consumes: `KaggleConnector`, `KaggleConfig`
- Produces: `KaggleResourceManager` with dynamic resource discovery

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.asyncio
async def test_resource_manager_detects_gpu():
    from jarvis.tools.kaggle.resource_manager import KaggleResourceManager
    # Mock connector with GPU quota
    mgr = KaggleResourceManager(mock_connector)
    resources = await mgr.discover_resources()
    assert "gpu" in resources.available_accelerators
    assert resources.gpu_hours_remaining > 0
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `KaggleResourceManager`**

```python
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
from jarvis.tools.kaggle.connector import KaggleConnector
from jarvis.tools.kaggle.models import (
    KaggleResourceQuota, AcceleratorType, InstanceType
)
from jarvis.config import KaggleConfig

@dataclass
class ResourceSnapshot:
    quota: KaggleResourceQuota
    available_accelerators: list[AcceleratorType]
    recommended_instance: InstanceType
    estimated_wait_time_minutes: int

class KaggleResourceManager:
    def __init__(self, connector: KaggleConnector, config: KaggleConfig) -> None:
        self.connector = connector
        self.config = config
        self._cache: Optional[ResourceSnapshot] = None
        self._cache_ttl_seconds = 60

    async def discover_resources(self, force_refresh: bool = False) -> ResourceSnapshot:
        """Descobre recursos disponíveis dinamicamente."""
        if not force_refresh and self._cache:
            return self._cache

        quota = await self.connector.get_quota()
        accelerators = await self.connector.list_available_accelerators()

        # Determine recommended instance based on config and availability
        recommended = self._select_recommended_instance(quota, accelerators)
        wait_time = self._estimate_wait_time(quota, recommended)

        snapshot = ResourceSnapshot(
            quota=quota,
            available_accelerators=accelerators,
            recommended_instance=recommended,
            estimated_wait_time_minutes=wait_time
        )
        self._cache = snapshot
        return snapshot

    def _select_recommended_instance(self, quota: KaggleResourceQuota, accelerators: list) -> InstanceType:
        if not self.config.auto_select_accelerator:
            return InstanceType(self.config.default_instance_type)

        # Priority: TPU > GPU > CPU (if quota allows)
        if AcceleratorType.TPU_V4 in accelerators and quota.tpu_hours_remaining > 0:
            return InstanceType.TPU
        if any(a in accelerators for a in [AcceleratorType.A100_80GB, AcceleratorType.A100_40GB,
                                           AcceleratorType.TESLA_V100, AcceleratorType.TESLA_T4]) \
           and quota.gpu_hours_remaining > 0:
            return InstanceType.GPU
        return InstanceType.CPU

    def _estimate_wait_time(self, quota: KaggleResourceQuota, instance: InstanceType) -> int:
        # Heuristic based on quota and concurrent sessions
        if instance == InstanceType.TPU and quota.tpu_hours_remaining < 1:
            return 30
        if instance == InstanceType.GPU and quota.gpu_hours_remaining < 1:
            return 15
        return 5

    async def check_quota_sufficient(self, instance_type: InstanceType, estimated_hours: float) -> bool:
        """Verifica se há cota suficiente para a execução planejada."""
        quota = await self.connector.get_quota()
        if instance_type == InstanceType.CPU:
            return quota.cpu_hours_remaining >= estimated_hours
        elif instance_type == InstanceType.GPU:
            return quota.gpu_hours_remaining >= estimated_hours
        elif instance_type == InstanceType.TPU:
            return quota.tpu_hours_remaining >= estimated_hours
        return False

    async def get_current_usage(self) -> dict:
        """Retorna uso atual de sessões concorrentes."""
        quota = await self.connector.get_quota()
        return {
            "concurrent_sessions": quota.concurrent_sessions,
            "max_concurrent_sessions": quota.max_concurrent_sessions,
            "cpu_hours_used": quota.cpu_hours_remaining,
            "gpu_hours_used": quota.gpu_hours_remaining,
            "tpu_hours_used": quota.tpu_hours_remaining,
        }
```

- [ ] **Step 4: Run tests to verify they pass**

- [ ] **Step 5: Commit**

```bash
git add src/jarvis/tools/kaggle/resource_manager.py tests/test_kaggle.py
git commit -m "feat(kaggle): add KaggleResourceManager for dynamic resource discovery"
```

---

### Task 5: Kaggle Execution Engine & Storage Manager

**Files:**
- Create: `src/jarvis/tools/kaggle/execution_engine.py`
- Create: `src/jarvis/tools/kaggle/storage_manager.py`
- Test: `tests/test_kaggle.py::TestExecutionEngine`, `tests/test_kaggle.py::TestStorageManager`

**Interfaces:**
- Consumes: `KaggleNotebookManager`, `KaggleResourceManager`
- Produces: High-level execution interface with result handling

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.asyncio
async def test_execution_engine_runs_python_code():
    from jarvis.tools.kaggle.execution_engine import KaggleExecutionEngine
    engine = KaggleExecutionEngine(mock_notebook_mgr, mock_resource_mgr)
    result = await engine.execute_code("print('hello')", instance_type="gpu")
    assert result.success
    assert "hello" in result.output

@pytest.mark.asyncio
async def test_storage_manager_saves_and_retrieves_results():
    from jarvis.tools.kaggle.storage_manager import KaggleStorageManager
    mgr = KaggleStorageManager()
    await mgr.save_result("session-123", {"output": "test", "files": []})
    result = await mgr.get_result("session-123")
    assert result["output"] == "test"
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `KaggleExecutionEngine`**

```python
from __future__ import annotations
import asyncio
from dataclasses import dataclass
from typing import Optional
from pathlib import Path
from jarvis.tools.kaggle.notebook_manager import KaggleNotebookManager, NotebookSpec
from jarvis.tools.kaggle.resource_manager import KaggleResourceManager
from jarvis.tools.kaggle.models import InstanceType, ExecutionResult

@dataclass
class ExecutionRequest:
    code: str
    instance_type: InstanceType = InstanceType.CPU
    accelerator: str = "none"
    requirements: list[str] = None
    datasets: list[str] = None
    timeout_seconds: float = 3600
    auto_select_accelerator: bool = True
    save_results: bool = True

class KaggleExecutionEngine:
    def __init__(
        self,
        notebook_manager: KaggleNotebookManager,
        resource_manager: KaggleResourceManager,
    ) -> None:
        self.notebook_manager = notebook_manager
        self.resource_manager = resource_manager

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """Executa código no Kaggle com seleção inteligente de recursos."""
        # 1. Determine best instance type
        if request.auto_select_accelerator:
            resources = await self.resource_manager.discover_resources()
            instance_type = resources.recommended_instance
            # Check quota
            if not await self.resource_manager.check_quota_sufficient(instance_type, 1.0):
                # Fallback to CPU
                instance_type = InstanceType.CPU
        else:
            instance_type = request.instance_type

        # 2. Create notebook spec
        spec = NotebookSpec(
            title=f"jarvis-exec-{asyncio.current_task().get_name()}",
            code=request.code,
            instance_type=instance_type,
            requirements=request.requirements or [],
            datasets=request.datasets or [],
        )

        # 3. Create and execute notebook
        kernel = await self.notebook_manager.create_notebook(spec)
        session = await self.notebook_manager.execute(kernel.id, request.timeout_seconds)

        # 4. Get results
        results = await self.notebook_manager.get_results(kernel.id)

        # 5. Download files if requested
        files = []
        if request.save_results and results.get("files"):
            files = await self.notebook_manager.download_files(kernel.id, Path("data/kaggle_results"))

        return ExecutionResult(
            success=session.status.value == "complete",
            output=results.get("output", {}).get("stdout", ""),
            error=results.get("output", {}).get("stderr"),
            files=[str(f) for f in files],
            execution_time_seconds=session.execution_time_seconds or 0,
            peak_memory_mb=session.memory_mb,
            peak_cpu_percent=session.cpu_percent,
        )

    async def execute_whisper(self, audio_path: str, model: str = "large-v3") -> ExecutionResult:
        """Executa Whisper para transcrição de áudio."""
        code = f"""
import whisper
model = whisper.load_model("{model}")
result = model.transcribe("{audio_path}")
print(result["text"])
"""
        return await self.execute(ExecutionRequest(
            code=code,
            instance_type=InstanceType.GPU,
            requirements=["openai-whisper", "torch", "torchaudio"],
        ))

    async def execute_data_processing(self, dataset_slug: str, script: str) -> ExecutionResult:
        """Processa grande conjunto de dados."""
        return await self.execute(ExecutionRequest(
            code=script,
            datasets=[dataset_slug],
            instance_type=InstanceType.GPU,
        ))
```

- [ ] **Step 4: Implement `KaggleStorageManager`**

```python
from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from typing import Optional
from datetime import datetime
from dataclasses import dataclass, asdict

@dataclass
class StoredResult:
    session_id: str
    kernel_id: str
    code: str
    output: str
    error: Optional[str]
    files: list[str]
    execution_time_seconds: float
    peak_memory_mb: int
    peak_cpu_percent: float
    created_at: datetime
    instance_type: str
    metadata: dict

class KaggleStorageManager:
    def __init__(self, db_path: Path = Path("data/kaggle_results.db")) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS results (
                    session_id TEXT PRIMARY KEY,
                    kernel_id TEXT NOT NULL,
                    code TEXT NOT NULL,
                    output TEXT,
                    error TEXT,
                    files TEXT,  -- JSON array
                    execution_time_seconds REAL,
                    peak_memory_mb INTEGER,
                    peak_cpu_percent REAL,
                    created_at TEXT NOT NULL,
                    instance_type TEXT,
                    metadata TEXT  -- JSON
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON results(created_at)")

    async def save_result(self, result: StoredResult) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                result.session_id, result.kernel_id, result.code, result.output,
                result.error, json.dumps(result.files), result.execution_time_seconds,
                result.peak_memory_mb, result.peak_cpu_percent,
                result.created_at.isoformat(), result.instance_type, json.dumps(result.metadata)
            ))

    async def get_result(self, session_id: str) -> Optional[StoredResult]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT * FROM results WHERE session_id = ?", (session_id,)).fetchone()
            if not row:
                return None
            return StoredResult(
                session_id=row[0], kernel_id=row[1], code=row[2], output=row[3],
                error=row[4], files=json.loads(row[5]), execution_time_seconds=row[6],
                peak_memory_mb=row[7], peak_cpu_percent=row[8],
                created_at=datetime.fromisoformat(row[9]), instance_type=row[10],
                metadata=json.loads(row[11])
            )

    async def list_recent(self, limit: int = 50) -> list[StoredResult]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM results ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [StoredResult(
                session_id=r[0], kernel_id=r[1], code=r[2], output=r[3],
                error=r[4], files=json.loads(r[5]), execution_time_seconds=r[6],
                peak_memory_mb=r[7], peak_cpu_percent=r[8],
                created_at=datetime.fromisoformat(r[9]), instance_type=r[10],
                metadata=json.loads(r[11])
            ) for r in rows]

    async def cleanup_old_results(self, days: int = 30) -> int:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM results WHERE created_at < datetime('now', ?)",
                (f"-{days} days",)
            )
            return cursor.rowcount
```

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add src/jarvis/tools/kaggle/execution_engine.py src/jarvis/tools/kaggle/storage_manager.py tests/test_kaggle.py
git commit -m "feat(kaggle): add ExecutionEngine and StorageManager"
```

---

### Task 6: Kaggle Monitoring & Security

**Files:**
- Create: `src/jarvis/tools/kaggle/monitoring.py`
- Create: `src/jarvis/tools/kaggle/security.py`
- Test: `tests/test_kaggle.py::TestMonitoring`, `tests/test_kaggle.py::TestSecurity`

**Interfaces:**
- Consumes: `KaggleExecutionEngine`, `KaggleResourceManager`
- Produces: Monitoring alerts, security validation

- [ ] **Step 1: Write failing tests**

```python
def test_security_classifies_sensitive_data():
    from jarvis.tools.kaggle.security import KaggleSecurityManager
    mgr = KaggleSecurityManager()
    assert mgr.classify_data("api_key=secret123") == "sensitive"
    assert mgr.classify_data("public dataset") == "public"
    assert mgr.requires_authorization({"api_key": "secret"}) is True

@pytest.mark.asyncio
async def test_monitoring_tracks_execution():
    from jarvis.tools.kaggle.monitoring import KaggleMonitor
    # Test that execution metrics are collected and alerts fired
    pass
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `KaggleSecurityManager`**

```python
from __future__ import annotations
import re
from enum import Enum
from dataclasses import dataclass
from typing import Optional

class DataCategory(str, Enum):
    PUBLIC = "public"
    ANONYMIZED = "anonymized"
    SENSITIVE = "sensitive"
    RESTRICTED = "restricted"

@dataclass
class SecurityCheckResult:
    allowed: bool
    category: DataCategory
    reason: str
    requires_authorization: bool

class KaggleSecurityManager:
    # Patterns that indicate sensitive data
    SENSITIVE_PATTERNS = [
        (re.compile(r'(api[_-]?key|secret|token|password)\s*[:=]\s*\S+', re.I), "credential"),
        (re.compile(r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b'), "credit_card"),
        (re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'), "email"),
        (re.compile(r'(cpf|cnpj)\s*[:=]\s*\d+', re.I), "brazilian_id"),
    ]

    ALLOWED_CATEGORIES = {DataCategory.PUBLIC, DataCategory.ANONYMIZED}

    def __init__(self, allowed_categories: set[DataCategory] = None) -> None:
        self.allowed_categories = allowed_categories or self.ALLOWED_CATEGORIES

    def classify_data(self, data: str) -> DataCategory:
        """Classifica categoria dos dados."""
        for pattern, category in self.SENSITIVE_PATTERNS:
            if pattern.search(data):
                if category in ("credential", "credit_card", "brazilian_id"):
                    return DataCategory.RESTRICTED
                return DataCategory.SENSITIVE
        return DataCategory.PUBLIC

    def check_data_transfer(self, data: dict | str) -> SecurityCheckResult:
        """Verifica se transferência de dados é permitida."""
        text = str(data)
        category = self.classify_data(text)

        if category == DataCategory.RESTRICTED:
            return SecurityCheckResult(
                allowed=False,
                category=category,
                reason="Dados restritos detectados (credenciais, PII, etc.)",
                requires_authorization=True
            )

        if category not in self.allowed_categories:
            return SecurityCheckResult(
                allowed=False,
                category=category,
                reason=f"Categoria '{category.value}' não permitida para transferência externa",
                requires_authorization=True
            )

        return SecurityCheckResult(
            allowed=True,
            category=category,
            reason="Dados permitidos para transferência",
            requires_authorization=category == DataCategory.SENSITIVE
        )

    def sanitize_for_transfer(self, data: dict) -> dict:
        """Remove dados sensíveis antes de enviar para Kaggle."""
        sanitized = {}
        for key, value in data.items():
            if isinstance(value, str):
                # Redact sensitive patterns
                for pattern, _ in self.SENSITIVE_PATTERNS:
                    value = pattern.sub(f"[REDACTED]", value)
            sanitized[key] = value
        return sanitized
```

- [ ] **Step 4: Implement `KaggleMonitor`**

```python
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional
from jarvis.tools.kaggle.models import KaggleSession, NotebookStatus

@dataclass
class ExecutionMetrics:
    session_id: str
    kernel_id: str
    started_at: datetime
    status: NotebookStatus
    cpu_percent: float = 0.0
    memory_mb: int = 0
    gpu_percent: float = 0.0
    gpu_memory_mb: int = 0
    network_mb_sent: float = 0.0
    network_mb_recv: float = 0.0
    checkpoints: list[dict] = field(default_factory=list)

class KaggleMonitor:
    def __init__(self, alert_callback: Callable[[str, dict], None] | None = None) -> None:
        self.alert_callback = alert_callback
        self._active_monitors: dict[str, ExecutionMetrics] = {}
        self._monitor_tasks: dict[str, asyncio.Task] = {}

    async def start_monitoring(self, session: KaggleSession, poll_interval: float = 5.0) -> None:
        """Inicia monitoramento de sessão."""
        metrics = ExecutionMetrics(
            session_id=session.session_id,
            kernel_id=session.kernel_id,
            started_at=session.started_at,
            status=session.status,
            cpu_percent=session.cpu_percent,
            memory_mb=session.memory_mb,
            gpu_percent=session.gpu_percent,
            gpu_memory_mb=session.gpu_memory_mb,
        )
        self._active_monitors[session.kernel_id] = metrics

        async def monitor_loop():
            while metrics.status in (NotebookStatus.PENDING, NotebookStatus.RUNNING):
                await asyncio.sleep(poll_interval)
                # In real implementation, fetch updated metrics from API
                # For now, simulate
                metrics.checkpoints.append({
                    "timestamp": datetime.now().isoformat(),
                    "cpu": metrics.cpu_percent,
                    "memory": metrics.memory_mb,
                })
                # Check thresholds
                if metrics.memory_mb > 8192:  # 8GB
                    await self._alert("high_memory", {"kernel_id": session.kernel_id, "memory_mb": metrics.memory_mb})

        task = asyncio.create_task(monitor_loop())
        self._monitor_tasks[session.kernel_id] = task

    async def stop_monitoring(self, kernel_id: str) -> Optional[ExecutionMetrics]:
        """Para monitoramento e retorna métricas finais."""
        if kernel_id in self._monitor_tasks:
            self._monitor_tasks[kernel_id].cancel()
            try:
                await self._monitor_tasks[kernel_id]
            except asyncio.CancelledError:
                pass
            del self._monitor_tasks[kernel_id]

        return self._active_monitors.pop(kernel_id, None)

    async def _alert(self, alert_type: str, data: dict) -> None:
        if self.alert_callback:
            try:
                self.alert_callback(alert_type, data)
            except Exception:
                pass  # Alert callback should never break monitoring

    def get_metrics(self, kernel_id: str) -> Optional[ExecutionMetrics]:
        return self._active_monitors.get(kernel_id)
```

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add src/jarvis/tools/kaggle/monitoring.py src/jarvis/tools/kaggle/security.py tests/test_kaggle.py
git commit -m "feat(kaggle): add Monitoring and Security managers"
```

---

### Task 7: Kaggle Tools Registration (Tool Registry Integration)

**Files:**
- Create: `src/jarvis/tools/kaggle_tools.py`
- Modify: `src/jarvis/tools/registry.py:420-450` (register new tools)
- Test: `tests/test_tools_di.py`, `tests/test_kaggle_integration.py`

**Interfaces:**
- Consumes: `KaggleExecutionEngine`, `KaggleSecurityManager`, `AgentConfig`
- Produces: Tools registered in `tool_registry` under "kaggle" category

- [ ] **Step 1: Write failing tests for tool registration**

```python
def test_kaggle_tools_registered():
    from jarvis.tools.registry import tool_registry
    assert tool_registry.has("kaggle_executar_codigo")
    assert tool_registry.has("kaggle_whisper")
    assert tool_registry.has("kaggle_processar_dados")
    assert tool_registry.has("kaggle_verificar_recursos")
    assert tool_registry.has("kaggle_listar_notebooks")

def test_kaggle_tools_conditional_on_config():
    from jarvis.config import AgentConfig
    from jarvis.tools.registry import build_tools
    config = AgentConfig(kaggle=True)  # New config flag
    tools = build_tools(config)
    kaggle_tools = [t for t in tools if t.name.startswith("kaggle_")]
    assert len(kaggle_tools) > 0
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Add `kaggle` flag to `AgentConfig` in `src/jarvis/config.py`**

```python
@dataclass(frozen=True, slots=True)
class AgentConfig:
    # ... existing fields ...
    kaggle: bool = False  # New flag
```

- [ ] **Step 4: Implement tools in `src/jarvis/tools/kaggle_tools.py`**

```python
from __future__ import annotations
from typing import Any
from jarvis.tools.base import Tool, ToolResult, Risk
from jarvis.tools.context import ToolContext
from jarvis.config import AgentConfig
from jarvis.tools.kaggle.execution_engine import KaggleExecutionEngine, ExecutionRequest
from jarvis.tools.kaggle.resource_manager import KaggleResourceManager
from jarvis.tools.kaggle.security import KaggleSecurityManager
from jarvis.tools.kaggle.models import InstanceType

# These will be instantiated via factory with dependencies from container
_execution_engine: KaggleExecutionEngine | None = None
_resource_manager: KaggleResourceManager | None = None
_security_manager: KaggleSecurityManager | None = None

def set_kaggle_dependencies(
    engine: KaggleExecutionEngine,
    resource_mgr: KaggleResourceManager,
    security_mgr: KaggleSecurityManager
) -> None:
    global _execution_engine, _resource_manager, _security_manager
    _execution_engine = engine
    _resource_manager = resource_mgr
    _security_manager = security_mgr

class KaggleExecutarCodigo(Tool):
    name = "kaggle_executar_codigo"
    description = "Executa código Python no Kaggle Cloud Compute (CPU/GPU/TPU)"
    risk = Risk.WRITE  # Cria recursos remotos
    parameters = {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Código Python a executar"},
            "instance_type": {"type": "string", "enum": ["cpu", "gpu", "tpu"], "default": "cpu"},
            "requirements": {"type": "array", "items": {"type": "string"}, "default": []},
            "timeout_seconds": {"type": "number", "default": 3600},
            "auto_select_accelerator": {"type": "boolean", "default": True},
        },
        "required": ["code"],
        "additionalProperties": False,
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not _execution_engine:
            return ToolResult.failure("Kaggle Execution Engine não inicializado")

        # Security check
        check = _security_manager.check_data_transfer(args.get("code", ""))
        if not check.allowed:
            return ToolResult.failure(f"Transferência bloqueada: {check.reason}")
        if check.requires_authorization:
            confirmed = await ctx.confirm(
                f"Este código contém dados sensíveis ({check.category.value}). "
                f"Autoriza envio para Kaggle Cloud?"
            )
            if not confirmed:
                return ToolResult.failure("Operação cancelada pelo usuário: autorização negada")

        request = ExecutionRequest(
            code=args["code"],
            instance_type=InstanceType(args.get("instance_type", "cpu")),
            requirements=args.get("requirements", []),
            timeout_seconds=args.get("timeout_seconds", 3600),
            auto_select_accelerator=args.get("auto_select_accelerator", True),
        )

        try:
            result = await _execution_engine.execute(request)
            if result.success:
                return ToolResult(
                    ok=True,
                    content=f"Execução concluída em {result.execution_time_seconds:.1f}s\n{result.output}",
                    display=f"Kaggle ({request.instance_type.value}): {result.execution_time_seconds:.1f}s"
                )
            else:
                return ToolResult.failure(f"Falha na execução: {result.error}")
        except Exception as e:
            return ToolResult.failure(f"Erro: {e}")

class KaggleWhisper(Tool):
    name = "kaggle_whisper"
    description = "Transcreve áudio usando Whisper no Kaggle GPU"
    risk = Risk.WRITE
    parameters = {
        "type": "object",
        "properties": {
            "audio_path": {"type": "string", "description": "Caminho do arquivo de áudio local"},
            "model": {"type": "string", "enum": ["tiny", "base", "small", "medium", "large-v3"], "default": "large-v3"},
        },
        "required": ["audio_path"],
        "additionalProperties": False,
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not _execution_engine:
            return ToolResult.failure("Kaggle Execution Engine não inicializado")

        # Upload audio file first (simplified - would need file transfer)
        # Security check for audio content
        check = _security_manager.check_data_transfer(f"audio_file:{args['audio_path']}")
        if not check.allowed:
            return ToolResult.failure(f"Transferência bloqueada: {check.reason}")

        try:
            result = await _execution_engine.execute_whisper(args["audio_path"], args.get("model", "large-v3"))
            if result.success:
                return ToolResult(ok=True, content=result.output, display="Whisper transcrito no Kaggle GPU")
            return ToolResult.failure(f"Falha: {result.error}")
        except Exception as e:
            return ToolResult.failure(f"Erro: {e}")

class KaggleProcessarDados(Tool):
    name = "kaggle_processar_dados"
    description = "Processa grandes datasets no Kaggle"
    risk = Risk.WRITE
    parameters = {
        "type": "object",
        "properties": {
            "dataset_slug": {"type": "string", "description": "Slug do dataset no Kaggle (ex: 'user/dataset')"},
            "script": {"type": "string", "description": "Script Python para processamento"},
        },
        "required": ["dataset_slug", "script"],
        "additionalProperties": False,
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not _execution_engine:
            return ToolResult.failure("Kaggle Execution Engine não inicializado")

        check = _security_manager.check_data_transfer(args["script"])
        if not check.allowed:
            return ToolResult.failure(f"Transferência bloqueada: {check.reason}")

        try:
            result = await _execution_engine.execute_data_processing(args["dataset_slug"], args["script"])
            if result.success:
                return ToolResult(ok=True, content=result.output, display="Processamento de dados concluído")
            return ToolResult.failure(f"Falha: {result.error}")
        except Exception as e:
            return ToolResult.failure(f"Erro: {e}")

class KaggleVerificarRecursos(Tool):
    name = "kaggle_verificar_recursos"
    description = "Verifica recursos disponíveis no Kaggle (CPU/GPU/TPU, cotas)"
    risk = Risk.SAFE
    parameters = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not _resource_manager:
            return ToolResult.failure("Kaggle Resource Manager não inicializado")

        resources = await _resource_manager.discover_resources()
        usage = await _resource_manager.get_current_usage()

        output = f"""Recursos Kaggle disponíveis:
- Instância recomendada: {resources.recommended_instance.value.upper()}
- Aceleradores: {[a.value for a in resources.available_accelerators]}
- Cota CPU: {resources.quota.cpu_hours_remaining:.1f}h
- Cota GPU: {resources.quota.gpu_hours_remaining:.1f}h
- Cota TPU: {resources.quota.tpu_hours_remaining:.1f}h
- Sessões ativas: {usage['concurrent_sessions']}/{usage['max_concurrent_sessions']}
- Tempo estimado de fila: {resources.estimated_wait_time_minutes} min"""

        return ToolResult(ok=True, content=output, display="Recursos Kaggle verificados")

class KaggleListarNotebooks(Tool):
    name = "kaggle_listar_notebooks"
    description = "Lista notebooks do usuário no Kaggle"
    risk = Risk.SAFE
    parameters = {
        "type": "object",
        "properties": {
            "page": {"type": "integer", "default": 1},
            "page_size": {"type": "integer", "default": 20},
        },
        "additionalProperties": False,
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        # Would need connector access
        return ToolResult.failure("Não implementado - requer conector autenticado")
```

- [ ] **Step 5: Register tools in `src/jarvis/tools/registry.py`**

In `_register_builtin_tools()`, add after line 420:

```python
# Tools condicionais (kaggle)
from jarvis.tools.kaggle_tools import (
    KaggleExecutarCodigo,
    KaggleWhisper,
    KaggleProcessarDados,
    KaggleVerificarRecursos,
    KaggleListarNotebooks,
    set_kaggle_dependencies,
)

target.register(
    "kaggle_executar_codigo",
    lambda c, ctx: KaggleExecutarCodigo(),
    category="kaggle",
    enabled_when=lambda cfg: getattr(cfg, "kaggle", False),
)
target.register(
    "kaggle_whisper",
    lambda c, ctx: KaggleWhisper(),
    category="kaggle",
    enabled_when=lambda cfg: getattr(cfg, "kaggle", False),
)
target.register(
    "kaggle_processar_dados",
    lambda c, ctx: KaggleProcessarDados(),
    category="kaggle",
    enabled_when=lambda cfg: getattr(cfg, "kaggle", False),
)
target.register(
    "kaggle_verificar_recursos",
    lambda c, ctx: KaggleVerificarRecursos(),
    category="kaggle",
    enabled_when=lambda cfg: getattr(cfg, "kaggle", False),
)
target.register(
    "kaggle_listar_notebooks",
    lambda c, ctx: KaggleListarNotebooks(),
    category="kaggle",
    enabled_when=lambda cfg: getattr(cfg, "kaggle", False),
)
```

In `build_tools()`, add `"kaggle"` to categories when `config.kaggle` is True.

- [ ] **Step 6: Run tests to verify they pass**

- [ ] **Step 7: Commit**

```bash
git add src/jarvis/tools/kaggle_tools.py src/jarvis/tools/registry.py src/jarvis/config.py tests/test_tools_di.py
git commit -m "feat(tools): register Kaggle Cloud Compute tools"
```

---

### Task 8: Kaggle Provider Registration (LLM Provider Integration)

**Files:**
- Create: `src/jarvis/providers/kaggle.py`
- Modify: `src/jarvis/providers/factory.py:12-37` (register provider)
- Modify: `src/jarvis/providers/registry.py` (if needed)
- Test: `tests/test_providers.py`

**Interfaces:**
- Consumes: `KaggleExecutionEngine` (for model execution)
- Produces: `KaggleProvider` implementing `LLMProvider` interface

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.asyncio
async def test_kaggle_provider_chat():
    from jarvis.providers.kaggle import KaggleProvider
    from jarvis.config import ProviderConfig
    config = ProviderConfig(name="kaggle", kind="kaggle", enabled=True,
                            model="kaggle-gpu", base_url="https://kaggle.com/api",
                            api_key_env="KAGGLE_KEY", username_env="KAGGLE_USERNAME")
    provider = KaggleProvider(config)
    # Mock execution engine
    response = await provider.chat(LLMRequest(messages=[Message(role="user", content="test")]))
    assert response.content is not None
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `KaggleProvider` in `src/jarvis/providers/kaggle.py`**

```python
from __future__ import annotations
from jarvis.providers.base import LLMProvider
from jarvis.config import ProviderConfig
from jarvis.http import HttpClient
from jarvis.models import LLMRequest, LLMResponse, Message
from jarvis.tools.kaggle.execution_engine import KaggleExecutionEngine, ExecutionRequest
from jarvis.tools.kaggle.models import InstanceType

class KaggleProvider(LLMProvider):
    """Provider que executa modelos no Kaggle Cloud Compute."""

    def __init__(self, config: ProviderConfig, http: HttpClient | None = None) -> None:
        super().__init__(config, http)
        self._execution_engine: KaggleExecutionEngine | None = None

    def set_execution_engine(self, engine: KaggleExecutionEngine) -> None:
        self._execution_engine = engine

    async def chat(self, request: LLMRequest) -> LLMResponse:
        if not self._execution_engine:
            raise RuntimeError("KaggleProvider requer ExecutionEngine configurado")

        # Convert messages to prompt
        prompt = self._messages_to_prompt(request.messages)

        # Execute on Kaggle
        exec_request = ExecutionRequest(
            code=f"# LLM Inference\n{prompt}\nprint(response)",
            instance_type=InstanceType.GPU,  # Default to GPU for LLM
            requirements=["torch", "transformers", "accelerate"],
        )

        result = await self._execution_engine.execute(exec_request)

        if not result.success:
            raise RuntimeError(f"Kaggle execution failed: {result.error}")

        return LLMResponse(
            provider=self.name,
            model=self.config.model,
            content=result.output,
            usage={"execution_time_seconds": result.execution_time_seconds}
        )

    async def stream_chat(self, request: LLMRequest):
        # For streaming, we'd need a different approach (WebSocket or polling)
        # Fallback to non-streaming for now
        response = await self.chat(request)
        if response.content:
            yield response.content

    async def list_models(self) -> list[str]:
        return ["kaggle-gpu-llm", "kaggle-tpu-llm", "kaggle-cpu-llm"]

    def _messages_to_prompt(self, messages: list[Message]) -> str:
        parts = []
        for msg in messages:
            role = msg.role.upper()
            parts.append(f"{role}: {msg.content}")
        return "\n".join(parts)
```

- [ ] **Step 4: Register in `src/jarvis/providers/factory.py`**

Add to `_register_builtin_providers()`:

```python
from jarvis.providers.kaggle import KaggleProvider

def make_kaggle(config: ProviderConfig, http: HttpClient | None = None) -> LLMProvider:
    return KaggleProvider(config, http=http)

provider_registry.register("kaggle", make_kaggle)
```

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add src/jarvis/providers/kaggle.py src/jarvis/providers/factory.py tests/test_providers.py
git commit -m "feat(providers): add Kaggle provider for cloud LLM execution"
```

---

### Task 9: Compute Router (Local vs Remote Decision Layer)

**Files:**
- Modify: `src/jarvis/router.py` (add compute routing logic)
- Create: `src/jarvis/core/compute_router.py` (new decision engine)
- Test: `tests/test_router.py`, `tests/test_kaggle_integration.py`

**Interfaces:**
- Consumes: `ModelRouter`, `KaggleResourceManager`, system hardware info
- Produces: Decision: `local_ollama` | `local_nim` | `kaggle_remote`

- [ ] **Step 1: Write failing tests**

```python
def test_compute_router_prefers_local_for_small_tasks():
    from jarvis.core.compute_router import ComputeRouter, ComputeDecision
    router = ComputeRouter(mock_resource_mgr)
    decision = router.decide(task_type="chat", estimated_tokens=100, requires_gpu=False)
    assert decision == ComputeDecision.LOCAL_OLLAMA

def test_compute_router_selects_kaggle_for_large_gpu_workload():
    router = ComputeRouter(mock_resource_mgr_with_gpu)
    decision = router.decide(task_type="training", estimated_tokens=10000, requires_gpu=True)
    assert decision == ComputeDecision.KAGGLE_REMOTE
```

- [ ] **Step 2: Run tests to verify they fail**

- [ ] **Step 3: Implement `ComputeRouter` in `src/jarvis/core/compute_router.py`**

```python
from __future__ import annotations
from enum import Enum
from dataclasses import dataclass
import psutil
import torch
from jarvis.tools.kaggle.resource_manager import KaggleResourceManager, ResourceSnapshot

class ComputeDecision(str, Enum):
    LOCAL_OLLAMA = "local_ollama"
    LOCAL_NIM = "local_nim"
    KAGGLE_REMOTE = "kaggle_remote"

@dataclass
class ComputeContext:
    decision: ComputeDecision
    reason: str
    local_gpu_available: bool
    local_gpu_memory_gb: float
    kaggle_resources: ResourceSnapshot | None
    estimated_local_time_seconds: float
    estimated_remote_time_seconds: float

class ComputeRouter:
    def __init__(self, kaggle_resource_manager: KaggleResourceManager | None = None) -> None:
        self.kaggle_resource_manager = kaggle_resource_manager
        self._local_gpu_info = self._detect_local_gpu()

    def _detect_local_gpu(self) -> dict:
        info = {"available": False, "memory_gb": 0.0, "name": ""}
        try:
            if torch.cuda.is_available():
                info["available"] = True
                info["name"] = torch.cuda.get_device_name(0)
                info["memory_gb"] = torch.cuda.get_device_properties(0).total_memory / (1024**3)
        except Exception:
            pass
        return info

    def decide(
        self,
        task_type: str,  # "chat", "inference", "training", "whisper", "data_processing"
        estimated_tokens: int = 0,
        requires_gpu: bool = False,
        data_sensitivity: str = "public",  # "public", "anonymized", "sensitive"
        user_preference: str | None = None,  # "local", "remote", "auto"
    ) -> ComputeContext:
        # 1. Check user preference
        if user_preference == "local":
            return ComputeContext(
                decision=ComputeDecision.LOCAL_OLLAMA if self._local_gpu_info["available"] else ComputeDecision.LOCAL_OLLAMA,
                reason="Preferência do usuário: local",
                local_gpu_available=self._local_gpu_info["available"],
                local_gpu_memory_gb=self._local_gpu_info["memory_gb"],
                kaggle_resources=None,
                estimated_local_time_seconds=self._estimate_local_time(task_type, estimated_tokens),
                estimated_remote_time_seconds=0,
            )

        if user_preference == "remote":
            # Will check Kaggle availability below
            pass

        # 2. Check data sensitivity - sensitive data stays local
        if data_sensitivity in ("sensitive", "restricted"):
            return ComputeContext(
                decision=ComputeDecision.LOCAL_OLLAMA,
                reason=f"Dados {data_sensitivity} não podem sair do ambiente local",
                local_gpu_available=self._local_gpu_info["available"],
                local_gpu_memory_gb=self._local_gpu_info["memory_gb"],
                kaggle_resources=None,
                estimated_local_time_seconds=self._estimate_local_time(task_type, estimated_tokens),
                estimated_remote_time_seconds=0,
            )

        # 3. Check local GPU availability for GPU tasks
        if requires_gpu and not self._local_gpu_info["available"]:
            # No local GPU -> must use remote if available
            return self._decide_remote(task_type, estimated_tokens, "GPU necessário mas não disponível localmente")

        # 4. Check local GPU memory for large models
        if requires_gpu and self._local_gpu_info["memory_gb"] < self._required_gpu_memory(task_type, estimated_tokens):
            return self._decide_remote(task_type, estimated_tokens, f"VRAM insuficiente localmente ({self._local_gpu_info['memory_gb']:.1f}GB)")

        # 5. For small tasks, prefer local (lower latency)
        if task_type in ("chat", "inference") and estimated_tokens < 2000:
            return ComputeContext(
                decision=ComputeDecision.LOCAL_OLLAMA,
                reason="Tarefa pequena - execução local preferida (latência)",
                local_gpu_available=self._local_gpu_info["available"],
                local_gpu_memory_gb=self._local_gpu_info["memory_gb"],
                kaggle_resources=None,
                estimated_local_time_seconds=self._estimate_local_time(task_type, estimated_tokens),
                estimated_remote_time_seconds=self._estimate_remote_time(task_type),
            )

        # 6. For heavy workloads, check Kaggle
        if task_type in ("training", "whisper", "data_processing") or estimated_tokens > 5000:
            return self._decide_remote(task_type, estimated_tokens, "Carga de trabalho pesada")

        # 7. Default to local
        return ComputeContext(
            decision=ComputeDecision.LOCAL_OLLAMA,
            reason="Padrão: execução local",
            local_gpu_available=self._local_gpu_info["available"],
            local_gpu_memory_gb=self._local_gpu_info["memory_gb"],
            kaggle_resources=None,
            estimated_local_time_seconds=self._estimate_local_time(task_type, estimated_tokens),
            estimated_remote_time_seconds=0,
        )

    def _decide_remote(self, task_type: str, estimated_tokens: int, reason: str) -> ComputeContext:
        """Tenta decidir por Kaggle remoto."""
        kaggle_resources = None
        if self.kaggle_resource_manager:
            # This would be async in real usage; for sync decision we use cached
            pass

        if kaggle_resources and kaggle_resources.quota.gpu_hours_remaining > 0:
            return ComputeContext(
                decision=ComputeDecision.KAGGLE_REMOTE,
                reason=reason,
                local_gpu_available=self._local_gpu_info["available"],
                local_gpu_memory_gb=self._local_gpu_info["memory_gb"],
                kaggle_resources=kaggle_resources,
                estimated_local_time_seconds=self._estimate_local_time(task_type, estimated_tokens),
                estimated_remote_time_seconds=self._estimate_remote_time(task_type),
            )
        else:
            # Kaggle not available, fallback to local NIM if available, else Ollama
            return ComputeContext(
                decision=ComputeDecision.LOCAL_NIM if self._nim_available() else ComputeDecision.LOCAL_OLLAMA,
                reason=f"{reason}, mas Kaggle indisponível - fallback local",
                local_gpu_available=self._local_gpu_info["available"],
                local_gpu_memory_gb=self._local_gpu_info["memory_gb"],
                kaggle_resources=kaggle_resources,
                estimated_local_time_seconds=self._estimate_local_time(task_type, estimated_tokens),
                estimated_remote_time_seconds=0,
            )

    def _required_gpu_memory(self, task_type: str, tokens: int) -> float:
        """Estima VRAM necessária em GB."""
        if task_type == "training":
            return 16.0  # Minimum for training
        if task_type == "whisper":
            return 8.0   # Large-v3 needs ~6GB
        if task_type == "data_processing":
            return 8.0
        return 4.0  # Base for inference

    def _estimate_local_time(self, task_type: str, tokens: int) -> float:
        base = {"chat": 0.5, "inference": 1.0, "training": 300, "whisper": 30, "data_processing": 60}
        return base.get(task_type, 1.0) * (tokens / 1000)

    def _estimate_remote_time(self, task_type: str) -> float:
        base = {"chat": 2.0, "inference": 3.0, "training": 120, "whisper": 15, "data_processing": 30}
        return base.get(task_type, 5.0)

    def _nim_available(self) -> bool:
        # Check if NVIDIA NIM is configured and running
        return False  # Simplified
```

- [ ] **Step 4: Integrate into `ModelRouter` or `Assistant`**

In `src/jarvis/assistant.py`, use `ComputeRouter` to decide execution target before calling `router.chat()`.

- [ ] **Step 5: Run tests to verify they pass**

- [ ] **Step 6: Commit**

```bash
git add src/jarvis/core/compute_router.py src/jarvis/router.py src/jarvis/assistant.py tests/test_router.py
git commit -m "feat(core): add ComputeRouter for intelligent local vs remote decision"
```

---

### Task 10: Sandbox Capability Manifest for Kaggle Tools

**Files:**
- Modify: `src/jarvis/core/sandbox.py` (add Kaggle capability manifest)
- Test: `tests/test_sandbox.py`

**Interfaces:**
- Consumes: `SandboxExecutor`, `CapabilityManifest`
- Produces: Sandbox rules for Kaggle tools

- [ ] **Step 1: Write failing test**

```python
def test_kaggle_capability_manifest_registered():
    from jarvis.core.sandbox import create_default_capabilities
    caps = create_default_capabilities()
    assert "kaggle_executar_codigo" in caps
    assert "kaggle_whisper" in caps
    assert "kaggle_processar_dados" in caps
```

- [ ] **Step 2: Run test to verify it fails**

- [ ] **Step 3: Add Kaggle manifests in `create_default_capabilities()`**

```python
def create_default_capabilities() -> dict[str, CapabilityManifest]:
    # ... existing manifests ...

    # Kaggle tools - network access required, limited filesystem
    kaggle_limits = SandboxLimits(
        timeout_seconds=3600,  # 1 hour for cloud execution
        max_cpu_percent=100,   # No CPU limit for cloud orchestration
        max_memory_mb=512,
        allow_network=True,    # Required for Kaggle API
        max_child_processes=0,
    )

    manifests = {
        # ... existing ...
        "kaggle_executar_codigo": CapabilityManifest(
            tool_name="kaggle_executar_codigo",
            allowed_commands=(
                AllowedCommand("python.exe", (r"^-c$", r".*"), "Python code execution via Kaggle"),
                AllowedCommand("curl.exe", (), "API calls to Kaggle"),
            ),
            defaults=kaggle_limits,
            forbidden_patterns=(r"subprocess", r"os\.system", r"eval\(", r"exec\("),
        ),
        "kaggle_whisper": CapabilityManifest(
            tool_name="kaggle_whisper",
            allowed_commands=(
                AllowedCommand("python.exe", (r"^-c$", r".*"), "Whisper execution"),
            ),
            defaults=kaggle_limits,
            forbidden_patterns=(r"subprocess", r"os\.system"),
        ),
        "kaggle_processar_dados": CapabilityManifest(
            tool_name="kaggle_processar_dados",
            allowed_commands=(
                AllowedCommand("python.exe", (r"^-c$", r".*"), "Data processing"),
            ),
            defaults=kaggle_limits,
            forbidden_patterns=(r"subprocess", r"os\.system"),
        ),
    }
    return manifests
```

- [ ] **Step 4: Run tests to verify they pass**

- [ ] **Step 5: Commit**

```bash
git add src/jarvis/core/sandbox.py tests/test_sandbox.py
git commit -m "feat(sandbox): add capability manifests for Kaggle tools"
```

---

### Task 11: Integration Tests & End-to-End Verification

**Files:**
- Create: `tests/test_kaggle_integration.py`
- Modify: `tests/conftest.py` (add fixtures)

**Tests to implement:**
- [ ] Full flow: config -> connector -> notebook manager -> execution engine -> results
- [ ] Security: sensitive data blocked, authorization required
- [ ] Resource discovery: GPU/TPU detection, quota checking
- [ ] Compute router: local vs remote decisions
- [ ] Sandbox: capability manifests enforced
- [ ] Provider: KaggleProvider integrated with ModelRouter
- [ ] Tools: all 5 tools registered and executable
- [ ] Error handling: preemption, quota exhausted, network failure
- [ ] Authorization flow: user prompt for sensitive data

- [ ] **Step 1: Write integration tests**

```python
@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_kaggle_execution_flow():
    """Teste de integração completo (requer credenciais reais ou mocks completos)."""
    # 1. Load config with Kaggle enabled
    # 2. Create connector, authenticate
    # 3. Create notebook manager
    # 4. Execute code via execution engine
    # 5. Verify results retrieved and stored
    pass

@pytest.mark.integration
@pytest.mark.asyncio
async def test_security_authorization_flow():
    """Teste que dados sensíveis exigem autorização."""
    pass
```

- [ ] **Step 2: Run existing test suite to ensure no regressions**

Run: `pytest tests/ -v --tb=short`
Expected: All existing tests pass

- [ ] **Step 3: Run new integration tests**

Run: `pytest tests/test_kaggle_integration.py -v`
Expected: PASS (or SKIP if no credentials)

- [ ] **Step 4: Run Ruff and MyPy**

Run: `ruff check src/ tests/` and `mypy src/`
Expected: No errors

- [ ] **Step 5: Commit**

```bash
git add tests/test_kaggle_integration.py tests/conftest.py
git commit -m "test: add Kaggle integration tests and verify full suite passes"
```

---

### Task 12: Documentation & Configuration Example

**Files:**
- Create: `docs/kaggle-cloud-compute.md`
- Modify: `config.toml.example` (add Kaggle section)

- [ ] **Step 1: Create documentation**

```markdown
# Kaggle Cloud Compute Engine

## Visão Geral
Permite ao JARVIS executar cargas de trabalho de IA/ML no Kaggle Cloud quando recursos locais são insuficientes.

## Configuração

### 1. Credenciais Kaggle
Obtenha em: https://www.kaggle.com/settings/account
```bash
export KAGGLE_USERNAME="seu_usuario"
export KAGGLE_KEY="sua_chave_api"
```

### 2. config.toml
```toml
[kaggle]
enabled = true
default_instance_type = "gpu"
auto_select_accelerator = true
max_concurrent_sessions = 2
session_timeout_minutes = 60
auto_save_results = true
require_authorization = true
allowed_data_categories = ["public", "anonymized"]

[providers.kaggle]
kind = "kaggle"
enabled = true
model = "kaggle-gpu"
base_url = "https://www.kaggle.com/api/v1"
api_key_env = "KAGGLE_KEY"
username_env = "KAGGLE_USERNAME"

[agent]
kaggle = true
```

## Ferramentas Disponíveis
- `kaggle_executar_codigo` - Executa Python no Kaggle
- `kaggle_whisper` - Transcrição de áudio com Whisper
- `kaggle_processar_dados` - Processamento de grandes datasets
- `kaggle_verificar_recursos` - Consulta CPU/GPU/TPU disponíveis
- `kaggle_listar_notebooks` - Lista notebooks do usuário

## Decisão de Execução
O JARVIS decide automaticamente:
1. Dados sensíveis → SEMPRE local
2. Tarefas pequenas (<2k tokens) → Local (Ollama/NIM)
3. Treinamento, Whisper, grandes datasets → Kaggle GPU/TPU
4. Sem GPU local → Kaggle se disponível

## Segurança
- Credenciais apenas em variáveis de ambiente
- Sandbox com capability manifests
- Autorização explícita para dados sensíveis
- Isolamento de rede via firewall rules
```

- [ ] **Step 2: Update config.toml.example**

- [ ] **Step 3: Commit**

```bash
git add docs/kaggle-cloud-compute.md config.toml.example
git commit -m "docs: add Kaggle Cloud Compute documentation and config example"
```

---

## Execution Order Summary

| Task | Dependencies | Est. Time |
|------|-------------|-----------|
| 1. Config & Models | None | 2h |
| 2. Connector | Task 1 | 3h |
| 3. Notebook Manager | Task 2 | 3h |
| 4. Resource Manager | Task 2 | 2h |
| 5. Execution Engine + Storage | Tasks 3, 4 | 4h |
| 6. Monitoring + Security | Task 2 | 3h |
| 7. Tools Registration | Tasks 3, 5, 6 | 3h |
| 8. Provider Registration | Task 1 | 2h |
| 9. Compute Router | Tasks 4, 8 | 3h |
| 10. Sandbox Manifests | Task 7 | 1h |
| 11. Integration Tests | All above | 4h |
| 12. Documentation | All above | 1h |

**Total Estimated: ~31 hours**

---

## Rollback Plan

Each task is independently committable. If issues arise:
1. Revert last commit: `git revert HEAD`
2. Run full test suite: `pytest tests/`
3. Fix and re-commit

Branch strategy: `feat/kaggle-cloud-compute` off `feat/core-refactor-phase1`