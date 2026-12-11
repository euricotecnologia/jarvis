# Plano Detalhado - Fase 1: Refatoração Core

**Versão:** 1.0  
**Data:** 2026-12-07  
**Base:** `fix/sandbox-hardening-v1` @ `da6ed5f`  
**Branch Alvo:** `feat/core-refactor-phase1`  
**Dependência:** Fase 0 encerrada condicionalmente

---

## 1. Objetivos da Fase 1

| Objetivo | Descrição |
|----------|-----------|
| **Consolidação Arquitetural** | Unificar padrões entre `core/`, `tools/`, `providers/` |
| **Eliminação de Código Legado** | Remover backups, dead code, duplicações pós-Phase 8 |
| **Type Safety Total** | MyPy strict mode em todo o core; eliminação de `Any` |
| **Testabilidade** | Interfaces claras, injeção de dependência, mocks fáceis |
| **Performance Baseline** | Benchmarks automatizados para regressão de performance |
| **Documentação Viva** | ADRs para decisões arquiteturais; diagramas de arquitetura |

---

## 2. Escopo — Módulos Alvo

### 2.1 Core (Prioridade Alta)

| Arquivo | Linhas | Ação |
|---------|--------|------|
| `src/jarvis/core/sandbox.py` | 3266 | **Manter** — já hardened; apenas extrair interfaces |
| `src/jarvis/core/application.py` | ~400 | Refatorar: lifecycle, DI container integration |
| `src/jarvis/core/container.py` | ~300 | Refatorar: DI container — unificar com `src/jarvis/container.py` se existir |
| `src/jarvis/core/events.py` | ~200 | Refatorar: EventBus — padronizar pub/sub |
| `src/jarvis/core/models.py` | ~300 | Validar: Pydantic models — strict mode |
| `src/jarvis/core/errors.py` | ~100 | Expandir: hierarquia de exceções tipadas |
| `src/jarvis/core/__init__.py` | ~50 | Exportar API pública limpa |

### 2.2 Assistant & Cognition (Prioridade Média)

| Arquivo | Linhas | Ação |
|---------|--------|------|
| `src/jarvis/assistant.py` | ~800 | Refatorar: separar responsabilidades (chat, tools, memory) |
| `src/jarvis/cognition.py` | ~500 | Refatorar: pipeline de reasoning — testável |
| `src/jarvis/agent/` | Novo | Extrair: base agent classes, tool calling loop |

### 2.3 Tools (Prioridade Média)

| Arquivo | Linhas | Ação |
|---------|--------|------|
| `src/jarvis/tools/base.py` | ~200 | Refatorar: BaseTool interface — protocol-based |
| `src/jarvis/tools/registry.py` | ~150 | Refatorar: tool registry — lazy loading |
| `src/jarvis/tools/code_interpreter.py` | ~600 | **Manter** — SecurityVisitor já robusto |
| `src/jarvis/tools/shell.py` | ~300 | Refatorar: unificar com sandbox capability |
| `src/jarvis/tools/ssh_tool.py` | ~250 | Refatorar: connection pooling |
| `src/jarvis/tools/system_control.py` | ~300 | Refatorar: PowerShell wrapper tipado |

### 2.4 Providers (Prioridade Baixa)

| Arquivo | Linhas | Ação |
|---------|--------|------|
| `src/jarvis/providers/base.py` | ~150 | Refatorar: Provider protocol — streaming unificado |
| `src/jarvis/providers/anthropic.py` | ~200 | Validar: compliance com novo protocol |
| `src/jarvis/providers/openai.py` | ~200 | Validar: compliance com novo protocol |
| `src/jarvis/providers/factory.py` | ~100 | Refatorar: factory pattern — config-driven |

---

## 3. Entregas por Sprint

### Sprint 1 (Semana 1): Fundações & Type Safety

| Task | Descrição | Critério de Aceite |
|------|-----------|-------------------|
| 1.1 | `pyproject.toml`: MyPy strict mode + `warn_unused_ignores` | `mypy --strict src/jarvis/core` passa |
| 1.2 | `src/jarvis/core/errors.py`: Hierarquia `JarvisError` → `SandboxError`, `ToolError`, `ProviderError`, `ConfigError` | Exceções tipadas; `except JarvisError` pega todas |
| 1.3 | `src/jarvis/core/events.py`: `EventBus` protocol + implementação `InMemoryEventBus` | Pub/sub testável; handlers tipados |
| 1.4 | `src/jarvis/core/models.py`: Pydantic v2 `ConfigDict(strict=True)` em todos models | Validação estrita; sem coercão silenciosa |
| 1.5 | `src/jarvis/core/__init__.py`: API pública explícita (`__all__`) | `from jarvis.core import SandboxExecutor, EventBus, ...` |

**Validação:** 615 testes passam; MyPy strict clean; Ruff clean.

---

### Sprint 2 (Semana 2): Container & Application

| Task | Descrição | Critério de Aceite |
|------|-----------|-------------------|
| 2.1 | `src/jarvis/core/container.py`: DI Container protocol + `SimpleContainer` impl | `container.get(T)` type-safe; lifecycle (singleton/transient) |
| 2.2 | `src/jarvis/core/application.py`: `Application` class — bootstrap, shutdown, health | `app.start()` / `app.stop()`; graceful shutdown |
| 2.3 | Integrar `SandboxExecutor` no container como singleton | `container.get(SandboxExecutor)` reutiliza instância |
| 2.4 | Migrar `JarvisAssistant` para usar container (DI) | Construtor recebe dependências; sem `import` direto de singletons |
| 2.5 | Eliminar `src/jarvis/container.py` duplicado (se existir) | Single source of truth |

**Validação:** Testes de integração `test_cli_container_integration.py` passam; zero `import` circular.

---

### Sprint 3 (Semana 3): Assistant & Cognition Refactor

| Task | Descrição | Critério de Aceite |
|------|-----------|-------------------|
| 3.1 | Extrair `src/jarvis/agent/base.py`: `AgentProtocol`, `BaseAgent` | Interface clara; `run()`, `stream()`, `call_tool()` |
| 3.2 | Refatorar `assistant.py`: separar `ChatSession`, `ToolExecutor`, `MemoryManager` | Cada classe < 200 linhas; responsabilidade única |
| 3.3 | Refatorar `cognition.py`: `ReasoningPipeline` — steps plugáveis | Pipeline configurável; steps testáveis isoladamente |
| 3.4 | Introduzir `ToolCallingLoop` genérico (reutilizável por agents) | Loop único; retry, timeout, error handling centralizados |
| 3.5 | Testes de contrato para `AgentProtocol` | Mock provider → verifica tool calls corretos |

**Validação:** Testes existentes passam; novos testes de contrato ≥ 80% coverage.

---

### Sprint 4 (Semana 4): Tools & Providers Unification

| Task | Descrição | Critério de Aceite |
|------|-----------|-------------------|
| 4.1 | `src/jarvis/tools/base.py`: `ToolProtocol` + `BaseTool` com `SandboxCapability` | Tools declaram capability; sandbox executor injetado |
| 4.2 | `src/jarvis/tools/registry.py`: `ToolRegistry` — lazy load, metadata, validation | `registry.get("executar_comando")` → tool instanciada |
| 4.3 | Unificar `shell.py`, `system_control.py` via capability compartilhada | Single `executar_comando` capability; tools são wrappers finos |
| 4.4 | `src/jarvis/providers/base.py`: `LLMProvider` protocol — streaming, tool calling, structured output | Todos providers implementam; `ProviderFactory` config-driven |
| 4.5 | Benchmarks: `benchmarks/core_benchmarks.py` — sandbox, tool calling, provider latency | Baseline commitado; CI falha se regressão > 10% |

**Validação:** Todos tools funcionais; benchmarks baseline estabelecido.

---

### Sprint 5 (Semana 5): Cleanup, Docs & Hardening

| Task | Descrição | Critério de Aceite |
|------|-----------|-------------------|
| 5.1 | Remover todos arquivos `.backup`, `.phase*-backup`, `fix_sandbox*.py`, `test_*.py` temporários | `git status` limpo (exceto docs/planos) |
| 5.2 | Consolidar ADRs em `docs/adr/index.md` | Índice navegável; decisões rastreáveis |
| 5.3 | Gerar diagrama de arquitetura (Mermaid) em `docs/architecture/` | Container, Assistant, Tools, Providers, Sandbox |
| 5.4 | `CONTRIBUTING.md`: guidelines de tipo, testes, ADRs | Novos PRs seguem padrão |
| 5.5 | Tag `v1.0.0-core-refactor` + release notes | Histórico limpo; changelog gerado |

**Validação:** Suite completa (615+ testes) passa; MyPy strict; Ruff; docs renderizam.

---

## 4. Métricas de Sucesso

| Métrica | Baseline (Fase 0) | Target (Fase 1) |
|---------|-------------------|-----------------|
| **MyPy strict errors** | ~50 (não-strict) | **0** |
| **Ruff violations** | 0 | **0** |
| **Test coverage (core)** | ~70% | **≥ 90%** |
| **Cyclomatic complexity (média)** | ~12 | **≤ 8** |
| **Linhas por módulo (média)** | ~400 | **≤ 250** |
| **Import cycles** | 3 conhecidos | **0** |
| **Benchmark: sandbox cold start** | ~150ms | **≤ 100ms** |
| **Benchmark: tool calling overhead** | ~5ms | **≤ 2ms** |

---

## 5. Riscos & Mitigações

| Risco | Probabilidade | Impacto | Mitigação |
|-------|---------------|---------|-----------|
| Quebra de compatibilidade em tools | Média | Alto | Testes de contrato + feature flags |
| MyPy strict revela erros em cascade | Alta | Médio | Sprint 1 dedicado; fixes incrementais |
| DI container introduz complexidade | Baixa | Médio | `SimpleContainer` primeiro; evoluir depois |
| Performance regression no sandbox | Baixa | Alto | Benchmarks automatizados no CI |
| Escopo creep (refatorar tudo) | Média | Alto | **Scope freeze** após Sprint 1 planning; mudanças = nova Phase |

---

## 6. Critérios de "Done" da Fase 1

1. ✅ MyPy `--strict` passa em `src/jarvis/core/`, `src/jarvis/tools/`, `src/jarvis/providers/`
2. ✅ 0 import cycles (verificado via `pydeps` ou `import-linter`)
3. ✅ 615+ testes passam + novos testes de contrato
4. ✅ Benchmarks baseline commitados; CI configurado para falhar em regressão > 10%
5. ✅ ADRs documentados; diagrama de arquitetura atualizado
6. ✅ Zero arquivos backup/temporários no repo
7. ✅ Tag `v1.0.0-core-refactor` criada

---

## 7. Próximas Fases (Visão)

| Fase | Foco | Dependência |
|------|------|-------------|
| **Fase 2** | Containerização Real (Docker/WSL2/gVisor) | Fase 1 DI container pronto |
| **Fase 3** | Multi-Agent Orchestration | Fase 1 `AgentProtocol` estável |
| **Fase 4** | Plugin System & Marketplace | Fase 1 `ToolRegistry` extensível |
| **Fase 5** | Distributed Tracing & Observability | Fase 1 `EventBus` estruturado |

---

## 8. Aprovação

> **Fase 1 autorizada para planejamento detalhado.**
>
> Início sugerido: **2026-12-08** (Sprint 1)
>
> Branch: `feat/core-refactor-phase1` a partir de `fix/sandbox-hardening-v1` @ `da6ed5f`
>
> **Preservação garantida:** Todos backups, testes, relatórios e código da Fase 0 mantidos intactos.

---

**Documento gerado automaticamente como parte do encerramento da Fase 0.**  
`SKYNET-PHASE1-PLAN-20261207`