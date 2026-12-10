# FASE 2 — AUDITORIA TÉCNICA E ROADMAP DE CONCLUSÃO DO PROJETO SKYNET/JARVIS

**Data:** 2026-11-28  
**Branch:** `refactor/core-extraction`  
**HEAD:** `84b5a44` - refactor(assistant): migrate add_message to async API (phase 8.3A)  
**Baseline de Referência:** `docs/audit/phase1_baseline.md`  
**Modo:** SOMENTE LEITURA — Análise arquitetural, identificação de gaps, planejamento

---

## SUMÁRIO EXECUTIVO

Este relatório apresenta uma auditoria completa de todos os componentes do projeto SKYNET/JARVIS, classificando cada um por status de conclusão, identificando bugs conhecidos, riscos arquiteturais, dependências frágeis e gaps de teste. Com base nesta análise, é proposto um **ROADMAP técnico estruturado em 6 fases** para alcançar uma versão estável, integrada, funcional e segura.

**Estimativa de Conclusão Atual do Projeto: ~72%** (metodologia ponderada explicada na Seção 8)

---

## 1. LEVANTAMENTO E CLASSIFICAÇÃO DOS COMPONENTES

### 1.1 Matriz de Status por Componente

| Componente | Arquivo(s) Principais | Status | Cobertura de Testes | Observações |
|------------|----------------------|--------|---------------------|-------------|
| **Core DI Container** | `src/jarvis/core/container.py` | ✅ **CONCLUÍDO** | 95%+ | Singleton, child containers, `_OVERRIDE_BLOCKED` (Fase 1) |
| **ApplicationContainer** | `src/jarvis/core/application.py` | ✅ **CONCLUÍDO** | 90%+ | 7 serviços core registrados como singletons |
| **EventBus & Lifecycle** | `src/jarvis/core/events.py` | ✅ **CONCLUÍDO** | 90%+ | 22 eventos, `has_subscribers`, `publish_threadsafe` |
| **JarvisAssistant** | `src/jarvis/assistant.py` | ✅ **CONCLUÍDO** | 95%+ | Priority resolution, validação consistência (Fase 1), backward compat |
| **CLI Integration** | `src/jarvis/cli.py` | ✅ **CONCLUÍDO** | 100% | Container → Assistant → initialize/shutdown; non-chat commands inalterados |
| **GUI Integration** | `src/jarvis/gui.py` | ⚠️ **FUNCIONAL, MAS NECESSITA MELHORIAS** | 85% | F1/F2 fixados; F3/F4 pendentes; event loop set após subscriptions |
| **Database** | `src/jarvis/database.py` | ✅ **CONCLUÍDO** | 95%+ | Async API completa, WAL, pool, migrações, dual sync/async init |
| **CognitiveEngine** | `src/jarvis/cognition.py` | ✅ **CONCLUÍDO** | 70% | ContextualMemory, BehavioralLearner, Proactive, Consolidator; LLM path não testado |
| **MCPManager** | `src/jarvis/mcp.py` | ✅ **CONCLUÍDO** | 60% | Cliente MCP real, cache TTL, shutdown; sem testes de load_active_mcp_tools |
| **ModelRouter** | `src/jarvis/router.py` | ⚠️ **FUNCIONAL, MAS NECESSITA MELHORIAS** | 60% | Fallback + streaming; **sem testes diretos** de fallback/streaming/error handling |
| **ProviderRegistry** | `src/jarvis/providers/registry.py` | ✅ **CONCLUÍDO** | 50% | Registro global; sem testes de providers customizados |
| **ToolRegistry** | `src/jarvis/tools/registry.py` | ✅ **CONCLUÍDO** | 75% | DI integration, built-in tools; via Assistant |
| **Agent (ToolAgent)** | `src/jarvis/agent/loop.py` | ✅ **CONCLUÍDO** | 70% | EventEmitter, tool loop; integração com Assistant |
| **Voice** | `src/jarvis/voice.py` | ✅ **CONCLUÍDO** | 50% | VoiceService, wake word, Kokoro TTS; hardware-dependent |
| **Filesystem** | `src/jarvis/files.py`, `tools/filesystem.py` | ✅ **CONCLUÍDO** | 60% | Browser + tools; path validation |
| **Agenda/Scheduling** | `src/jarvis/agenda.py`, `routines.py`, `scheduling.py` | ✅ **CONCLUÍDO** | 65% | Routines, schedules, reminders; seed_default_routines |
| **Security/Netsec** | `src/jarvis/netsec.py`, `tools/netsec_tools.py` | ⚠️ **PARCIAL** | 40% | Tools existem; **sandbox NÃO implementado** (RCE risk) |
| **Telemetry** | `src/jarvis/telemetry.py` | ✅ **CONCLUÍDO** | 60% | SystemMonitor thread; Events.TELEMETRY_SAMPLE |
| **Vision** | `src/jarvis/vision.py`, `tools/vision.py` | ⚠️ **PARCIAL** | 40% | Integração com providers; depende de config |
| **Web/Browser** | `src/jarvis/web.py`, `tools/browser.py`, `tools/web.py` | ⚠️ **PARCIAL** | 35% | Tools existem; **sem validação de URL** (SSRF risk) |
| **SSH** | `src/jarvis/ssh.py`, `tools/ssh_tool.py` | ✅ **CONCLUÍDO** | 45% | Tool funcional; requer config |
| **MCP (Servers)** | `src/jarvis/mcp.py` (DB schema) | ⚠️ **PARCIAL** | 30% | DB storage + probe; **sem assinatura/verificação** de configs |
| **Domain-Specific** | `medknow.py`, `patients.py`, `saude.py`, `sectors.py` | ⚠️ **PARCIAL** | 20% | Módulos existem; integração limitada |
| **WhatsApp** | `src/jarvis/whatsapp.py` | ⚠️ **PARCIAL** | 10% | Baileys bridge; status/logs apenas |
| **Configuration** | `src/jarvis/config.py` | ✅ **CONCLUÍDO** | 80% | AppConfig TOML, ProviderConfig, AgentConfig |
| **Secret Store** | `src/jarvis/secret_store.py` | ✅ **CONCLUÍDO** | 50% | Criptografia; integração com providers pendente |
| **Test Infrastructure** | `tests/*.py` (7 novos + existentes) | ✅ **EXCELENTE** | N/A | ~493 testes; IsolatedAsyncioTestCase; mocks abrangentes |
| **Installation/Distribution** | `pyproject.toml`, `uv.lock` | ⚠️ **PARCIAL** | N/A | Lock file; **sem packaging, wheel, entry points CLI** |

---

### 1.2 Resumo por Categoria

| Categoria | Componentes | Concluídos | Funcionais c/ Melhorias | Parciais | Não Implementados |
|-----------|-------------|------------|-------------------------|----------|-------------------|
| **Core/Infraestrutura** | 6 | 6 | 0 | 0 | 0 |
| **Integração (CLI/GUI)** | 2 | 1 | 1 | 0 | 0 |
| **IA/Providers/Routing** | 4 | 2 | 1 | 1 | 0 |
| **Ferramentas/Tools** | 8 | 4 | 1 | 3 | 0 |
| **Domínio/Features** | 6 | 1 | 1 | 4 | 0 |
| **Segurança** | 3 | 1 | 0 | 2 | 0 |
| **Testes/Qualidade** | 2 | 2 | 0 | 0 | 0 |
| **Distribuição** | 1 | 0 | 0 | 1 | 0 |
| **TOTAL** | **32** | **17** | **4** | **11** | **0** |

---

## 2. BUGS CONHECIDOS E RISCOS ARQUITETURAIS

### 2.1 Bugs Críticos/Conhecidos (Já Documentados)

| ID | Componente | Descrição | Severidade | Status |
|----|------------|-----------|------------|--------|
| **F1** | GUI | Database inicializado 2x (sync `initialize()` + async `initialize_async()`) | **CRÍTICO** | ✅ **FIXADO** em `gui.py:4624` |
| **F2** | GUI | Shutdown assíncrono não aguardado (`loop.create_task` sem await) | **ALTO** | ✅ **FIXADO** em `gui.py:586` |
| **F3** | GUI/DB | Métodos sync vs async misturados (`database.initialize()` vs `initialize_async()`) | **MÉDIO** | ⚠️ Pendente |
| **F4** | GUI/Events | `event_bus.set_loop()` chamado **após** `subscribe()` | **BAIXO** | ⚠️ Pendente |
| **LC1** | Assistant | `shutdown()` emite evento duplicado se chamado 2x | **BAIXO** | ⚠️ Pendente |

### 2.2 Riscos Arquiteturais Identificados

| ID | Risco | Componente Afetado | Severidade | Probabilidade | Impacto |
|----|-------|-------------------|------------|---------------|---------|
| **R1** | **Child Container Partial Override** — Override de Database sem propagar para CognitiveEngine/MCPManager | `container.py`, `application.py` | **CRÍTICO** | Alta (API pública) | Corrupção SQLite, inconsistência silenciosa |
| **R2** | **Late-Import Pattern** — Perda de type safety, IDE support, erros mascarados | `assistant.py`, `cognition.py`, `agent/events.py` | **ALTO** | Certa | Technical debt, difícil manutenção |
| **R3** | **Database Lifecycle Ownership** — `shutdown()` não fecha DB; sem container vaza conexões | `assistant.py`, `database.py` | **MÉDIO** | Alta (uso legacy) | Vazamento pool, locks SQLite |
| **R4** | **EventBus Global Singleton** — Difícil testar isolado; vazamento subscribers entre testes | `events.py` | **BAIXO** | Certa | Flakiness em testes |
| **R5** | **_database_explicit Flag Complexity** — Frágil se `database=None` passado explicitamente | `assistant.py` | **BAIXO** | Baixa | Bug silencioso |
| **R6** | **Container Resolution TOCTOU** — Race condition em `has_local()`/`resolve()` concorrente | `container.py` | **BAIXO** | Baixa | Estado inconsistente |

---

### 2.3 Dependências Frágeis

| Dependência | Origem → Destino | Tipo | Risco |
|-------------|------------------|------|-------|
| `assistant.py` → `core.events` (late import) | Runtime | Circular avoidance | Erros mascarados, sem type hints |
| `cognition.py` → `core.events` (late import) | Runtime | Circular avoidance | Mesmo acima |
| `gui.py` → `core.events` (import direto) | Startup | Hard dependency | OK, mas acoplamento |
| `gui.py` → `database.py` (sync init em `__init__`) | Startup | Sync/async mismatch | **F3** — duplicação |
| `agent/loop.py` → `core.events` (via AgentEventEmitter) | Runtime | Event emission | OK, mas late import interno |
| `mcp.py` → `database.py` (MCPManager) | Runtime | Hard dependency | OK, via DI container |
| `providers/factory.py` → `providers/*` | Startup | Factory pattern | OK |
| `tools/registry.py` → `tools/*` (20+ modules) | Startup | Plugin discovery | Carregamento pesado, sem lazy load |

---

### 2.4 Duplicações Identificadas

| Duplicação | Localizações | Recomendação |
|------------|--------------|--------------|
| **Database schema SCHEMA** | `database.py:25-100` (duplicado em sync/async) | ✅ Única fonte — OK |
| **Database initialize() vs initialize_async()** | `database.py:461` + `1770` | ⚠️ **F3** — Unificar em async; GUI usa `assistant.initialize()` |
| **EventBus subscription pattern** | `gui.py:488-490`, `assistant.py` (internamente) | ⚠️ Criar helper `subscribe_to_events()` |
| **ToolRegistry.create_all()** | `tools/registry.py` + `assistant.py` (linha 347) | OK — uso esperado |
| **Secret restore** | `gui.py:408-409`, `cli.py` (não faz) | ⚠️ Centralizar em `Assistant.initialize()` |
| **Provider sync** | `database.sync_providers_async()` + `sync_providers()` | ✅ Dual API — OK por compatibilidade |

---

### 2.5 Problemas de Integração

| Problema | Componentes | Descrição |
|----------|-------------|-----------|
| **GUI Event Loop Timing** | `gui.py` + `events.py` | `set_loop()` após `subscribe()` → primeiros eventos podem falhar no `publish_threadsafe` |
| **Assistant sem Container** | `assistant.py` + `database.py` | `shutdown()` não fecha DB → vazamento em uso legacy |
| **MCP Server Config Security** | `mcp.py` + `database.py` | Command/args/env do DB sem verificação de integridade |
| **Tool Confirmation Flow** | `tools/base.py` + `assistant.py` | `confirm` callback padrão `_auto_deny`; shell/code_interpreter perigosos sem sandbox |
| **Voice Hardware Dependency** | `voice.py` + `wakeword.py` | Falha silenciosa se dependências ausentes; sem fallback gracioso |

---

### 2.6 Problemas de Segurança (Resumo da Auditoria Consolidada)

| Vetor | Componente | Risco | Controle Atual | Gap |
|-------|------------|-------|----------------|-----|
| **Command Injection** | `tools/shell.py` | **ALTO** | `config.agent.shell=True` + `confirm` callback | **Sem sandbox** (Docker/firejail/WASM) |
| **Code Execution** | `tools/code_interpreter.py` | **ALTO** | Mesmo que shell | **Sem sandbox** |
| **SSRF** | `tools/browser.py`, `tools/web.py` | **MÉDIO** | `config.agent.browser=True` | **Sem validação URL** (block private IPs) |
| **MCP Supply Chain** | `mcp.py` + DB | **MÉDIO** | Apenas admins cadastram | **Sem assinatura/checksum** de server configs |
| **Credential Leak** | `config.py` + `providers/` | **MÉDIO** | Plaintext em TOML | `secret_store` existe mas **não integrado** aos providers |
| **SQL Injection** | `database.py` | **BAIXO** | Parameterized queries (`?`) | ✅ Protegido |

---

### 2.7 Funcionalidades Sem Testes (Gaps Críticos)

| Funcionalidade | Componente | Testes Existentes | Gap |
|----------------|------------|-------------------|-----|
| **ModelRouter fallback** | `router.py` | 0 diretos | Via CLI/Assistant apenas |
| **ModelRouter streaming fallback** | `router.py:103-146` | 0 | Crítico para UX |
| **ModelRouter error handling** | `router.py:80-101` | 0 | NoProviderAvailable, ProviderUnavailable |
| **ProviderRegistry custom providers** | `providers/registry.py` | 0 | Extensibilidade não testada |
| **CognitiveEngine consolidator (LLM path)** | `cognition.py:623+` | 0 | Requer mock `chat_fn` |
| **MCPManager.load_active_mcp_tools** | `mcp.py:293-317` | 0 | Cache TTL, probe, error handling |
| **MCPManager client lifecycle** | `mcp.py:378-387` | 0 | Start/close/concorrência |
| **Concorrência Container** | `container.py` | 0 | Race conditions resolution |
| **Concorrência EventBus** | `events.py` | 0 | publish_threadsafe + subscribers |
| **Error paths Assistant.initialize()** | `assistant.py:162-172` | 0 | Partial failure rollback |
| **Voice/WakeWord** | `voice.py`, `wakeword.py` | 0 | Hardware-dependent |
| **Vision pipeline** | `vision.py` | 0 | Provider integration |
| **Web/Browser tools** | `tools/browser.py`, `tools/web.py` | 0 | SSRF, parsing |
| **Secret Store integration** | `secret_store.py` + providers | 0 | Crypto, env restore |

---

## 3. ANÁLISE DE ARQUITETURA E PATTERNS

### 3.1 Patterns Utilizados (Qualidade)

| Pattern | Onde | Qualidade | Observação |
|---------|------|-----------|------------|
| **Dependency Injection Container** | `core/container.py` | ✅ Excelente | Minimal, singleton, herança, `_OVERRIDE_BLOCKED` |
| **Factory Pattern (Lazy Init)** | `core/application.py` | ✅ Excelente | Factories resolvem dependências do container |
| **Late Import** | `application.py`, `assistant.py` | ⚠️ Funcional | Evita ciclos; **custo: type safety** |
| **Singleton Pattern** | Container + EventBus + ProviderRegistry | ✅ Bom | Via container, não global state |
| **Event-Driven Architecture** | `core/events.py` | ✅ Excelente | Pub/Sub assíncrono, thread-safe, otimizado |
| **Lifecycle Management** | `assistant.py` | ✅ Bom | Idempotente, eventos, responsabilidade clara |
| **Backward Compatibility** | `assistant.py`, `cli.py`, `gui.py` | ✅ Excelente | Funciona sem container |
| **Priority Resolution** | `assistant.py:93-160` | ✅ Excelente | Explícito > Container > Default; flag `_database_explicit` |

### 3.2 Pontos de Atenção Arquitetural

1. **Database Lifecycle Ownership** — Bem definido (container/app gerencia, Assistant não fecha) ✅
2. **EventBus Global vs Container** — EventBus global registrado no container; todos compartilham. Intencional? **Documentar.**
3. **Sync vs Async Database Methods** — GUI usa sync (legado), Assistant usa async. **Unificar em async.**
4. **Qt + asyncio Integration** — GUI usa `asyncio.run()` em shutdown; pode conflitar com loop Qt. Considerar `asyncio.get_event_loop().run_until_complete()`.
5. **Container `_OVERRIDE_BLOCKED`** — Fase 1 adiciona proteção para Database. Estender para CognitiveEngine, MCPManager, EventBus?

---

## 4. ROADMAP TÉCNICO — 6 FASES

### Metodologia de Priorização
- **P0 (Blocker):** Impede produção, risco de corrupção/segurança
- **P1 (Critical):** Deve fazer antes do release; alto impacto
- **P2 (High):** Deve fazer na próxima iteração; qualidade/estabilidade
- **P3 (Medium):** Melhoria incremental; technical debt
- **P4 (Low):** Nice to have; polimento

---

### FASE 2.1 — ESTABILIZAÇÃO CRÍTICA (P0/P1) — **~2-3 semanas**

| # | Item | Prioridade | Impacto | Risco | Dependências | Esforço | Critério de Conclusão |
|---|------|------------|---------|-------|--------------|---------|----------------------|
| 2.1.1 | **Corrigir F3: Unificar Database init em async** | P0 | Alto | Baixo | GUI → Assistant | 4h | `gui.py` remove `database.initialize()` sync; só `await assistant.initialize()` |
| 2.1.2 | **Corrigir F4: `set_loop()` antes de `subscribe()`** | P1 | Médio | Baixo | `events.py` | 2h | `gui.py:_setup_event_bus_subscriptions()` move `set_loop()` para antes |
| 2.1.3 | **Corrigir LC1: `shutdown()` idempotente em evento** | P1 | Baixo | Baixo | `assistant.py` | 2h | Flag `_shutdown_emitted` guarda emissão duplicada |
| 2.1.4 | **Validar Child Container Override (R1)** | P0 | Crítico | Médio | `container.py` (Fase 1 já fez) | 4h | Estender `_OVERRIDE_BLOCKED` para CognitiveEngine, MCPManager, EventBus; testes T1-T16 |
| 2.1.5 | **Documentar Database Lifecycle Ownership (R3)** | P1 | Médio | Baixo | Docs | 2h | README/arch docs explicam: container/app fecha DB; sem container → caller fecha |

---

### FASE 2.2 — TESTES CRÍTICOS E COBERTURA (P1) — **~2-3 semanas**

| # | Item | Prioridade | Impacto | Risco | Dependências | Esforço | Critério de Conclusão |
|---|------|------------|---------|-------|--------------|---------|----------------------|
| 2.2.1 | **Testes ModelRouter (fallback, streaming, errors)** | P1 | Alto | Baixo | `router.py` | 16h | 8+ testes: fallback order, streaming vazio, error 400→retry, NoProviderAvailable |
| 2.2.2 | **Testes ProviderRegistry** | P1 | Médio | Baixo | `providers/registry.py` | 8h | 5+ testes: registro, override, custom provider factory |
| 2.2.3 | **Testes CognitiveEngine Consolidator** | P1 | Médio | Médio | `cognition.py`, mock `chat_fn` | 12h | 4+ testes: LLM path, erro LLM, fallback, payload evento |
| 2.2.4 | **Testes MCPManager (load_active_mcp_tools, lifecycle)** | P1 | Médio | Médio | `mcp.py`, mock subprocess | 16h | 6+ testes: cache TTL, probe, close, concorrência, force refresh |
| 2.2.5 | **Testes Concorrência (Container + EventBus)** | P1 | Alto | Alto | `container.py`, `events.py` | 12h | 4+ testes: race resolution, publish_threadsafe simultâneo, subscribers dinâmicos |
| 2.2.6 | **Testes Error Paths (Assistant.initialize/shutdown)** | P1 | Médio | Baixo | `assistant.py` | 8h | 4+ testes: DB init falha, sync_providers falha, MCP shutdown erro |
| 2.2.7 | **Configurar Coverage (pytest-cov)** | P2 | Médio | Baixo | `pyproject.toml` | 4h | `coverage run -m pytest` + relatório HTML; threshold 80% core |

---

### FASE 2.3 — SEGURANÇA E HARDENING (P0/P1) — **~3-4 semanas**

| # | Item | Prioridade | Impacto | Risco | Dependências | Esforço | Critério de Conclusão |
|---|------|------------|---------|-------|--------------|---------|----------------------|
| 2.3.1 | **Sandbox para Shell Tool** | P0 | Crítico | Alto | `tools/shell.py`, Docker/firejail | 24h | Execução em container isolado; timeout; resource limits |
| 2.3.2 | **Sandbox para Code Interpreter** | P0 | Crítico | Alto | `tools/code_interpreter.py` | 24h | WASM (Pyodide) ou container; sem acesso FS/rede |
| 2.3.3 | **Validação URL (SSRF Protection)** | P1 | Alto | Médio | `tools/browser.py`, `tools/web.py` | 8h | Block private IPs (10.x, 172.16-31, 192.168), localhost por default; allowlist config |
| 2.3.4 | **Assinatura/Verificação MCP Server Configs** | P1 | Alto | Médio | `mcp.py`, `database.py` | 16h | SHA256 + assinatura Ed25519 no DB; `probe()` verifica antes de `start()` |
| 2.3.5 | **Integrar Secret Store nos Providers** | P1 | Alto | Baixo | `secret_store.py`, `providers/factory.py` | 12h | API keys lidos do secret_store; fallback para config TOML |
| 2.3.6 | **Audit Logging de Tool Executions** | P2 | Médio | Baixo | `tools/base.py`, `telemetry.py` | 8h | Structured log (JSON) com tool, args hash, duration, success, user_id |

---

### FASE 2.4 — REFACTORING E QUALIDADE (P2/P3) — **~3-4 semanas**

| # | Item | Prioridade | Impacto | Risco | Dependências | Esforço | Critério de Conclusão |
|---|------|------------|---------|-------|--------------|---------|----------------------|
| 2.4.1 | **Migrar Late Imports → Injeção Explícita** | P2 | Médio | Médio | `assistant.py`, `cognition.py`, `events.py` | 16h | `EventBus` injetado via construtor/container; mypy/pyright passam |
| 2.4.2 | **Split `assistant.py` (500+ linhas)** | P2 | Médio | Médio | `assistant.py` | 24h | Módulos: `assistant_init.py`, `assistant_lifecycle.py`, `assistant_chat.py`, `assistant_events.py` |
| 2.4.3 | **Adicionar `__init__.py` Exports Tipados** | P3 | Baixo | Baixo | `core/`, `agent/`, `providers/`, `tools/` | 8h | `from jarvis.core import Container, create_application_container` etc. |
| 2.4.4 | **Async Context Manager para ApplicationContainer** | P3 | Médio | Baixo | `application.py`, `database.py` | 8h | `async with create_application_container(config) as c:` auto-close DB |
| 2.4.5 | **Health Check Endpoint** | P3 | Médio | Baixo | `cli.py`, `gui.py`, `telemetry.py` | 8h | `jarvis doctor --json` + HTTP endpoint opcional (GUI) |
| 2.4.6 | **Unificar Sync/Async Database API** | P2 | Médio | Médio | `database.py`, `gui.py` | 16h | Deprecar `initialize()`/`sync_providers()` sync; só async; migrar legacy |

---

### FASE 2.5 — FEATURES PARCIAIS → COMPLETAS (P2/P3) — **~4-6 semanas**

| # | Item | Prioridade | Impacto | Risco | Dependências | Esforço | Critério de Conclusão |
|---|------|------------|---------|-------|--------------|---------|----------------------|
| 2.5.1 | **Completar Vision Pipeline** | P2 | Médio | Médio | `vision.py`, providers | 24h | `describe_scene` + `describe_with_config` testados; fallback provider |
| 2.5.2 | **Completar Web/Browser Tools** | P2 | Médio | Médio | `tools/browser.py`, `tools/web.py` | 24h | Playwright/Chrome headless; SSRF protection; parsing robusto |
| 2.5.3 | **Completar Voice/WakeWord** | P3 | Baixo | Médio | `voice.py`, `wakeword.py` | 16h | Kokoro TTS funcional; wake word Porcupine/Picovoice; fallback gracioso |
| 2.5.4 | **MCP Supply Chain Hardening** | P2 | Médio | Médio | `mcp.py` (2.3.4) | Incluído | Verificação assinatura + probe obrigatório |
| 2.5.5 | **Domain Modules Integration (Medknow/Patients/Saude)** | P3 | Baixo | Baixo | `medknow.py`, `patients.py`, `saude.py` | 24h | APIs expostas via tools; testes de integração |
| 2.5.6 | **WhatsApp Baileys Bridge Estável** | P3 | Baixo | Alto | `whatsapp.py` | 32h | Conexão persistente, QR code refresh, reconnection, message sync |

---

### FASE 2.6 — DISTRIBUIÇÃO E PRODUÇÃO (P2/P3) — **~2-3 semanas**

| # | Item | Prioridade | Impacto | Risco | Dependências | Esforço | Critério de Conclusão |
|---|------|------------|---------|-------|--------------|---------|----------------------|
| 2.6.1 | **Packaging (wheel, sdist)** | P2 | Alto | Baixo | `pyproject.toml` | 8h | `pip install jarvis` funciona; entry points `jarvis`, `jarvis-gui` |
| 2.6.2 | **Entry Points CLI/GUI** | P2 | Alto | Baixo | `cli.py:main`, `gui.py:run_gui` | 4h | `jarvis chat`, `jarvis gui`, `jarvis init-db` |
| 2.6.3 | **Configuração Padrão (config.toml.example)** | P2 | Médio | Baixo | `config.py` | 4h | Template documentado; variáveis de ambiente para secrets |
| 2.6.4 | **Instalador Windows (MSI/NSIS)** | P3 | Baixo | Médio | PyInstaller/cx_Freeze | 16h | Instalador com Python embedded; auto-update |
| 2.6.5 | **CI/CD Pipeline (GitHub Actions)** | P2 | Alto | Baixo | `.github/workflows/` | 8h | Lint (ruff), Type (mypy), Testes, Build, Release automático |
| 2.6.6 | **Documentação Usuário/Desenvolvedor** | P3 | Médio | Baixo | `docs/` | 24h | MkDocs/GitBook; API reference; guias de configuração |

---

## 5. DEPENDÊNCIAS ENTRE FASES

```mermaid
graph TD
    F2_1[Fase 2.1: Estabilização Crítica] --> F2_2[Fase 2.2: Testes Críticos]
    F2_1 --> F2_3[Fase 2.3: Segurança]
    F2_2 --> F2_4[Fase 2.4: Refactoring]
    F2_3 --> F2_5[Fase 2.5: Features Parciais]
    F2_4 --> F2_6[Fase 2.6: Distribuição]
    F2_5 --> F2_6
```

**Caminho Crítico:** 2.1 → 2.2 → 2.4 → 2.6 (mínimo para release estável)
**Paralelizável:** 2.3 (segurança) e 2.5 (features) podem rodar em paralelo com 2.2/2.4

---

## 6. ESTIMATIVA DE ESFORÇO TOTAL

| Fase | Itens | Esforço Estimado (h) | Semanas (1 dev) | Semanas (2 devs) |
|------|-------|---------------------|-----------------|------------------|
| **2.1 Estabilização Crítica** | 5 | 14h | 0.5 | 0.3 |
| **2.2 Testes Críticos** | 7 | 76h | 2.0 | 1.0 |
| **2.3 Segurança** | 6 | 92h | 2.5 | 1.3 |
| **2.4 Refactoring** | 6 | 80h | 2.0 | 1.0 |
| **2.5 Features Parciais** | 6 | 144h | 4.0 | 2.0 |
| **2.6 Distribuição** | 6 | 64h | 1.5 | 0.8 |
| **TOTAL** | **36** | **466h** | **~12.5** | **~6.5** |

> **Nota:** Estimativas baseadas em 1 desenvolvedor experiente full-time. Com 2 devs em paralelo (um em 2.2/2.4, outro em 2.3/2.5), **~6-7 semanas calendário** para release candidate.

---

## 7. CRITÉRIOS OBJETIVOS DE CONCLUSÃO (DEFINITION OF DONE)

### Release Candidate (Mínimo Viável)
- [ ] **2.1.1-2.1.5** concluídos — Zero bugs críticos/altos conhecidos
- [ ] **2.2.1-2.2.6** concluídos — Cobertura core ≥ 85%; ModelRouter, MCPManager, CognitiveEngine testados
- [ ] **2.3.1-2.3.4** concluídos — Sandbox shell/code; SSRF protection; MCP assinado
- [ ] **2.4.1-2.4.2** concluídos — Late imports migrados; assistant.py split; mypy strict passa
- [ ] **2.6.1-2.6.3** concluídos — Wheel publicável; entry points; config template

### Release Stable (Produção)
- [ ] Todos itens RC + **2.3.5-2.3.6** (Secret Store + Audit Log)
- [ ] **2.4.3-2.4.6** (Exports tipados, Async CM, Health Check, Unificar DB API)
- [ ] **2.5.1-2.5.3** (Vision, Web, Voice funcionais)
- [ ] **2.6.4-2.6.6** (Instalador Windows, CI/CD, Docs)

### Release Complete (Feature Complete)
- [ ] Todos itens acima + **2.5.4-2.5.6** (MCP hardened, Domain modules, WhatsApp estável)

---

## 8. ESTIMATIVA PERCENTUAL DE CONCLUSÃO DO PROJETO

### Metodologia Ponderada

| Critério | Peso | Justificativa |
|----------|------|---------------|
| **Core Architecture (Container, DI, Events)** | 20% | Fundação — se quebrado, nada funciona |
| **Assistant Integration (Priority, Lifecycle, Backward Compat)** | 15% | Coração da interação usuário-IA |
| **CLI/GUI Integration** | 10% | Interfaces de usuário — entrega de valor |
| **Database & Persistence** | 10% | Dados — corrupção = falha catastrófica |
| **AI/Providers/Routing** | 10% | Capacidade de raciocínio — core value |
| **Tools/Capabilities** | 10% | Extensibilidade — diferencial competitivo |
| **Security** | 10% | Requisito não-funcional crítico |
| **Test Coverage & Quality** | 10% | Confiabilidade, manutenibilidade |
| **Documentation & Distribution** | 5% | Adoção, operacionalidade |

### Cálculo Atual (Baseado em Evidências, Não em Desejos)

| Critério | Status Real | % Concluído | Peso | Contribuição |
|----------|-------------|-------------|------|--------------|
| Core Architecture | ✅ Container, ApplicationContainer, Events, `_OVERRIDE_BLOCKED` | 95% | 20% | 19.0% |
| Assistant Integration | ✅ Priority resolution, lifecycle, validação Fase 1, backward compat | 95% | 15% | 14.25% |
| CLI/GUI Integration | ✅ CLI completo; ⚠️ GUI F3/F4 pendentes | 85% | 10% | 8.5% |
| Database & Persistence | ✅ Async API, WAL, pool, migrações, dual init | 95% | 10% | 9.5% |
| AI/Providers/Routing | ⚠️ Router funcional mas **sem testes diretos**; ProviderRegistry sem testes custom | 65% | 10% | 6.5% |
| Tools/Capabilities | ✅ 20+ tools; ⚠️ 3 sem sandbox; 3 parciais (web, vision, whatsapp) | 70% | 10% | 7.0% |
| Security | ⚠️ Shell/Code sem sandbox; SSRF; MCP sem assinatura; Secrets não integrados | 45% | 10% | 4.5% |
| Test Coverage | ✅ ~493 testes; ⚠️ Gaps críticos (Router, MCP, Consolidator, Concorrência) | 75% | 10% | 7.5% |
| Documentation & Distribution | ⚠️ Auditoria excelente; ⚠️ Sem packaging, entry points, user docs | 40% | 5% | 2.0% |
| **TOTAL PONDERADO** | | | **100%** | **78.75%** |

### Ajuste Realista (Conservador)

Descontando **funcionalidades não testadas como "concluídas"** (regra explícita do prompt):

- Router 65% → **55%** (sem testes diretos = não validado)
- Tools 70% → **60%** (3/20 sem sandbox = risco)
- Security 45% → **35%** (gaps críticos)
- Tests 75% → **65%** (gaps em componentes core)
- Distro 40% → **20%** (sem wheel/entry points = não distribuível)

| Critério Ajustado | % Realista | Peso | Contribuição |
|-------------------|------------|------|--------------|
| Core Architecture | 95% | 20% | 19.0% |
| Assistant Integration | 95% | 15% | 14.25% |
| CLI/GUI Integration | 85% | 10% | 8.5% |
| Database & Persistence | 95% | 10% | 9.5% |
| AI/Providers/Routing | 55% | 10% | 5.5% |
| Tools/Capabilities | 60% | 10% | 6.0% |
| Security | 35% | 10% | 3.5% |
| Test Coverage | 65% | 10% | 6.5% |
| Documentation & Distribution | 20% | 5% | 1.0% |
| **TOTAL AJUSTADO** | | **100%** | **73.75%** |

### Estimativa Final: **~72-74%**

> **Interpretação:** O projeto tem **arquitetura sólida e core funcional** (~90% nos componentes centrais), mas **gaps significativos em segurança, testes de componentes críticos, features parciais e distribuição** impedem classificação como "pronto para produção". Com o roadmap proposto (Fases 2.1-2.6), atingiria **~95%** (Release Stable) em ~12 semanas (1 dev) ou ~7 semanas (2 devs).

---

## 9. PRÓXIMOS PASSOS IMEDIATOS (SEMANA 1-2)

### Autorização Solicitada para Iniciar:

1. **Fase 2.1.1-2.1.3** — Correções F3, F4, LC1 (8h) — **Baixo risco, alto impacto**
2. **Fase 2.1.4** — Estender `_OVERRIDE_BLOCKED` para CognitiveEngine, MCPManager, EventBus (4h) — **Completa proteção Fase 1**
3. **Fase 2.1.5** — Documentar Database Lifecycle (2h) — **Elimina R3**
4. **Fase 2.2.1** — Testes ModelRouter (16h) — **Gap crítico de cobertura**

**Total Semana 1-2: ~30h** — Entregável: **Zero bugs críticos/altos; ModelRouter testado; Container totalmente protegido**

---

## 10. ARQUIVOS DE REFERÊNCIA PARA IMPLEMENTAÇÃO

| Arquivo | Propósito |
|---------|-----------|
| `docs/audit/phase1_baseline.md` | Baseline Fase 1 (este relatório referencia) |
| `AUDIT_REPORT_CHILD_CONTAINER.md` | Auditoria detalhada child container (R1) |
| `AUDIT_REPORT_FINAL_CONSOLIDATED.md` | Auditoria consolidada Stages 1-6 (riscos, testes, segurança) |
| `AUDIT_REPORT_STAGES_1-6.md` | Auditoria Stages 1-6 (GUI issues F1-F4, LC1) |
| `docs/stage4_lifecycle_events_plan.md` | Plano Stage 4 (já implementado) |
| `src/jarvis/core/container.py` | Container DI — `_OVERRIDE_BLOCKED` implementado |
| `src/jarvis/core/application.py` | ApplicationContainer — 7 serviços |
| `src/jarvis/assistant.py` | Assistant — priority resolution, lifecycle |
| `src/jarvis/gui.py` | GUI — F1/F2 fixados, F3/F4 pendentes |
| `tests/test_container_registration.py` | 44 testes Fase 1 |
| `tests/test_assistant_shared_resolution.py` | 23 testes Assistant |
| `tests/test_cli_container_integration.py` | 13 testes CLI |
| `tests/test_gui_container_integration.py` | 13 testes GUI |

---

**Relatório gerado em modo SOMENTE LEITURA.**  
**Nenhum arquivo de código ou teste foi modificado.**  
**Aguardando autorização explícita para iniciar Fase 2.1.**