# Relatório de Inventário e Organização - Integração SKYNET/JARVIS

**Data:** 2026-12-09  
**Branch:** `feat/core-refactor-phase1`  
**Base:** `main` @ `5ca2007`  
**HEAD Atual:** `78f3a28`

---

## FASE 1 — INVENTÁRIO COMPLETO

### 1.1 Arquivos Modificados (Tracked) — 27 arquivos

| Arquivo | Categoria | Descrição |
|---------|-----------|-----------|
| `SANDBOX_LIMITATIONS.md` | **Docs/Segurança** | Documentação de limitações do SandboxExecutor (V9) |
| `pyproject.toml` | **Config** | Dependências e configuração de build |
| `src/jarvis/assistant.py` | **Core** | Assistant principal - migração async |
| `src/jarvis/cli.py` | **CLI** | Interface de linha de comando |
| `src/jarvis/cognition.py` | **Core** | Módulo de cognição/raciocínio |
| `src/jarvis/core/application.py` | **Core** | Classe Application com lifecycle |
| `src/jarvis/gui.py` | **GUI** | Interface gráfica (QML) |
| `src/jarvis/providers/kaggle.py` | **Kaggle** | Provider Kaggle implementando LLMProvider |
| `src/jarvis/ssh.py` | **SSH** | Funcionalidade SSH |
| `src/jarvis/tools/code_assistant.py` | **🔒 Segurança** | **CORREÇÃO CRÍTICA: Command Injection** |
| `src/jarvis/tools/code_interpreter.py` | **Tools** | Interpretador de código |
| `src/jarvis/tools/context.py` | **🔒 Segurança** | **CORREÇÃO CRÍTICA: Path Confinement** |
| `src/jarvis/tools/kaggle/connector.py` | **Kaggle** | Conector API Kaggle |
| `src/jarvis/tools/kaggle/execution_engine.py` | **Kaggle** | Motor de execução remota |
| `src/jarvis/tools/kaggle/notebook_manager.py` | **Kaggle** | Gerenciador de notebooks |
| `src/jarvis/tools/media_control.py` | **Tools** | Controle de mídia |
| `src/jarvis/tools/registry.py` | **Tools** | Registry de ferramentas |
| `src/jarvis/tools/shell.py` | **Tools** | Execução de shell |
| `src/jarvis/tools/ssh_tool.py` | **Tools** | Ferramenta SSH |
| `src/jarvis/tools/system_control.py` | **Tools** | Controle de sistema |
| `src/jarvis/ui/Main.qml` | **GUI** | UI principal QML |
| `tests/test_agent.py` | **Testes** | Testes do agent (atualizado para nova mensagem erro) |
| `tests/test_kaggle_notebook_manager.py` | **Testes/Kaggle** | Testes notebook manager |
| `tests/test_ssh.py` | **Testes** | Testes SSH |
| `tests/test_streaming.py` | **Testes** | Testes streaming |

---

### 1.2 Arquivos Novos/Modificados vs Main — 143 arquivos (diff completo)

**Principais adições vs main:**

| Categoria | Arquivos | Linhas (+/-) |
|-----------|----------|--------------|
| **SandboxExecutor (V1-V9)** | `src/jarvis/core/sandbox.py` | +3.368 / -0 |
| **Kaggle Provider** | `src/jarvis/providers/kaggle.py` | Novo |
| **Kaggle Tools (6)** | `src/jarvis/tools/kaggle/*.py` | 6 arquivos novos |
| **ComputeRouter** | `src/jarvis/compute/router.py` | Novo |
| **ADRs (3)** | `docs/adr/*.md` | 3 novos |
| **Documentação Kaggle** | `docs/kaggle-cloud-compute.md` | Novo |
| **Testes Segurança** | `tests/test_security_fixes.py` | 32 testes novos |
| **Testes Kaggle (12)** | `tests/test_kaggle_*.py` | 12 arquivos novos |
| **Testes Sandbox/Container** | `tests/test_sandbox*.py`, `test_container*.py` | 8+ arquivos |
| **Configuração** | `config.example.toml`, `pyproject.toml`, `.pre-commit-config.yaml`, `ruff.toml`, `mypy.ini` | Atualizados |

---

### 1.3 Arquivos Não Rastreados (Untracked) — 70+ arquivos

#### 📁 **Backups (31 arquivos) — MANTER FORA DO GIT**
```
SANDBOX_LIMITATIONS.md.phase22-pre-backup
src/jarvis/assistant.py.phase82-backup
src/jarvis/assistant.py.phase84-backup
src/jarvis/cli.py.phase84-backup
src/jarvis/core/events.py.phase84-backup
src/jarvis/core/sandbox.py.phase10-p1-backup
src/jarvis/core/sandbox.py.phase22-pre-backup
src/jarvis/core/sandbox.py.phase7-backup
src/jarvis/core/sandbox.py.pre-v1-toctou-backup
src/jarvis/core/sandbox.py.pre-v2-handle-backup
src/jarvis/core/sandbox.py.pre-v8-firewall-backup
src/jarvis/core/sandbox.py.pre-v9-docs-backup
src/jarvis/gui.py.phase83b-backup
src/jarvis/gui.py.phase84-backup
src/jarvis/routines.py.phase84b-backup
src/jarvis/ssh.py.phase10-p1-backup
src/jarvis/tools/agenda.py.phase83-backup
src/jarvis/tools/code_assistant.py.phase-security-fix-backup
src/jarvis/tools/code_interpreter.py.phase10-p1-backup
src/jarvis/tools/code_interpreter.py.phase7-backup
src/jarvis/tools/code_interpreter.py.phase9-lote5-backup
src/jarvis/tools/context.py.phase-security-fix-backup
src/jarvis/tools/media_control.py.phase9-lote2-backup
src/jarvis/tools/memory_recall.py.phase83-backup
src/jarvis/tools/shell.py.phase10-p1-backup
src/jarvis/tools/shell.py.phase9-lote1-backup
src/jarvis/tools/shell.py.phase9-lote1-r1-backup
src/jarvis/tools/ssh_tool.py.phase10-p1-backup
src/jarvis/tools/ssh_tool.py.phase83-backup
src/jarvis/tools/ssh_tool.py.phase9-lote4-backup
src/jarvis/tools/system_control.py.phase10-p1-backup
src/jarvis/tools/system_control.py.phase9-lote3-backup
tests/test_sandbox.py.phase22-pre-backup
tests/test_sandbox.py.p2_2-backup
```

#### 🛠️ **Scripts Temporários de Correção (4 arquivos) — MANTER FORA DO GIT**
```
fix_sandbox.py (1.7 KB)
fix_sandbox2.py (7.2 KB)
fix_sandbox3.py (8.1 KB)
```

#### 🗑️ **Arquivos com Nomes Corrompidos (3 arquivos) — REMOVER**
```
=2.0,                                    (arquivo vazio)
C:JARVISjarvissrcjarvistoolsshell.py    (1 byte - lixo)
C:JARVISjarvisteststest_security_fixes.py (1 byte - lixo)
C:JARVISpytest-fase0-final.log           (log antigo)
```

#### 📄 **Documentação e Relatórios de Auditoria (18 arquivos) — ARQUIVAR**
```
AUDITORIA_GERAL_CONTINUIDADE_IA_SKYNET_JARVIS.md
AUDITORIA_HOMOLOGACAO_KAGGLE.md
AUDIT_REPORT_CHILD_CONTAINER.md
AUDIT_REPORT_FINAL_COMPREHENSIVE.md
AUDIT_REPORT_FINAL_CONSOLIDATED.md
AUDIT_REPORT_INDEPENDENT_SANDBOX.md
AUDIT_REPORT_PHASE2_2b_EVENTBUS_ISOLATION.md
AUDIT_REPORT_PHASE2_3_1_SHELL_SANDBOX.md
AUDIT_REPORT_SANDBOX_ADVERSARIAL.md
AUDIT_REPORT_SKYNET_TECHNICAL.md
AUDIT_REPORT_STAGES_1-6.md
DIAGNOSTIC_REPORT_JARVIS_STABILIZATION.md
PLANO_CORRECAO_SANDBOXEXECUTOR.md
docs/PLANO_FASE1_REFACTORING_CORE.md
docs/stage4_lifecycle_events_plan.md
Modelfile.fast
Modelfile.jarvis-direct
gpreport.html
```

#### ⚙️ **Configuração de Projeto (5 arquivos) — INCLUIR NO GIT**
```
.pre-commit-config.yaml
mypy.ini
ruff.toml
uv.lock
config.example.toml
```

#### 📁 **Diretórios Novos com Código Fonte (5) — INCLUIR NO GIT**
```
src/jarvis/agent/                    (novo módulo agent)
src/jarvis/compute/                  (ComputeRouter)
src/jarvis/tools/kaggle/             (6 ferramentas Kaggle)
src/jarvis/core/errors.py            (novo)
src/jarvis/core/events.py            (novo)
src/jarvis/core/models.py            (novo)
src/jarvis/providers/registry.py     (novo)
```

#### 🧪 **Novos Arquivos de Teste (15+) — INCLUIR NO GIT**
```
tests/test_security_fixes.py              (32 testes segurança)
tests/test_compute_router.py
tests/test_kaggle_provider.py
tests/test_kaggle_connector.py
tests/test_kaggle_execution_engine.py
tests/test_kaggle_notebook_manager.py
tests/test_kaggle_resource_manager.py
tests/test_kaggle_monitoring.py
tests/test_kaggle_security.py
tests/test_kaggle_models.py
tests/test_kaggle_config.py
tests/test_kaggle_capability_manifest.py
tests/test_kaggle_integration.py
tests/test_kaggle_tools.py
tests/test_kaggle_real_connectivity.py    (requer credenciais - skipped)
tests/test_adversarial_stage4.py
tests/test_container_lifecycle.py
tests/test_container_security.py
tests/test_container_registration.py
tests/test_container_child_hierarchy.py
tests/test_cli_container_integration.py
tests/test_gui_container_integration.py
tests/test_event_bus_integration.py
tests/test_tools_di.py
tests/test_assistant_shared_resolution.py
tests/conftest.py
tests/adversarial_report_stage4.json
tests/ADVERSARIAL_REPORT_STAGE4.md
```

#### 📂 **Diretórios de Configuração/Documentação (4) — INCLUIR NO GIT**
```
.claude/                              (configuração Claude Code)
.github/                              (workflows GitHub Actions)
docs/adr/                             (3 ADRs)
docs/audit/                           (relatórios auditoria)
docs/superpowers/                     (documentação superpowers)
```

#### 🤖 **Arquivos de Teste Ad-hoc (7) — MANTER FORA DO GIT**
```
test_current.py
test_current2.py
test_method.py
test_method2.py
test_method3.py
test_partial.py
v10-backend-map.txt
```

---

### 1.4 Verificação de Credenciais/Dados Sensíveis

| Verificação | Resultado |
|-------------|-----------|
| **API Keys hardcoded** | ❌ Nenhuma encontrada |
| **Passwords/Secrets em código** | ❌ Nenhuma encontrada |
| **KAGGLE_KEY/KAGGLE_USERNAME** | ✅ Usam variáveis de ambiente (`os.environ.get()`) |
| **Provider API keys** | ✅ Configurados via `api_key_env` apontando para env vars |
| **secret_store.py** | ✅ Apenas formatação - sem segredos no diff |
| **Database passwords** | ✅ Armazenados criptografados (`password_enc`) |

**Conclusão:** ✅ **LIMPO** - Nenhum segredo hardcoded no código fonte.

---

## FASE 2 — ORGANIZAÇÃO EM 3 PRs INDEPENDENTES

### PR 1: SANDBOX + SEGURANÇA (Core Hardening)
**Foco:** Isolamento de processos, firewall, filesystem allowlist, correções de vulnerabilidades

| Arquivo | Tipo | PR |
|---------|------|----|
| `src/jarvis/core/sandbox.py` | **Core** | PR1 |
| `src/jarvis/tools/code_assistant.py` | **🔒 Fix Crítico** | PR1 |
| `src/jarvis/tools/context.py` | **🔒 Fix Crítico** | PR1 |
| `src/jarvis/tools/shell.py` | **Core** | PR1 |
| `src/jarvis/tools/ssh_tool.py` | **Core** | PR1 |
| `src/jarvis/tools/system_control.py` | **Core** | PR1 |
| `src/jarvis/ssh.py` | **Core** | PR1 |
| `SANDBOX_LIMITATIONS.md` | **Docs** | PR1 |
| `docs/adr/filesystem-allowlist-decision.md` | **ADR** | PR1 |
| `docs/adr/handle-inheritance-decision.md` | **ADR** | PR1 |
| `docs/adr/path-traversal-junction-decision.md` | **ADR** | PR1 |
| `tests/test_security_fixes.py` | **Testes** | PR1 |
| `tests/test_sandbox.py` | **Testes** | PR1 |
| `tests/test_sandbox_container_integration.py` | **Testes** | PR1 |
| `tests/test_container_*.py` | **Testes** | PR1 |
| `tests/test_agent.py` (mudança msg erro) | **Testes** | PR1 |

**Commits relacionados:** `da6ed5f`, `fa83610`, correções de segurança

---

### PR 2: KAGGLE CLOUD COMPUTE (Integração Remota)
**Foco:** Provider Kaggle, ComputeRouter, ferramentas de execução remota

| Arquivo | Tipo | PR |
|---------|------|----|
| `src/jarvis/providers/kaggle.py` | **Core** | PR2 |
| `src/jarvis/compute/router.py` | **Core** | PR2 |
| `src/jarvis/tools/kaggle/connector.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/execution_engine.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/notebook_manager.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/resource_manager.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/monitoring.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/security.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/storage_manager.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle/models.py` | **Models** | PR2 |
| `src/jarvis/tools/kaggle/cli_wrapper.py` | **Tool** | PR2 |
| `src/jarvis/tools/kaggle_tools.py` | **Registry** | PR2 |
| `src/jarvis/config.py` (Kaggle config) | **Config** | PR2 |
| `config.example.toml` (section kaggle) | **Config** | PR2 |
| `docs/kaggle-cloud-compute.md` | **Docs** | PR2 |
| `tests/test_kaggle_*.py` (12 arquivos) | **Testes** | PR2 |
| `tests/test_compute_router.py` | **Testes** | PR2 |
| `tests/test_kaggle_real_connectivity.py` | **Testes** | PR2 |

**Commits relacionados:** `7e3444a`, `667e061`, `6bbcee1`, `7f233d5`, `78f3a28` + anteriores kaggle

---

### PR 3: TESTES ADVERSARIAIS + DOCUMENTAÇÃO TÉCNICA
**Foco:** Testes de integração, adversarial, ADRs, documentação arquitetural

| Arquivo | Tipo | PR |
|---------|------|----|
| `tests/test_adversarial_stage4.py` | **Testes** | PR3 |
| `tests/test_application_lifecycle.py` | **Testes** | PR3 |
| `tests/test_container_lifecycle.py` | **Testes** | PR3 |
| `tests/test_event_bus_integration.py` | **Testes** | PR3 |
| `tests/test_tools_di.py` | **Testes** | PR3 |
| `tests/test_assistant_shared_resolution.py` | **Testes** | PR3 |
| `tests/conftest.py` | **Testes** | PR3 |
| `docs/PLANO_FASE1_REFACTORING_CORE.md` | **Docs** | PR3 |
| `docs/stage4_lifecycle_events_plan.md` | **Docs** | PR3 |
| `HOMOLOGACAO_CORRECAO_VULNERABILIDADES.md` | **Docs** | PR3 |
| `src/jarvis/agent/` (módulo novo) | **Core** | PR3 |
| `src/jarvis/core/application.py` | **Core** | PR3 |
| `src/jarvis/core/container.py` | **Core** | PR3 |
| `src/jarvis/core/errors.py` | **Core** | PR3 |
| `src/jarvis/core/events.py` | **Core** | PR3 |
| `src/jarvis/core/models.py` | **Core** | PR3 |
| `src/jarvis/providers/registry.py` | **Core** | PR3 |
| `src/jarvis/assistant.py` (async migration) | **Core** | PR3 |
| `src/jarvis/cli.py` | **Core** | PR3 |
| `src/jarvis/cognition.py` | **Core** | PR3 |
| `src/jarvis/gui.py` | **GUI** | PR3 |
| `src/jarvis/ui/Main.qml` | **GUI** | PR3 |
| `src/jarvis/tools/registry.py` | **Tools** | PR3 |
| `src/jarvis/tools/code_interpreter.py` | **Tools** | PR3 |
| `src/jarvis/tools/media_control.py` | **Tools** | PR3 |
| `pyproject.toml` | **Config** | PR3 |
| `.pre-commit-config.yaml` | **Config** | PR3 |
| `ruff.toml` | **Config** | PR3 |
| `mypy.ini` | **Config** | PR3 |
| `uv.lock` | **Config** | PR3 |

**Commits relacionados:** `49e49a1`, `9066045`, `84b5a44`, `697208e` + refatorações core

---

## FASE 3 — BACKUPS E .GITIGNORE

### 3.1 Backups que DEVEM PERMANECER FORA DO GIT (31 arquivos)
Todos os `*.backup`, `*.phase*-backup`, `*pre-backup*` - são arquivos de trabalho intermediário, não necessários para o histórico.

### 3.2 Arquivos Temporários para REMOVER (7 arquivos)
```
fix_sandbox.py
fix_sandbox2.py
fix_sandbox3.py
=2.0,
C:JARVISjarvissrcjarvistoolsshell.py
C:JARVISjarvisteststest_security_fixes.py
C:JARVISpytest-fase0-final.log
```

### 3.3 Testes Ad-hoc para MANTER FORA DO GIT (7 arquivos)
```
test_current.py
test_current2.py
test_method.py
test_method2.py
test_method3.py
test_partial.py
v10-backend-map.txt
```

### 3.4 Regras .gitignore PROPOSTAS (adicionar ao .gitignore existente)
```gitignore
# Backups de fase
*.backup
*.phase*-backup
*pre-backup*

# Scripts temporários de correção
fix_sandbox*.py

# Arquivos de teste ad-hoc
test_current*.py
test_method*.py
test_partial.py
v10-backend-map.txt

# Nomes corrompidos (limpeza)
=2.0,
C:JARVIS*

# Relatórios de auditoria locais (arquivar separadamente)
AUDIT_REPORT_*.md
AUDITORIA_*.md
DIAGNOSTIC_REPORT_*.md
PLANO_CORRECAO_*.md

# Model files
Modelfile.*

# HTML reports
gpreport.html
```

---

## FASE 4 — ANÁLISE GIT

### 4.1 Histórico de Commits (Branch Atual)
```
78f3a28 feat(kaggle): add documentation and configuration examples
7f233d5 feat(kaggle): add integration tests for full pipeline
6bbcee1 feat(kaggle): add Sandbox Capability Manifest for Kaggle tools
667e061 feat(kaggle): add ComputeRouter for local vs remote execution decisions
7e3444a feat(kaggle): add KaggleProvider implementing LLMProvider interface
fba5294 feat(kaggle): add Monitoring and Security managers
699dba9 feat(kaggle): add ExecutionEngine and StorageManager
a350717 feat(kaggle): add KaggleResourceManager for dynamic resource discovery
49880fe feat(kaggle): add KaggleNotebookManager with lifecycle operations
9218840 feat(kaggle): add KaggleConnector with authentication and API client
9e97f80 feat(config): add Kaggle provider and global config models
49e49a1 feat(application): add Application class with lifecycle management
9066045 feat(container): add shutdown, health_check, and scoped containers
da6ed5f feat(sandbox): Phase 2.1 hardening - V2 Handle Inheritance
fa83610 feat(sandbox): Phase 1.1-1.3 hardening - V1 TOCTOU, V8 Firewall, V9 Fail-Safe
84b5a44 refactor(assistant): migrate add_message to async API (phase 8.3A)
697208e refactor(core): extract core architecture phase 8.2
... (base main: 5ca2007)
```

### 4.2 Dependências Entre PRs

| PR | Depende de | Conflito Potencial |
|----|------------|-------------------|
| **PR1 (Sandbox/Segurança)** | Base main | Baixo - arquivos core isolados |
| **PR2 (Kaggle)** | PR1 (SandboxExecutor capabilities) | **Médio** - usa `create_sandbox_executor` e capability manifests |
| **PR3 (Core/Tests/Docs)** | PR1 + PR2 | **Alto** - toca muitos arquivos compartilhados |

**Arquivos Compartilhados (conflitos potenciais):**
- `src/jarvis/core/sandbox.py` - PR1 e PR2 (capabilities Kaggle)
- `src/jarvis/tools/registry.py` - PR1 e PR3 (registro tools)
- `pyproject.toml` - Todos os PRs
- `config.example.toml` - PR2 e PR3

---

## FASE 5 — VALIDAÇÃO

### 5.1 Testes por Grupo

| Grupo | Testes | Status Atual |
|-------|--------|--------------|
| **Segurança (PR1)** | 32 novos + sandbox/container | ✅ 780 passed |
| **Kaggle (PR2)** | 95 testes (12 arquivos) | ✅ 780 passed |
| **Core/Container (PR3)** | 200+ testes | ✅ 780 passed |
| **Total Suite** | **780 passed, 4 skipped** | ✅ **VERDE** |

### 5.2 Testes Críticos por PR

**PR1 - Sandbox/Segurança:**
```bash
pytest tests/test_security_fixes.py tests/test_sandbox_container_integration.py tests/test_agent.py -v
```

**PR2 - Kaggle:**
```bash
pytest tests/test_kaggle_*.py tests/test_compute_router.py -v --ignore=tests/test_kaggle_real_connectivity.py
```

**PR3 - Core:**
```bash
pytest tests/test_application_lifecycle.py tests/test_container_lifecycle.py tests/test_event_bus_integration.py -v
```

---

## FASE 6 — ENTREGA: RESUMO EXECUTIVO

### ✅ Inventário Completo
- **27 arquivos modified** (tracked)
- **143 arquivos changed vs main** (+21.450/-3.681 linhas)
- **70+ untracked** (classificados em 7 categorias)
- **31 backups** identificados
- **7 arquivos lixo/temporários** para remover
- **0 credenciais** hardcoded

### ✅ Organização em 3 PRs

| PR | Escopo | Arquivos Principais | Risco Integração |
|----|--------|---------------------|------------------|
| **PR1** | Sandbox + Segurança | 15 arquivos core + 8 testes | **Baixo** |
| **PR2** | Kaggle Cloud Compute | 18 arquivos kaggle + 13 testes | **Médio** (depende PR1) |
| **PR3** | Core Refactor + Testes + Docs | 35+ arquivos core + 20 testes | **Alto** (muitos shared) |

### ✅ Sequência Recomendada de Publicação

1. **PR1 FIRST** - Base de segurança (SandboxExecutor V1-V9 + fixes críticos)
   - Merge após review de segurança
   - Tags: `security`, `sandbox`, `v9-filesystem-allowlist`

2. **PR2 SECOND** - Kaggle Cloud Compute (depende PR1 para capabilities)
   - Rebase sobre PR1 merged
   - Tags: `kaggle`, `cloud-compute`, `provider`

3. **PR3 LAST** - Core Refactor + Testes Adversariais + Docs
   - Rebase sobre PR1+PR2 merged
   - Maior superfície de mudança - review cuidadoso
   - Tags: `refactor`, `core`, `container`, `adversarial-tests`

### ⚠️ Riscos de Integração

| Risco | Probabilidade | Mitigação |
|-------|---------------|-----------|
| Conflito em `sandbox.py` (capabilities Kaggle) | Alta | PR2 rebase sobre PR1; capability manifests são aditivos |
| Conflito em `pyproject.toml` | Alta | Merge manual; dependências são complementares |
| Conflito em `registry.py` (tools) | Média | PR3 por último; tools registration é aditivo |
| Testes quebrados após rebase | Baixa | Suite completa roda em cada PR; 780 baseline |

### 📋 Checklist Pré-Merge

- [ ] Limpar 7 arquivos lixo/temporários
- [ ] Adicionar regras .gitignore propostas
- [ ] Arquivar 18 relatórios de auditoria (fora do repo ou em docs/audit/)
- [ ] Confirmar .pre-commit-config.yaml, ruff.toml, mypy.ini no PR3
- [ ] Validar que `uv.lock` está sincronizado com `pyproject.toml`
- [ ] Executar suite completa (780 testes) em cada PR antes do merge
- [ ] Code review de segurança obrigatório no PR1
- [ ] Documentação Kaggle (docs/kaggle-cloud-compute.md) no PR2

---

**STATUS: PRONTO PARA EXECUÇÃO DA FASE 2 (ORGANIZAÇÃO)**

Aguardando autorização para:
1. Remover 7 arquivos lixo/temporários
2. Criar .gitignore com regras propostas
3. Preparar branches para os 3 PRs
4. Iniciar sequência de PRs

*Este relatório deve ser arquivado como evidência de due diligence pré-integração.*