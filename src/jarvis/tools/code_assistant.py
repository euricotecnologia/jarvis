from __future__ import annotations
import os
import shlex
import shutil
import subprocess
import sys
from jarvis.tools.base import Risk, Tool, ToolResult
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jarvis.tools.context import ToolContext

try:
    from jarvis.core.sandbox import (
        create_sandbox_executor,
        SandboxLimits,
        SandboxValidationError,
        SandboxExecutionError,
    )

    SANDBOX_AVAILABLE = True
except ImportError:
    SANDBOX_AVAILABLE = False
    create_sandbox_executor = None  # type: ignore
    SandboxLimits = None  # type: ignore
    SandboxValidationError = Exception  # type: ignore
    SandboxExecutionError = Exception  # type: ignore


# --- Funções de validação de segurança para ExecutarTestesLocais ---

ALLOWED_TEST_COMMANDS = frozenset(
    ["pytest", "python", "python3", "npm", "cargo", "go", "jest", "vitest"]
)


def get_allowed_test_commands() -> list[str]:
    """Retorna a lista de comandos de teste permitidos (ordenada)."""
    return sorted(ALLOWED_TEST_COMMANDS)


def _parse_test_command(command: str) -> tuple[str, list[str]]:
    """
    Parseia um comando de teste em executável e argumentos.
    Usa shlex.split com posix=False para compatibilidade Windows.
    """
    parts = shlex.split(command, posix=False)
    if not parts:
        return "", []
    return parts[0], parts[1:]


def _validate_no_path_traversal(
    args: list[str], cwd: Path | None = None
) -> tuple[bool, str | None]:
    """
    Valida que nenhum argumento contém path traversal (.., ~, paths absolutos de sistema).
    Permite padrões válidos como ./... (Go test) que começam com ./ e não ../
    """
    import re

    # Regex para detectar path traversal: ../ ou ..\ ou .. no início/fim, ou ~, paths absolutos Unix
    # Match: .. no início da string, ou precedido por / ou \, seguido por / ou \ ou fim
    # Não flagga paths absolutos Windows normais (C:\...) pois são válidos
    # O check de diretórios de sistema é feito separadamente
    PATH_TRAVERSAL = re.compile(r"(?:(?:^|[/\\])\.\.(?:[/\\]|$)|~|^/|^/[^/])")

    for arg in args:
        if PATH_TRAVERSAL.search(arg):
            return False, f"Path traversal detectado no argumento: {arg}"

        # Verifica se o argumento tenta escapar do CWD via path relativo
        if cwd and arg.startswith(".."):
            return False, f"Argumento tenta acessar fora da pasta de trabalho: {arg}"

    return True, None


def _validate_test_command(exe: str, args: list[str], cwd: Path) -> tuple[bool, str | None]:
    """
    Valida se o comando de teste é permitido e seguro.
    Retorna (valido, mensagem_erro).
    """
    # Verifica se o executável está na allowlist
    exe_name = Path(exe).name.lower()
    if exe_name not in ALLOWED_TEST_COMMANDS:
        return False, f"Comando '{exe}' não está na lista de permitidos"

    # Verifica paths absolutos de sistema (Windows) - antes do path traversal
    system_dirs = ["C:/Windows", "C:/Program Files", "C:/Program Files (x86)"]
    for arg in args:
        arg_lower = arg.lower()
        for sys_dir in system_dirs:
            if arg_lower.startswith(sys_dir.lower()):
                return False, f"Caminho de sistema detectado no argumento: {arg}"

    # Verifica path traversal nos argumentos
    valid, error = _validate_no_path_traversal(args, cwd)
    if not valid:
        return False, error

    return True, None


class AnalisarRepositorio(Tool):
    """Analisa a estrutura de um repositório ou projeto local."""

    name = "analisar_repositorio"
    description = (
        "Examina a estrutura completa de um projeto ou repositório no computador: "
        "detecta linguagens utilizadas, arquivos de configuração (package.json, pyproject.toml, "
        "Cargo.toml, Dockerfile, etc.), mapeia a árvore de diretórios e resume a arquitetura."
    )
    risk = Risk.SAFE
    parameters = {
        "type": "object",
        "properties": {
            "caminho_projeto": {
                "type": "string",
                "description": "Caminho da pasta do repositório/projeto (padrão: diretório de trabalho atual).",
            },
            "profundidade_maxima": {
                "type": "integer",
                "description": "Profundidade máxima da árvore de diretórios (padrão: 3).",
            },
        },
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        raw_path = str(args.get("caminho_projeto", ".")).strip() or "."
        max_depth = int(args.get("profundidade_maxima", 3))

        folder = context.resolve_readable(raw_path)
        if not folder.is_dir():
            return ToolResult.failure(f"O caminho '{folder}' não é uma pasta válida.")

        # 1. Detecta arquivos de configuração chave
        key_configs = [
            "pyproject.toml",
            "requirements.txt",
            "setup.py",
            "package.json",
            "tsconfig.json",
            "Cargo.toml",
            "go.mod",
            "pom.xml",
            "build.gradle",
            "Dockerfile",
            "docker-compose.yml",
            "Makefile",
            "CMakeLists.txt",
            ".env.example",
            "README.md",
        ]
        found_configs = [c for c in key_configs if (folder / c).exists()]

        # 2. Estatísticas por extensão
        ext_counts: dict[str, int] = {}
        ignored = {
            ".git",
            ".venv",
            "node_modules",
            "__pycache__",
            ".idea",
            ".vscode",
            "dist",
            "build",
        }
        tree_lines: list[str] = [f"📁 {folder.name}/"]

        for root, dirs, files in os.walk(str(folder)):
            dirs[:] = [d for d in dirs if d not in ignored]
            rel = Path(root).relative_to(folder)
            depth = len(rel.parts)

            if depth <= max_depth and depth > 0:
                indent = "  " * depth
                tree_lines.append(f"{indent}📂 {Path(root).name}/")

            if depth <= max_depth:
                indent = "  " * (depth + 1)
                for f in files[:8]:
                    if depth > 0:
                        tree_lines.append(f"{indent}📄 {f}")
                    ext = Path(f).suffix.lower() or "sem_extensao"
                    ext_counts[ext] = ext_counts.get(ext, 0) + 1
                if len(files) > 8 and depth > 0:
                    tree_lines.append(f"{indent}... (+ {len(files) - 8} arquivos)")

            if len(tree_lines) > 40:
                break

        # 3. Formata resultado
        top_exts = sorted(ext_counts.items(), key=lambda x: x[1], reverse=True)[:6]
        exts_summary = ", ".join(f"{ext} ({cnt})" for ext, cnt in top_exts) or "N/A"

        content = "\n".join(
            [
                f"=== ANÁLISE DO REPOSITÓRIO: {folder.name} ===",
                f"Caminho: {folder.resolve()}",
                f"Arquivos de Configuração Detectados: {', '.join(found_configs) if found_configs else 'Nenhum comum'}",
                f"Principais Tipos de Arquivos: {exts_summary}",
                "\nEstrutura de Pastas:",
                "\n".join(tree_lines[:35]),
            ]
        )
        return ToolResult(ok=True, content=content, display=f"Repositório {folder.name} analisado")


class DiagnosticarBug(Tool):
    """Analisa mensagens de erro, tracebacks ou trechos de código e sugere correções."""

    name = "diagnosticar_bug"
    description = (
        "Analisa um log de erro, traceback ou trecho de código com falha, localiza as possíveis "
        "causas raízes no projeto e fornece recomendações e passos exatos de correção."
    )
    risk = Risk.SAFE
    parameters = {
        "type": "object",
        "properties": {
            "mensagem_erro": {
                "type": "string",
                "description": "Texto completo do erro, traceback ou descrição do comportamento inesperado.",
            },
            "caminho_arquivo": {
                "type": "string",
                "description": "Arquivo onde o bug ocorre (opcional).",
            },
        },
        "required": ["mensagem_erro"],
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        error_msg = str(args.get("mensagem_erro", "")).strip()
        file_hint = str(args.get("caminho_arquivo", "")).strip()

        context_info = []
        if file_hint:
            try:
                target = context.resolve_readable(file_hint)
                if target.is_file():
                    content = target.read_text(encoding="utf-8", errors="ignore")[:3000]
                    context_info.append(
                        f"Conteúdo do arquivo '{target.name}':\n```\n{content}\n```"
                    )
            except Exception:
                pass

        content = "\n".join(
            [
                "=== DIAGNÓSTICO DE BUG DO JARVIS ===",
                f"Erro informado:\n{error_msg}\n",
            ]
            + context_info
            + [
                "Recomendações preliminares verificadas. O assistente analisará o código e fornecerá a correção detalhada."
            ]
        )
        return ToolResult(ok=True, content=content, display="Diagnóstico de bug gerado")


class EditarCodigoLocal(Tool):
    """Aplica alterações seguras diretamente em arquivos de código com backup automático."""

    name = "editar_codigo_local"
    description = (
        "Edita um arquivo de código ou texto no computador. "
        "Cria automaticamente um arquivo de backup '.bak' antes de alterar para segurança total. "
        "Permite substituir trechos específicos de código ou reescrever o arquivo."
    )
    risk = Risk.WRITE
    parameters = {
        "type": "object",
        "properties": {
            "caminho_arquivo": {
                "type": "string",
                "description": "Caminho do arquivo a ser modificado.",
            },
            "trecho_original": {
                "type": "string",
                "description": "Trecho exato de código a ser substituído (opcional, se vazio substitui todo o arquivo).",
            },
            "novo_trecho": {
                "type": "string",
                "description": "Novo trecho de código que substituirá o original.",
            },
        },
        "required": ["caminho_arquivo", "novo_trecho"],
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        raw_path = str(args.get("caminho_arquivo", "")).strip()
        target = context.resolve_writable(raw_path)

        orig_snippet = args.get("trecho_original")
        new_snippet = str(args.get("novo_trecho", ""))

        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(new_snippet, encoding="utf-8")
            return ToolResult(
                ok=True,
                content=f"Arquivo '{target.name}' criado com sucesso.",
                display=f"Arquivo {target.name} criado",
            )

        # Backup automático
        backup_path = target.with_suffix(f"{target.suffix}.bak")
        try:
            shutil.copy2(str(target), str(backup_path))
        except Exception:
            pass

        current_content = target.read_text(encoding="utf-8", errors="ignore")

        if orig_snippet and str(orig_snippet).strip():
            orig_str = str(orig_snippet)
            if orig_str not in current_content:
                return ToolResult.failure(
                    f"Erro: O trecho original não foi encontrado exatamente no arquivo '{target.name}'. "
                    "Verifique o conteúdo do arquivo antes de editar."
                )
            updated_content = current_content.replace(orig_str, new_snippet, 1)
        else:
            updated_content = new_snippet

        target.write_text(updated_content, encoding="utf-8")
        return ToolResult(
            ok=True,
            content=f"Arquivo '{target.name}' editado com sucesso. Backup de segurança salvo em '{backup_path.name}'.",
            display=f"Arquivo {target.name} editado",
        )


class ExecutarTestesLocais(Tool):
    """Executa suítes de testes automatizados do projeto."""

    name = "executar_testes_locais"
    description = (
        "Detecta e executa os testes automatizados do projeto local "
        "(pytest, python unittest, npm test, cargo test, go test) e relata os resultados."
    )
    risk = Risk.WRITE
    parameters = {
        "type": "object",
        "properties": {
            "caminho_projeto": {
                "type": "string",
                "description": "Diretório onde executar os testes (padrão: diretório atual).",
            },
            "comando_customizado": {
                "type": "string",
                "description": "Comando específico a executar (ex: 'pytest tests/test_api.py').",
            },
        },
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        raw_path = str(args.get("caminho_projeto", ".")).strip() or "."
        custom_cmd = str(args.get("comando_customizado", "")).strip()

        folder = context.resolve_readable(raw_path)
        if not folder.is_dir():
            return ToolResult.failure(f"Pasta '{folder}' não encontrada.")

        # Detecta comando de teste se não informado
        cmd = custom_cmd
        if not cmd:
            if (folder / "pytest.ini").exists() or (folder / "tests").exists():
                python_exe = sys.executable or "python"
                cmd = f"{python_exe} -m unittest discover tests"
            elif (folder / "package.json").exists():
                cmd = "npm test"
            elif (folder / "Cargo.toml").exists():
                cmd = "cargo test"
            elif (folder / "go.mod").exists():
                cmd = "go test ./..."
            else:
                python_exe = sys.executable or "python"
                cmd = f"{python_exe} -m unittest"

        # Validação de segurança: parseia e valida o comando
        exe, cmd_args = _parse_test_command(cmd)
        valid, error = _validate_test_command(exe, cmd_args, folder.resolve())
        if not valid:
            return ToolResult.failure(f"Comando de teste bloqueado por segurança: {error}")

        # Usa sandbox executor se disponível (V9 security hardening)
        if SANDBOX_AVAILABLE and create_sandbox_executor:
            try:
                executor = create_sandbox_executor()
                # Converte comando para argv (executable + args)
                argv = [exe] + cmd_args
                limits = SandboxLimits(timeout_seconds=60, max_memory_mb=512)
                result = executor.execute(
                    "executar_comando",
                    argv,
                    limits=limits,
                )
                stdout = result.stdout.strip()
                stderr = result.stderr.strip()
                out = stdout or stderr or "Execução finalizada sem saída."
                status = "PASSOU COM SUCESSO ✔" if result.returncode == 0 else "FALHOU ✕"
                content = f"=== RESULTADO DOS TESTES ({status}) ===\nComando: {cmd}\n\n{out}"
                return ToolResult(
                    ok=result.returncode == 0, content=content, display=f"Testes: {status}"
                )
            except SandboxValidationError as exc:
                return ToolResult.failure(f"Comando de teste bloqueado pelo sandbox: {exc}")
            except SandboxExecutionError as exc:
                return ToolResult.failure(f"Erro na execução do sandbox: {exc}")
            except Exception as exc:
                # Fallback para subprocess se sandbox falhar
                pass

        # Fallback para subprocess.run (compatibilidade)
        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(folder),
            )
            stdout = proc.stdout.strip()
            stderr = proc.stderr.strip()
            out = stdout or stderr or "Execução finalizada sem saída."
            status = "PASSOU COM SUCESSO ✔" if proc.returncode == 0 else "FALHOU ✕"
            content = f"=== RESULTADO DOS TESTES ({status}) ===\nComando: {cmd}\n\n{out}"
            return ToolResult(ok=proc.returncode == 0, content=content, display=f"Testes: {status}")
        except subprocess.TimeoutExpired:
            return ToolResult.failure("Tempo limite excedido ao executar os testes (60 segundos).")
        except Exception as exc:
            return ToolResult.failure(f"Erro ao executar comando de testes '{cmd}': {exc}")
