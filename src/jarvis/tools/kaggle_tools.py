"""Kaggle Cloud Compute Tools - registered in tool registry."""

from __future__ import annotations
from typing import Any
from jarvis.tools.base import Tool, ToolResult, Risk
from jarvis.tools.context import ToolContext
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
    security_mgr: KaggleSecurityManager,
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
                    display=f"Kaggle ({request.instance_type.value}): {result.execution_time_seconds:.1f}s",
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
            "model": {
                "type": "string",
                "enum": ["tiny", "base", "small", "medium", "large-v3"],
                "default": "large-v3",
            },
        },
        "required": ["audio_path"],
        "additionalProperties": False,
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not _execution_engine:
            return ToolResult.failure("Kaggle Execution Engine não inicializado")

        # Security check for audio content
        check = _security_manager.check_data_transfer(f"audio_file:{args['audio_path']}")
        if not check.allowed:
            return ToolResult.failure(f"Transferência bloqueada: {check.reason}")

        try:
            result = await _execution_engine.execute_whisper(
                args["audio_path"], args.get("model", "large-v3")
            )
            if result.success:
                return ToolResult(
                    ok=True, content=result.output, display="Whisper transcrito no Kaggle GPU"
                )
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
            "dataset_slug": {
                "type": "string",
                "description": "Slug do dataset no Kaggle (ex: 'user/dataset')",
            },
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
            result = await _execution_engine.execute_data_processing(
                args["dataset_slug"], args["script"]
            )
            if result.success:
                return ToolResult(
                    ok=True, content=result.output, display="Processamento de dados concluído"
                )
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
- Sessões ativas: {usage["concurrent_sessions"]}/{usage["max_concurrent_sessions"]}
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
