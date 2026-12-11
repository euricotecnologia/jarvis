# Limitações Conhecidas do SandboxExecutor

**Versão:** 1.1  
**Data:** 2026-12-05  
**Branch:** `fix/sandbox-hardening-v1`  
**Base:** `refactor/core-extraction` @ `84b5a44`

---

## Visão Geral

O `SandboxExecutor` fornece isolamento de processos via **Windows Job Objects** (kernel32). É uma camada de **defesa em profundidade** — **NÃO substitui** sandbox completo (Docker, gVisor, VMs, WSL2).

---

## Limitações por Categoria

### 1. Filesystem Isolation — **FAIL-SAFE ONLY** ⚠️

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **Isolamento granular de diretórios** | ❌ **Não implementado** | Windows AppContainer não suporta capabilities para caminhos arbitrários. Requeriria ACLs (Admin) ou minifilter (kernel). |
| **`allow_filesystem` em `SandboxLimits`** | 🔒 **Fail-Safe** | Se especificado (`[]` ou `[paths...]`), **falha na inicialização** com `SandboxInitializationError`. |
| **`working_directory`** | ✅ Validado | Bloqueia path traversal (`..`), symlinks para system dirs, diretórios de sistema (Windows, Program Files). **NÃO isola** — processo pode acessar outros caminhos via paths absolutos. |
| **Low Integrity Level** | ⚠️ Parcial | Implementado (`_set_process_integrity_level_low`) mas **não aplicado por padrão**. Restringe apenas **escrita** em objetos Medium/High. Não isola leitura. |

**ADR:** `docs/adr/filesystem-allowlist-decision.md`

### 2. Network Isolation — **CONDICIONAL** 🔥

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **Windows Firewall rules** | ✅ Implementado | Cria regra temporária bloqueando outbound para o executável. |
| **GPO Restriction (EnforcementStatus=NotApplicable)** | 🔒 **Fail-Safe (V8)** | Se firewall não enforca regras locais (GPO), **falha na inicialização** por default (`fail_on_firewall_enforcement_failure=True`). |
| **Override** | ⚠️ Disponível | `SandboxLimits(fail_on_firewall_enforcement_failure=False)` permite execução sem bloqueio (não recomendado para produção). |
| **Loopback (localhost)** | ❌ Não bloqueado | Firewall Windows não bloqueia conexões loopback por default. |

### 3. CPU Rate Control — **FALHA SEGURA** 🖥️

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **`JOBOBJECT_CPU_RATE_CONTROL`** | ❌ **Não suportado no Win 11 Pro** | Requer Windows Server/Enterprise. Falha com `WinError 24`. |
| **Comportamento** | 🔒 **Fail-Fast** | Se `max_cpu_percent < 100` → `SandboxInitializationError` imediato. |
| **Default** | ✅ Seguro | `max_cpu_percent=100` (sem limitação) em todos manifests padrão. |

### 4. Process Tree Control

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`** | ✅ Ativo | Mata todos processos filhos ao fechar job. |
| **`JOB_OBJECT_LIMIT_ACTIVE_PROCESS`** | ✅ Configurável | `max_child_processes` em `SandboxLimits` (0 = unlimited). |
| **`CREATE_BREAKAWAY_FROM_JOB`** | 🔒 **Bloqueado** | Flags `BREAKAWAY_OK`/`SILENT_BREAKAWAY_OK` **NÃO** definidas — processos não podem escapar do job. |

### 5. Handle Inheritance — **FAIL-SAFE PRAGMÁTICO** 🔒

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **Herança padrão + sanitização** | ✅ **Ativa** | `bInheritHandles=True` + APENAS 3 pipes marcados como herdáveis (`stdin_read`, `stdout_write`, `stderr_write`). Pipes criados com `inherit=False`. |
| **`PROC_THREAD_ATTRIBUTE_HANDLE_LIST`** | ❌ **Falha (Erro 87)** | Testado extensivamente no Win 11 Pro 26300 — consistentemente falha com `ERROR_INVALID_PARAMETER`. Alinhamento de buffer, launcher mínimo, VirtualAlloc — todas falham. |
| **Decisão (Opção B)** | 🔒 **Fail-Safe Pragmático** | Herança padrão + sanitização explícita. Caller responsável por sanitizar handles sensíveis. Documentado em ADR: `docs/adr/handle-inheritance-decision.md`. |
| **Threshold teste (pytest)** | ✅ 200 handles | `test_handle_inheritance_real`: pytest runner ~135 handles herdáveis → child ~90-100. Threshold 200 permite margem. |
| **Threshold isolado** | 🎯 **Target < 10** | Novo teste `test_handle_inheritance_isolated` (sem pytest runner) espera apenas 3 handles (pipes). |

### 6. Executable Validation

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **Path traversal** | ✅ Bloqueado | Check `..` no path original + resolved. |
| **Binary planting** | ✅ Bloqueado | Resolve real path via `shutil.which` + `Path.resolve()`; valida trusted dirs. |
| **Symlink/junction escape** | ✅ Bloqueado | `resolve(strict=False)` + `is_relative_to(system_dirs)`. |
| **Manifest matching** | ⚠️ **Basename only** | `AllowedCommand` usa basename do executável (ex: `cmd.exe`) — não caminho absoluto. |

### 7. Environment Sanitization

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **Secrets leakage** | ✅ Bloqueado | Allowlist explícita: SYSTEMROOT, PATH, PATHEXT, TEMP, TMP, USERPROFILE, PROCESSOR_*, LANG*, etc. |
| **PATH sanitization** | ✅ Ativo | Filtra PATH para trusted dirs apenas (System32, Windows, Program Files, Python dir). |
| **Custom env vars** | ✅ Permitidas | Variáveis passadas via `env` param são mergeadas (assumidas seguras pela tool). |

### 8. Memory Limits

| Aspecto | Status | Detalhes |
|---------|--------|----------|
| **`JOB_OBJECT_LIMIT_JOB_MEMORY`** | ✅ Funcional | Limite total do job em bytes. |
| **`JOB_OBJECT_LIMIT_PROCESS_MEMORY`** | ✅ Funcional | Limite por processo. |
| **Accuracy** | ⚠️ Aproximada | Job Object tracka commit charge, não working set exato. |

---

## Matriz de Vulnerabilidades (V1-V10)

| ID | Vulnerabilidade | Severidade | Status | Mitigação |
|----|-----------------|------------|--------|-----------|
| **V1** | TOCTOU Race Condition | CRÍTICA | ✅ **Corrigida** | `process_created` flag + finally termina processo/thread |
| **V2** | Handle Inheritance | ALTA | 🔒 **Fail-Safe Pragmático** | Herança padrão + sanitização 3 pipes; PROC_THREAD_ATTRIBUTE_HANDLE_LIST erro 87; caller responsible |
| **V3** | Path Traversal / Binary Planting | ALTA | ⚠️ **Parcial** | Real path resolution + trusted dirs, mas manifest matching por basename |
| **V4** | Regex Bypass (getattr, base64, compile) | ALTA | ⚠️ **Parcial** | AST `_SecurityVisitor` no code_interpreter, mas regex no sandbox manifest |
| **V5** | Env Secrets Leakage | MÉDIA | ✅ **Corrigida** | Allowlist explícita + PATH sanitizado |
| **V6** | Working Dir Traversal | MÉDIA | ✅ **Corrigida** | Validação robusta original + resolved + system dirs bloqueados |
| **V7** | CPU Rate Control | MÉDIA | ⚠️ **Parcial** | Fail-fast se < 100; default 100 em todos manifests |
| **V8** | Firewall GPO Silent Fail | CRÍTICA | ✅ **Corrigida** | Fail-seguro se EnforcementStatus=NotApplicable (default True) |
| **V9** | Filesystem Allowlist | CRÍTICA | 🔒 **Fail-Safe** | Bloqueia execução se especificado; documentado em ADR |
| **V10** | AppContainer SID | ALTA | ✅ **Corrigida** | `PROC_THREAD_ATTRIBUTE_APP_CONTAINER` + `SECURITY_CAPABILITIES` implementados |

---

## Tools Integradas e Impacto

| Tool | Capability | `allow_filesystem` | `allow_network` | Impacto Fail-Safe |
|------|------------|-------------------|-----------------|-------------------|
| **shell.py** (`executar_comando`) | `executar_comando` | `None` ✅ | `True` ✅ | **Nenhum** — usa working_dir do workspace |
| **code_interpreter.py** (`interpretador_codigo`) | `interpretador_codigo` | `None` ✅ | `False` ✅ | **Nenhum** — temp dir como working_dir |
| **ssh.py** (`executar_no_servidor`) | `executar_no_servidor` | `None` ✅ | `True` ✅ | **Nenhum** — SSH client apenas conecta |
| **system_control.py** | `executar_comando` (shared) | `None` ✅ | `True` ✅ | **Nenhum** — PowerShell/cmd com working_dir default |

---

## Requisitos para Isolamento Real (Futuro)

Para isolamento de filesystem efetivo, seria necessário:

1. **Containerização:** Docker/Podman com `--read-only` + volumes montados
2. **WSL2 + systemd:** Namespace隔离 completo
3. **gVisor/Kata Containers:** Para workloads não confiáveis
4. **VM Leve (Firecracker/Cloud Hypervisor):** Isolamento via hardware virtualization

**AppContainer user-mode NÃO É SUFICIENTE** para isolamento granular de filesystem arbitrário no Windows 11 Pro sem privilégios de Admin.

---

## Referências

- ADR: `docs/adr/filesystem-allowlist-decision.md`
- ADR: `docs/adr/handle-inheritance-decision.md`
- Plano Correção: `PLANO_CORRECAO_SANDBOXEXECUTOR.md`
- Código: `src/jarvis/core/sandbox.py`
- Testes: `tests/test_sandbox.py` (73 testes, 70 passed, 3 skipped)

---

**Fim do Documento**