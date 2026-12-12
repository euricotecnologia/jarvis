from __future__ import annotations
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from jarvis.config import AgentConfig
from jarvis.errors import PermissionDenied
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.database import Database


# --- Validação de segurança para confinamento de leitura ---

# Regex para detectar tentativas de path traversal
# Match: .. no início da string, ou precedido por / ou \, seguido por / ou \ ou fim
# Match: ~ (expansão de home directory - pode ser suspeito)
# Não matcha paths absolutos Unix normais (/...) nem Windows (C:\...) pois são válidos
# O check de diretórios de sistema é feito separadamente em _is_system_path
_PATH_TRAVERSAL = re.compile(r"(?:(?:^|[/\\])\.\.(?:[/\\]|$)|~)")


def _is_system_path(path: Path | str) -> bool:
    """Verifica se o path está em um diretório de sistema Windows crítico.

    Não requer que o path exista - verifica apenas pela estrutura do caminho.
    """
    try:
        # Normaliza o path para comparação sem resolver (não requer existência)
        if isinstance(path, str):
            normalized = path.replace("\\", "/").lower()
        else:
            normalized = path.as_posix().lower()
        system_dirs = [
            "c:/windows/system32",
            "c:/windows/syswow64",
            "c:/program files",
            "c:/program files (x86)",
            "/etc",
            "/usr/bin",
            "/usr/sbin",
            "/bin",
            "/sbin",
        ]
        for sys_dir in system_dirs:
            if normalized.startswith(sys_dir + "/") or normalized == sys_dir.rstrip("/"):
                return True
    except (OSError, ValueError, AttributeError):
        pass
    return False


def _validate_path_confinement(path: Path, allowed_roots: list[Path]) -> tuple[bool, str | None]:
    """
    Valida se o path está dentro dos diretórios permitidos e não é de sistema.
    Retorna (valido, mensagem_erro).
    """
    try:
        resolved = path.resolve()
    except (OSError, ValueError) as exc:
        return False, f"Caminho inválido: {exc}"

    # Verifica path traversal no path resolvido (defesa em profundidade)
    path_str = str(resolved)
    if _PATH_TRAVERSAL.search(path_str):
        return False, f"Path traversal detectado: {path_str}"

    # Verifica se está dentro de pelo menos um root permitido
    in_allowed_root = False
    for root in allowed_roots:
        try:
            if resolved == root or root in resolved.parents:
                in_allowed_root = True
                break
        except (OSError, ValueError):
            continue

    if not in_allowed_root:
        return False, "Caminho fora dos diretórios permitidos"

    # Verifica se é path de sistema (defesa em profundidade: mesmo dentro do root permitido)
    if _is_system_path(resolved):
        return False, "Acesso a diretório de sistema bloqueado"

    return True, None


def _normalize_raw_path(raw: str) -> str:
    """Aceita as formas que o usuário/modelo costuma escrever.

    - "D:" ou "d:" -> "D:\\" (senao o Windows resolve para o cwd do drive)
    - "disco D", "unidade D", "drive D:" -> "D:\\"
    - "~" e barras normais passam adiante.
    """
    text = raw.strip().strip('"').strip("'")
    match = re.fullmatch(
        r"(?:disco|unidade|drive|diretorio|pasta|raiz(?:\s+d[oa])?)?\s*" r"([a-zA-Z]):?[\\/]*",
        text,
        re.IGNORECASE,
    )
    if match:
        return f"{match.group(1).upper()}:\\"
    if re.fullmatch(r"[a-zA-Z]:", text):
        return text[0].upper() + ":\\"
    return text


ConfirmFn = Callable[[str], Awaitable[bool]]


async def _auto_deny(_message: str) -> bool:
    return False


@dataclass(slots=True)
class ToolContext:
    """Estado compartilhado pelas ferramentas durante um turno do agente."""

    config: AgentConfig
    confirm: ConfirmFn = _auto_deny
    home: Path = field(default_factory=Path.home)
    database: Database | None = None
    # (pergunta) -> (descrição, jpeg da webcam); None quando a visão esta off.
    vision: Callable[[str], tuple[str, bytes]] | None = None
    # (jpeg, pergunta) -> descrição de uma imagem qualquer (usa modelo com visão).
    describe_image: Callable[[bytes, str], str] | None = None
    # (bytes, kind, legenda) -> mostra a midia no chat.
    emit_media: Callable[[bytes, str, str], None] | None = None

    def write_roots(self) -> list[Path]:
        roots = [Path(item).expanduser() for item in self.config.allowed_roots if str(item).strip()]
        if not roots:
            roots = [self.home]
        resolved: list[Path] = []
        for root in roots:
            try:
                resolved.append(root.resolve())
            except OSError:
                continue
        return resolved

    def resolve_readable(self, raw: str) -> Path:
        if not raw or not str(raw).strip():
            raise PermissionDenied("Caminho vazio.")
        cleaned = _normalize_raw_path(str(raw))
        try:
            path = Path(cleaned).expanduser()
        except OSError as exc:
            raise PermissionDenied(f"Caminho invalido: {raw} ({exc})") from exc

        # Valida confinamento de leitura (path traversal, system dirs, allowed roots)
        allowed_roots = self.write_roots()
        valid, error = _validate_path_confinement(path, allowed_roots)
        if not valid:
            raise PermissionDenied(error)

        return path.resolve()

    def resolve_writable(self, raw: str) -> Path:
        path = self.resolve_readable(raw)
        for root in self.write_roots():
            if path == root or root in path.parents:
                return path
        allowed = ", ".join(str(root) for root in self.write_roots())
        raise PermissionDenied(
            f"'{path}' está fora das pastas permitidas para escrita ({allowed}). "
            "Ajuste em Configurações > Permissões."
        )
