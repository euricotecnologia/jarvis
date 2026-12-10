from __future__ import annotations

"""Hierarquia centralizada de exceções do JARVIS.

Todas as exceções personalizadas herdam de `JarvisError` para permitir
captura unificada: `except JarvisError`.

Design goals:
- Tipagem estrita (MyPy strict compatible)
- Mensagens acionáveis para usuário final
- Contexto estruturado para logging/debugging
- Compatibilidade com `raise ... from` para cadeia de causa
"""


class JarvisError(Exception):
    """Erro base do JARVIS — capturável para tratamento unificado.

    Attributes:
        message: Descrição legível para usuário.
        details: Dicionário opcional com contexto estruturado (para logs).
        cause: Exceção original que originou este erro (via `raise ... from`).
    """

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, object] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.cause = cause

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({self.message!r}, details={self.details!r})"


# ---------------------------------------------------------------------------
# Configuration Errors
# ---------------------------------------------------------------------------


class ConfigurationError(JarvisError):
    """Configuração ausente, inválida ou incompatível."""


class MissingConfigError(ConfigurationError):
    """Chave de configuração obrigatória não encontrada."""


class InvalidConfigError(ConfigurationError):
    """Valor de configuração inválido (tipo, formato, faixa)."""


class ConfigMigrationError(ConfigurationError):
    """Falha ao migrar configuração de versão antiga."""


# ---------------------------------------------------------------------------
# Database Errors
# ---------------------------------------------------------------------------


class DatabaseUnavailable(JarvisError):
    """O banco local não pode ser lido/gravado (disco, permissão, antivirus, WAL)."""


class DatabaseConnectionError(DatabaseUnavailable):
    """Falha ao estabelecer conexão com o banco."""


class DatabaseSchemaError(DatabaseUnavailable):
    """Esquema do banco incompatível ou corrompido."""


class DatabaseTransactionError(DatabaseUnavailable):
    """Falha em transação (deadlock, constraint, timeout)."""


# ---------------------------------------------------------------------------
# Provider Errors (LLM)
# ---------------------------------------------------------------------------


class ProviderError(JarvisError):
    """Falha devolvida por um provedor de modelo."""

    status_code: int | None = None

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        details: dict[str, object] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, details=details, cause=cause)
        self.status_code = status_code


class ProviderUnavailable(ProviderError):
    """Provedor não está acessível ou não está configurado."""


class ProviderAuthError(ProviderError):
    """Credenciais inválidas ou expiradas para o provedor."""


class ProviderRateLimitError(ProviderError):
    """Rate limit atingido — retry-after recomendado."""

    retry_after_seconds: float | None = None

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        status_code: int | None = 429,
        details: dict[str, object] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code, details=details, cause=cause)
        self.retry_after_seconds = retry_after_seconds


class ProviderTimeoutError(ProviderError):
    """Timeout na requisição ao provedor."""


class ProviderModelError(ProviderError):
    """Modelo solicitado não disponível ou incompatível."""


class NoProviderAvailable(ProviderError):
    """Nenhum provedor conseguiu atender a requisição (todos falharam)."""


class ProviderStreamingError(ProviderError):
    """Erro durante streaming de resposta."""


# ---------------------------------------------------------------------------
# Tool Errors
# ---------------------------------------------------------------------------


class ToolError(JarvisError):
    """Falha recuperável na execução de uma ferramenta do agente."""

    tool_name: str | None = None
    is_retryable: bool = True

    def __init__(
        self,
        message: str,
        *,
        tool_name: str | None = None,
        is_retryable: bool = True,
        details: dict[str, object] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, details=details, cause=cause)
        self.tool_name = tool_name
        self.is_retryable = is_retryable


class PermissionDenied(ToolError):
    """A ação está fora do que as permissões do agente autorizam."""

    is_retryable = False


class ToolNotFoundError(ToolError):
    """Ferramenta solicitada não existe no registry."""

    is_retryable = False


class ToolValidationError(ToolError):
    """Argumentos da ferramenta falharam na validação (schema, tipos)."""

    is_retryable = False


class ToolExecutionError(ToolError):
    """Erro durante execução da ferramenta (não validação)."""


class ToolTimeoutError(ToolExecutionError):
    """Timeout na execução da ferramenta."""


class SandboxError(ToolError):
    """Erro originado no SandboxExecutor."""

    is_retryable = False


class SandboxInitializationError(SandboxError):
    """Falha na inicialização do sandbox (fail-closed)."""


class SandboxValidationError(SandboxError):
    """Validação de executável/argumentos falhou."""


class SandboxExecutionError(SandboxError):
    """Erro durante execução no sandbox (timeout, OOM, crash)."""


# ---------------------------------------------------------------------------
# Network / External Errors
# ---------------------------------------------------------------------------


class NetworkError(JarvisError):
    """Erro de conectividade de rede (DNS, TCP, TLS)."""

    is_retryable = True


class DNSResolutionError(NetworkError):
    """Falha ao resolver hostname."""


class ConnectionRefusedError(NetworkError):
    """Conexão recusada pelo host remoto."""


class TLSError(NetworkError):
    """Falha na validação TLS/certificado."""


class HTTPError(NetworkError):
    """Resposta HTTP com status de erro (4xx, 5xx).

    Attributes:
        status_code: Código HTTP da resposta.
        response_body: Corpo da resposta (truncado se grande).
    """

    status_code: int

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        response_body: str | None = None,
        details: dict[str, object] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, details=details, cause=cause)
        self.status_code = status_code
        if response_body:
            self.details["response_body"] = response_body[:1000]


# ---------------------------------------------------------------------------
# File / Filesystem Errors
# ---------------------------------------------------------------------------


class FilesystemError(JarvisError):
    """Erro de sistema de arquivos (permissão, não existe, disco cheio)."""

    path: str | None = None


class FileNotFoundError(FilesystemError):
    """Arquivo ou diretório não encontrado."""


class PermissionError(FilesystemError):
    """Permissão negada para operação no filesystem."""


class DiskSpaceError(FilesystemError):
    """Espaço em disco insuficiente."""


# ---------------------------------------------------------------------------
# Cognitive / Agent Errors
# ---------------------------------------------------------------------------


class CognitiveError(JarvisError):
    """Erro no motor cognitivo / pipeline de raciocínio."""


class CognitionTimeoutError(CognitiveError):
    """Timeout no pipeline de raciocínio."""


class ContextWindowError(CognitiveError):
    """Contexto excede janela do modelo."""


class ReasoningError(CognitiveError):
    """Falha no step de raciocínio (planning, reflection)."""


# ---------------------------------------------------------------------------
# MCP Errors
# ---------------------------------------------------------------------------


class MCPError(JarvisError):
    """Erro no Model Context Protocol."""


class MCPConnectionError(MCPError):
    """Falha na conexão com servidor MCP."""


class MCPToolError(MCPError):
    """Erro na execução de tool via MCP."""


# ---------------------------------------------------------------------------
# Voice / Audio Errors
# ---------------------------------------------------------------------------


class VoiceError(JarvisError):
    """Erro no pipeline de voz (STT/TTS/WakeWord)."""


class STTError(VoiceError):
    """Erro no Speech-to-Text."""


class TTSError(VoiceError):
    """Erro no Text-to-Speech."""


class WakeWordError(VoiceError):
    """Erro no detector de wake word."""


# ---------------------------------------------------------------------------
# Scheduler / Routine Errors
# ---------------------------------------------------------------------------


class SchedulerError(JarvisError):
    """Erro no agendador de rotinas."""


class RoutineError(JarvisError):
    """Erro na execução de rotina."""


# ---------------------------------------------------------------------------
# Serialization / Data Errors
# ---------------------------------------------------------------------------


class SerializationError(JarvisError):
    """Erro de serialização/desserialização (JSON, msgpack, etc)."""


class ValidationError(JarvisError):
    """Erro de validação de dados (Pydantic, schema customizado).

    Attributes:
        errors: Lista de erros de validação estruturados.
    """

    errors: list[dict[str, object]]

    def __init__(
        self,
        message: str,
        *,
        errors: list[dict[str, object]] | None = None,
        details: dict[str, object] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, details=details, cause=cause)
        self.errors = errors or []


# ---------------------------------------------------------------------------
# Utility: exception grouping helpers
# ---------------------------------------------------------------------------


# Tuplas para uso em `except` clauses
CONFIGURATION_ERRORS = (
    ConfigurationError,
    MissingConfigError,
    InvalidConfigError,
    ConfigMigrationError,
)

DATABASE_ERRORS = (
    DatabaseUnavailable,
    DatabaseConnectionError,
    DatabaseSchemaError,
    DatabaseTransactionError,
)

PROVIDER_ERRORS = (
    ProviderError,
    ProviderUnavailable,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderModelError,
    NoProviderAvailable,
    ProviderStreamingError,
)

TOOL_ERRORS = (
    ToolError,
    PermissionDenied,
    ToolNotFoundError,
    ToolValidationError,
    ToolExecutionError,
    ToolTimeoutError,
    SandboxError,
    SandboxInitializationError,
    SandboxValidationError,
    SandboxExecutionError,
)

NETWORK_ERRORS = (
    NetworkError,
    DNSResolutionError,
    ConnectionRefusedError,
    TLSError,
    HTTPError,
)

FILESYSTEM_ERRORS = (
    FilesystemError,
    FileNotFoundError,
    PermissionError,
    DiskSpaceError,
)

COGNITIVE_ERRORS = (
    CognitiveError,
    CognitionTimeoutError,
    ContextWindowError,
    ReasoningError,
)

MCP_ERRORS = (
    MCPError,
    MCPConnectionError,
    MCPToolError,
)

VOICE_ERRORS = (
    VoiceError,
    STTError,
    TTSError,
    WakeWordError,
)

SCHEDULER_ERRORS = (
    SchedulerError,
    RoutineError,
)

SERIALIZATION_ERRORS = (
    SerializationError,
    ValidationError,
)

# Todas as exceções do JARVIS (para `except JARVIS_ERRORS`)
JARVIS_ERRORS = (
    JarvisError,
    *CONFIGURATION_ERRORS,
    *DATABASE_ERRORS,
    *PROVIDER_ERRORS,
    *TOOL_ERRORS,
    *NETWORK_ERRORS,
    *FILESYSTEM_ERRORS,
    *COGNITIVE_ERRORS,
    *MCP_ERRORS,
    *VOICE_ERRORS,
    *SCHEDULER_ERRORS,
    *SERIALIZATION_ERRORS,
)
