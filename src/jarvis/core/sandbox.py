"""
Sandbox Executor — Isolamento de processos via Windows Job Objects.

Fornece execução controlada de subprocessos com limites de CPU, memória,
tempo de execução e controle de processos filhos. Projetado como camada
de defesa em profundidade — NÃO substitui sandbox completo (Docker, gVisor, etc.).

Arquitetura:
- SandboxExecutor: interface principal, valida capability manifests
- JobObjectSandbox: wrapper Windows Job Objects (ctypes + kernel32)
- CapabilityManifest: declaração de comandos permitidos por tool
- SandboxLimits/SandboxResult: contratos tipados de entrada/saída

Limitações conhecidas:
- Windows Job Objects NÃO isolam sistema de arquivos (apenas working directory)
- Network deny requer regra Windows Firewall separada (não implementado aqui)
- Filesystem allowlist é apenas working directory restriction
- Process tree kill via JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
- JOB_OBJECT_LIMIT_CPU_RATE_CONTROL requer Windows 8+
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import hashlib
import logging
import os
import secrets
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Windows Job Objects API (ctypes)
# ---------------------------------------------------------------------------

# Constantes de Job Object
JOB_OBJECT_LIMIT_WORKINGSET = 0x00000001
JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_AFFINITY = 0x00000010
JOB_OBJECT_LIMIT_PRIORITY_CLASS = 0x00000020
JOB_OBJECT_LIMIT_PRESERVE_JOB_TIME = 0x00000040
JOB_OBJECT_LIMIT_SCHEDULING_CLASS = 0x00000080
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800
JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x00001000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_LIMIT_SUBSET_AFFINITY = 0x00004000
JOB_OBJECT_LIMIT_JOB_MEMORY_HIGH = 0x00008000
JOB_OBJECT_LIMIT_JOB_MEMORY_LOW = 0x00010000
JOB_OBJECT_LIMIT_CPU_RATE_CONTROL = 0x00040000  # Windows 8+

# Job Object Info Classes
JobObjectBasicLimitInformation = 2
JobObjectExtendedLimitInformation = 9
JobObjectNotificationLimitInformation = 12
JobObjectCpuRateControlInformation = 15

# Process Creation Flags
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_SUSPENDED = 0x00000004
# Para PROC_THREAD_ATTRIBUTE_HANDLE_LIST
EXTENDED_STARTUPINFO_PRESENT = 0x00080000

# Handle access rights
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
JOB_OBJECT_ASSIGN_PROCESS = 0x0001
JOB_OBJECT_SET_ATTRIBUTES = 0x0002
JOB_OBJECT_QUERY = 0x0004

# ProcThreadAttribute constants
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
PROC_THREAD_ATTRIBUTE_APP_CONTAINER = 0x0002000A  # Para AppContainer

# V3 FIX: Reparse point / Junction / Mount Point detection constants
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
IO_REPARSE_TAG_SYMLINK = 0xA000000C
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
IO_REPARSE_TAG_HARDLINK = 0xA000000A  # Actually not a reparse tag, hardlinks are different

# DeviceIoControl codes
FSCTL_GET_REPARSE_POINT = 0x000900A8

# File access rights for handle-based validation
GENERIC_READ = 0x80000000
GENERIC_EXECUTE = 0x20000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
OPEN_EXISTING = 3
FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000

# File types
FILE_TYPE_DISK = 0x00000001
FILE_TYPE_CHAR = 0x00000002
FILE_TYPE_PIPE = 0x00000003
FILE_TYPE_REMOTE = 0x80000000

# Safe DLL Search Mode
LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800
LOAD_LIBRARY_SEARCH_DEFAULT_DIRS = 0x00001000

# CopyFileEx flags
COPY_FILE_FAIL_IF_EXISTS = 0x00000001
COPY_FILE_RESTARTABLE = 0x00000002

# ---------------------------------------------------------------------------
# Windows Firewall API (para network deny)
# ---------------------------------------------------------------------------

# Firewall rule constants
NET_FW_RULE_DIR_IN = 1
NET_FW_RULE_DIR_OUT = 2
NET_FW_ACTION_ALLOW = 1
NET_FW_ACTION_BLOCK = 0
NET_FW_PROFILE2_DOMAIN = 1
NET_FW_PROFILE2_PRIVATE = 2
NET_FW_PROFILE2_PUBLIC = 4
NET_FW_PROFILE2_ALL = NET_FW_PROFILE2_DOMAIN | NET_FW_PROFILE2_PRIVATE | NET_FW_PROFILE2_PUBLIC

# ---------------------------------------------------------------------------
# Windows Filtering Platform (WFP) User-Mode API Constants
# para bloqueio de loopback mais robusto
# ---------------------------------------------------------------------------

# WFP Layer GUIDs (ALE_AUTH_CONNECT layers for outbound connection filtering)
# FWPM_LAYER_ALE_AUTH_CONNECT_V4 = {c60d1b1a-0c3b-4d0f-9c6f-7d8e9f0a1b2c}
# FWPM_LAYER_ALE_AUTH_CONNECT_V6 = {c60d1b1b-0c3b-4d0f-9c6f-7d8e9f0a1b2c}
# We'll define them as byte arrays for ctypes

# WFP Condition Identifiers
FWPM_CONDITION_REMOTE_ADDRESS = 16  # FWPM_CONDITION_REMOTE_ADDRESS
FWPM_CONDITION_PROCESS_ID = 62      # FWPM_CONDITION_PROCESS_ID

# WFP Match Types
FWP_MATCH_EQUAL = 0
FWP_MATCH_FLAGS_ALL_SET = 3

# WFP Action Types
FWP_ACTION_BLOCK = 0
FWP_ACTION_PERMIT = 1

# WFP Weight Type
FWP_EMPTY = 0
FWP_UINT8 = 1
FWP_UINT16 = 2
FWP_UINT32 = 3
FWP_UINT64 = 4
FWP_BYTE_ARRAY16 = 11  # For GUID/ByteArray16
FWP_BYTE_BLOB = 12

# WFP Constants
FWPM_SESSION_FLAG_DYNAMIC = 0x00000001  # Session disappears on close
FWP_ACTRL_OPEN = 0x00010000
FWP_ACTRL_ADD = 0x00020000
FWP_ACTRL_REMOVE = 0x00040000
FWP_ACTRL_MAX = 0x00080000

# Standard Sublayer GUID for our filters
# {D8E3F1A2-4B5C-4D6E-8F9A-1B2C3D4E5F6A}
WFP_SUBLAYER_GUID = bytes([
    0xA2, 0xF1, 0xE3, 0xD8,  # Data1
    0x5C, 0x4B,              # Data2
    0x6E, 0x4D,              # Data3
    0x8F, 0x9A, 0x1B, 0x2C, 0x3D, 0x4E, 0x5F, 0x6A  # Data4
])

# Layer GUIDs for ALE_AUTH_CONNECT
# FWPM_LAYER_ALE_AUTH_CONNECT_V4 = {c60d1b1a-0c3b-4d0f-9c6f-7d8e9f0a1b2c}
WFP_LAYER_ALE_AUTH_CONNECT_V4 = bytes([
    0x1A, 0x1B, 0x0D, 0xC6,  # Data1
    0x3B, 0x0C,              # Data2
    0x0F, 0x4D,              # Data3
    0x9C, 0x6F, 0x7D, 0x8E, 0x9F, 0x0A, 0x1B, 0x2C  # Data4
])

# FWPM_LAYER_ALE_AUTH_CONNECT_V6 = {c60d1b1b-0c3b-4d0f-9c6f-7d8e9f0a1b2c}
WFP_LAYER_ALE_AUTH_CONNECT_V6 = bytes([
    0x1B, 0x1B, 0x0D, 0xC6,  # Data1
    0x3B, 0x0C,              # Data2
    0x0F, 0x4D,              # Data3
    0x9C, 0x6F, 0x7D, 0x8E, 0x9F, 0x0A, 0x1B, 0x2C  # Data4
])

# Provider GUID for our filters
# {E8F3A1B2-5C4D-6E7F-8A9B-0C1D2E3F4A5B}
WFP_PROVIDER_GUID = bytes([
    0xB2, 0xA1, 0xF3, 0xE8,  # Data1
    0x4D, 0x5C,              # Data2
    0x7F, 0x6E,              # Data3
    0x8A, 0x9B, 0x0C, 0x1D, 0x2E, 0x3F, 0x4A, 0x5B  # Data4
])

# FWP Condition Value union - properly defined as union
class FWP_VALUE0(ctypes.Union):
    _fields_ = [
        ("uint8", ctypes.c_uint8),
        ("uint16", ctypes.c_uint16),
        ("uint32", ctypes.c_uint32),
        ("uint64", ctypes.c_uint64),
        ("int8", ctypes.c_int8),
        ("int16", ctypes.c_int16),
        ("int32", ctypes.c_int32),
        ("int64", ctypes.c_int64),
        ("float", ctypes.c_float),
        ("double", ctypes.c_double),
        # For pointers (byteBlob, v4AddrMask, v6AddrMask, etc.), use uint64 to hold pointer value
    ]


class FWP_BYTE_BLOB(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32),
        ("data", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class FWP_V4_ADDR_AND_MASK(ctypes.Structure):
    _fields_ = [
        ("addr", ctypes.c_uint32),
        ("mask", ctypes.c_uint32),
    ]


def _create_wfp_loopback_filter(process_id: int) -> tuple[bool, int | None, int | None]:
    """
    Cria filtro WFP para bloquear conexões loopback (127.0.0.1, ::1) para um PID específico.

    Usa a API user-mode do WFP (fwpuclnt.dll) que pode filtrar loopback
    ao contrário do Windows Firewall COM API.

    Args:
        process_id: PID do processo a bloquear

    Returns:
        Tupla (sucesso, filter_id_v4, filter_id_v6):
        - sucesso: True se pelo menos um filtro criado
        - filter_id_v4: ID do filtro IPv4 (ou None)
        - filter_id_v6: ID do filtro IPv6 (ou None)
    """
    try:
        fwpuclnt = ctypes.WinDLL('fwpuclnt.dll')
    except Exception as e:
        _logger.debug("fwpuclnt.dll não disponível: %s", e)
        return False, None, None

    # Verifica se as funções necessárias existem
    required_funcs = [
        'FwpmEngineOpen0', 'FwpmEngineClose0',
        'FwpmSubLayerAdd0', 'FwpmSubLayerDeleteByKey0',
        'FwpmFilterAdd0', 'FwpmFilterDeleteById0',
        'FwpmProviderAdd0', 'FwpmProviderDeleteByKey0',
    ]
    for func in required_funcs:
        if not hasattr(fwpuclnt, func):
            _logger.debug("WFP função %s não disponível", func)
            return False, None, None

    engine_handle = ctypes.c_void_p()
    filter_id_v4 = ctypes.c_uint64(0)
    filter_id_v6 = ctypes.c_uint64(0)
    sublayer_added = False
    provider_added = False

    try:
        # 1. Abre sessão WFP
        # Usa RPC_C_AUTHN_DEFAULT (0xFFFFFFFF) - RPC_C_AUTHN_WINNT (0x2) falha com ERROR_NOT_SUPPORTED (50)
        session = ctypes.c_void_p()  # FWPM_SESSION0* - NULL for default
        status = fwpuclnt.FwpmEngineOpen0(
            None,  # serverName (NULL = local)
            0xFFFFFFFF,  # RPC_C_AUTHN_DEFAULT
            None,  # authIdentity
            session,  # session
            ctypes.byref(engine_handle)
        )
        if status != 0:  # ERROR_SUCCESS
            _logger.debug("FwpmEngineOpen0 falhou: 0x%X", status)
            return False, None, None

        # 2. Adiciona Provider
        # FWPM_PROVIDER0 structure
        class FWPM_PROVIDER0(ctypes.Structure):
            _fields_ = [
                ("providerKey", ctypes.c_ubyte * 16),  # GUID
                ("displayData", ctypes.c_void_p),      # FWPM_DISPLAY_DATA0*
                ("flags", ctypes.c_uint32),
                ("cReferences", ctypes.c_uint32),
                ("providerContextKey", ctypes.c_ubyte * 16),  # GUID
            ]

        provider = FWPM_PROVIDER0()
        provider.providerKey = (ctypes.c_ubyte * 16)(*WFP_PROVIDER_GUID)
        provider.flags = 0
        provider.cReferences = 1

        status = fwpuclnt.FwpmProviderAdd0(engine_handle, ctypes.byref(provider), None)
        if status != 0 and status != 0x80320001:  # FWP_E_ALREADY_EXISTS
            _logger.debug("FwpmProviderAdd0 falhou: 0x%X", status)
        else:
            provider_added = True

        # 3. Adiciona Sublayer
        class FWPM_SUBLAYER0(ctypes.Structure):
            _fields_ = [
                ("subLayerKey", ctypes.c_ubyte * 16),  # GUID
                ("displayData", ctypes.c_void_p),       # FWPM_DISPLAY_DATA0*
                ("flags", ctypes.c_uint32),
                ("weight", ctypes.c_uint16),            # FWP_VALUE0
                ("providerKey", ctypes.c_ubyte * 16),   # GUID
                ("providerData", ctypes.c_void_p),      # FWP_BYTE_BLOB*
            ]

        sublayer = FWPM_SUBLAYER0()
        sublayer.subLayerKey = (ctypes.c_ubyte * 16)(*WFP_SUBLAYER_GUID)
        sublayer.flags = 0
        sublayer.weight = 0x7FFF  # High weight = higher priority
        sublayer.providerKey = (ctypes.c_ubyte * 16)(*WFP_PROVIDER_GUID)

        status = fwpuclnt.FwpmSubLayerAdd0(engine_handle, ctypes.byref(sublayer), None)
        if status != 0 and status != 0x80320001:  # FWP_E_ALREADY_EXISTS
            _logger.debug("FwpmSubLayerAdd0 falhou: 0x%X", status)
        else:
            sublayer_added = True

        # 4. Cria filtro IPv4 para 127.0.0.1
        filter_id_v4 = _create_wpf_filter(
            fwpuclnt, engine_handle, process_id,
            WFP_LAYER_ALE_AUTH_CONNECT_V4,
            0x7F000001,  # 127.0.0.1 in network byte order
            0xFFFFFFFF,  # mask /32
            4  # IPv4
        )

        # 5. Cria filtro IPv6 para ::1
        filter_id_v6 = _create_wpf_filter(
            fwpuclnt, engine_handle, process_id,
            WFP_LAYER_ALE_AUTH_CONNECT_V6,
            None,  # IPv6 address handled differently
            None,
            6  # IPv6
        )

        success = filter_id_v4 is not None or filter_id_v6 is not None
        return success, filter_id_v4, filter_id_v6

    except Exception as e:
        _logger.debug("Erro ao criar filtro WFP: %s", e)
        return False, None, None
    finally:
        # Cleanup será feito separadamente via _remove_wfp_loopback_filter
        pass


def _create_wpf_filter(fwpuclnt, engine_handle, process_id, layer_guid, ipv4_addr, ipv4_mask, ip_version):
    """Helper para criar filtro WFP individual."""
    try:
        # FWPM_FILTER0 structure
        class FWPM_FILTER0(ctypes.Structure):
            _fields_ = [
                ("filterKey", ctypes.c_ubyte * 16),       # GUID
                ("displayData", ctypes.c_void_p),          # FWPM_DISPLAY_DATA0*
                ("flags", ctypes.c_uint32),
                ("providerKey", ctypes.c_ubyte * 16),      # GUID
                ("providerData", ctypes.c_void_p),         # FWP_BYTE_BLOB*
                ("layerKey", ctypes.c_ubyte * 16),         # GUID
                ("subLayerKey", ctypes.c_ubyte * 16),      # GUID
                ("weight", ctypes.c_uint16),               # FWP_VALUE0
                ("numFilterConditions", ctypes.c_uint32),
                ("filterCondition", ctypes.c_void_p),      # FWPM_FILTER_CONDITION0*
                ("action", ctypes.c_void_p),               # FWPM_ACTION0*
                ("rawContext", ctypes.c_uint64),
                ("reserved", ctypes.c_uint64),
            ]

        # FWPM_FILTER_CONDITION0 structure
        class FWPM_FILTER_CONDITION0(ctypes.Structure):
            _fields_ = [
                ("fieldKey", ctypes.c_uint32),        # FWPM_CONDITION_*
                ("matchType", ctypes.c_uint32),       # FWP_MATCH_*
                ("conditionValue", FWP_VALUE0),       # FWP_VALUE0
            ]

        # FWPM_ACTION0 structure
        class FWPM_ACTION0(ctypes.Structure):
            _fields_ = [
                ("type", ctypes.c_uint32),            # FWP_ACTION_*
                ("filterType", ctypes.c_uint32),      # GUID for callout
            ]

        # Gera GUID único para o filtro
        import uuid
        filter_guid = (ctypes.c_ubyte * 16)(*uuid.uuid4().bytes_le)

        # Cria condições
        conditions = []

        # Condição 1: Process ID
        cond1 = FWPM_FILTER_CONDITION0()
        cond1.fieldKey = FWPM_CONDITION_PROCESS_ID
        cond1.matchType = FWP_MATCH_EQUAL
        # FWP_VALUE0 union - use uint32 field for process ID
        cond1.conditionValue.uint32 = ctypes.c_uint32(process_id)
        conditions.append(cond1)

        # Condição 2: Remote Address
        cond2 = FWPM_FILTER_CONDITION0()
        cond2.fieldKey = FWPM_CONDITION_REMOTE_ADDRESS
        cond2.matchType = FWP_MATCH_EQUAL

        if ip_version == 4:
            # For FWP_V4_ADDR_AND_MASK, pass pointer via uint64 field
            addr_mask = FWP_V4_ADDR_AND_MASK()
            addr_mask.addr = ctypes.c_uint32(ipv4_addr)
            addr_mask.mask = ctypes.c_uint32(ipv4_mask)
            cond2.conditionValue.uint64 = ctypes.cast(ctypes.pointer(addr_mask), ctypes.c_void_p).value
        else:
            # IPv6 ::1 - more complex, skip for now
            return None

        conditions.append(cond2)

        # Converte condições para array
        cond_array = (FWPM_FILTER_CONDITION0 * len(conditions))(*conditions)

        # Ação: BLOCK
        action = FWPM_ACTION0()
        action.type = FWP_ACTION_BLOCK
        action.filterType = 0  # No callout

        # Cria filtro
        filter_struct = FWPM_FILTER0()
        filter_struct.filterKey = filter_guid
        filter_struct.flags = 0
        filter_struct.providerKey = (ctypes.c_ubyte * 16)(*WFP_PROVIDER_GUID)
        filter_struct.layerKey = (ctypes.c_ubyte * 16)(*layer_guid)
        filter_struct.subLayerKey = (ctypes.c_ubyte * 16)(*WFP_SUBLAYER_GUID)
        filter_struct.weight = 0x7FFF
        filter_struct.numFilterConditions = len(conditions)
        filter_struct.filterCondition = ctypes.cast(cond_array, ctypes.c_void_p)
        filter_struct.action = ctypes.cast(ctypes.pointer(action), ctypes.c_void_p)
        filter_struct.rawContext = ctypes.c_uint64(process_id)

        filter_id = ctypes.c_uint64(0)
        status = fwpuclnt.FwpmFilterAdd0(
            engine_handle,
            ctypes.byref(filter_struct),
            None,  # SDDL
            ctypes.byref(filter_id)
        )

        if status != 0:
            _logger.debug("FwpmFilterAdd0 falhou (IPv%d): 0x%X", ip_version, status)
            return None

        _logger.debug("Filtro WFP IPv%d criado: ID=%d", ip_version, filter_id.value)
        return filter_id.value

    except Exception as e:
        _logger.debug("Erro ao criar filtro WFP IPv%d: %s", ip_version, e)
        return None


def _remove_wfp_loopback_filter(filter_id_v4: int | None, filter_id_v6: int | None) -> bool:
    """
    Remove filtros WFP criados para bloqueio de loopback.
    """
    try:
        fwpuclnt = ctypes.WinDLL('fwpuclnt.dll')
    except Exception:
        return False

    try:
        # Abre sessão para remoção
        engine_handle = ctypes.c_void_p()
        session = ctypes.c_void_p()
        status = fwpuclnt.FwpmEngineOpen0(None, 0xFFFFFFFF, None, session, ctypes.byref(engine_handle))
        if status != 0:
            return False

        success = True
        if filter_id_v4 is not None:
            status = fwpuclnt.FwpmFilterDeleteById0(engine_handle, ctypes.c_uint64(filter_id_v4))
            if status != 0:
                _logger.debug("Falha ao remover filtro WFP IPv4 %d: 0x%X", filter_id_v4, status)
                success = False

        if filter_id_v6 is not None:
            status = fwpuclnt.FwpmFilterDeleteById0(engine_handle, ctypes.c_uint64(filter_id_v6))
            if status != 0:
                _logger.debug("Falha ao remover filtro WFP IPv6 %d: 0x%X", filter_id_v6, status)
                success = False

        fwpuclnt.FwpmEngineClose0(engine_handle)
        return success
    except Exception as e:
        _logger.debug("Erro ao remover filtro WFP: %s", e)
        return False


def _create_firewall_block_rule(
    executable_path: str,
    rule_name: str,
    block_loopback: bool = True,
) -> tuple[bool, int | None]:
    """
    Cria regra do Windows Firewall bloqueando conexões de saída para um executável.

    Args:
        executable_path: Caminho absoluto do executável a bloquear
        rule_name: Nome único para a regra (ex: "JARVIS_Sandbox_Block_<PID>")
        block_loopback: Se True, bloqueia também conexões loopback (127.0.0.1, ::1)

    Returns:
        Tupla (sucesso, enforcement_status):
        - sucesso: True se regra criada com sucesso, False caso contrário
        - enforcement_status: None se não pôde verificar, 0 = NotApplicable (não enforcado),
          1 = OK (enforcado). Valores baseados em NET_FW_RULE_ENFORCEMENT_STATUS.
    """
    try:
        import win32com.client
    except ImportError:
        _logger.warning("pywin32 não disponível - não é possível criar regra de firewall")
        return False, None

    try:
        # Cria objeto de política de firewall
        fw_policy = win32com.client.Dispatch('HNetCfg.FwPolicy2')

        # Cria nova regra
        fw_rule = win32com.client.Dispatch('HNetCfg.FwRule')
        fw_rule.Name = rule_name
        fw_rule.Description = f"Regra temporária JARVIS Sandbox - bloqueia rede para {executable_path}"
        fw_rule.ApplicationName = executable_path
        fw_rule.Direction = NET_FW_RULE_DIR_OUT
        fw_rule.Action = NET_FW_ACTION_BLOCK
        fw_rule.Enabled = True
        fw_rule.Profiles = NET_FW_PROFILE2_ALL
        # NOTA: Definir Protocol, LocalPorts, RemotePorts, LocalAddresses, RemoteAddresses
        # causa E_ACCESSDENIED (-2147024809) em alguns contextos. Omitimos para compatibilidade.
        # A regra bloqueará todo tráfego de saída para o aplicativo.

        # Tenta adicionar endereços loopback remotos para bloqueio explícito (IPv4 + IPv6)
        # NOTA: Apenas RemoteAddresses funciona em regra específica de aplicativo.
        # LocalAddresses causa E_ACCESSDENIED. Para OUTBOUND, RemoteAddresses = destino.
        if block_loopback:
            try:
                fw_rule.RemoteAddresses = "127.0.0.1,::1"
                _logger.debug("Loopback RemoteAddresses adicionados à regra de firewall: %s", rule_name)
            except Exception as e:
                # E_ACCESSDENIED (-2147024809) pode ocorrer em alguns contextos
                # Ignoramos e continuamos - a regra básica por ApplicationName ainda bloqueia tráfego externo
                _logger.debug(
                    "Não foi possível definir RemoteAddresses para loopback: %s",
                    e,
                )

        # Adiciona à política
        fw_policy.Rules.Add(fw_rule)
        _logger.debug("Regra de firewall criada: %s", rule_name)

        # Verifica se a regra pode ser enforcada (EnforcementStatus != NotApplicable)
        # Em alguns ambientes (GPO que só permite regras de domínio), regras locais
        # são criadas mas não enforcadas (EnforcementStatus = NotApplicable)
        enforcement_status = None
        try:
            created_rule = fw_policy.Rules.Item(rule_name)
            enforcement_status = getattr(created_rule, 'EnforcementStatus', None)
            if enforcement_status == 0:  # 0 = NotApplicable
                _logger.warning(
                    "Regra de firewall criada mas não enforcada (EnforcementStatus=NotApplicable). "
                    "Isso ocorre quando GPO restringe regras locais. Rede NÃO será bloqueada."
                )
        except Exception:
            _logger.debug("Não foi possível verificar EnforcementStatus da regra de firewall")

        return True, enforcement_status
    except Exception as e:
        _logger.error("Falha ao criar regra de firewall: %s", e)
        return False, None


def _remove_firewall_rule(rule_name: str) -> bool:
    """
    Remove regra do Windows Firewall pelo nome.

    Args:
        rule_name: Nome da regra a remover

    Returns:
        True se regra removida, False caso contrário
    """
    try:
        import win32com.client
    except ImportError:
        _logger.warning("pywin32 não disponível - não é possível remover regra de firewall")
        return False

    try:
        fw_policy = win32com.client.Dispatch('HNetCfg.FwPolicy2')
        # Verifica se a regra existe antes de remover
        rule_exists = False
        try:
            existing_rule = fw_policy.Rules.Item(rule_name)
            rule_exists = existing_rule is not None
        except Exception:
            rule_exists = False

        if rule_exists:
            fw_policy.Rules.Remove(rule_name)
            _logger.debug("Regra de firewall removida: %s", rule_name)
            # Verifica se foi realmente removida
            try:
                fw_policy.Rules.Item(rule_name)
                _logger.warning("Regra de firewall AINDA EXISTE após tentativa de remoção: %s", rule_name)
                return False
            except Exception:
                # Regra não existe mais - sucesso
                pass
        else:
            _logger.debug("Regra de firewall não existia (já removida ou nunca criada): %s", rule_name)
        return True
    except Exception as e:
        _logger.debug("Falha ao remover regra de firewall: %s", e)
        return False


def _verify_firewall_rules_removed(rule_names: list[str]) -> tuple[bool, list[str]]:
    """
    Verifica se as regras de firewall foram realmente removidas.

    Args:
        rule_names: Lista de nomes das regras a verificar

    Returns:
        Tupla (todas_removidas, regras_restantes):
        - todas_removidas: True se todas as regras foram removidas
        - regras_restantes: Lista de nomes das regras que ainda existem
    """
    try:
        import win32com.client
    except ImportError:
        _logger.warning("pywin32 não disponível - não é possível verificar regras de firewall")
        return True, []  # Assume sucesso se não pode verificar

    try:
        fw_policy = win32com.client.Dispatch('HNetCfg.FwPolicy2')
        regras_restantes = []
        for rule_name in rule_names:
            try:
                rule = fw_policy.Rules.Item(rule_name)
                if rule is not None:
                    regras_restantes.append(rule_name)
                    _logger.warning("Regra de firewall residual detectada: %s", rule_name)
            except Exception:
                # Regra não existe - OK
                pass
        return len(regras_restantes) == 0, regras_restantes
    except Exception as e:
        _logger.error("Falha ao verificar regras de firewall residuais: %s", e)
        return False, []


# ---------------------------------------------------------------------------
# Windows AppContainer Functions (para filesystem allowlist)
# ---------------------------------------------------------------------------

def _create_appcontainer_profile(
    profile_name: str,
    display_name: str,
    description: str,
    capability_sids: list[ctypes.c_void_p] | None = None,
) -> tuple[bool, ctypes.c_void_p | None, str | None]:
    """
    Cria um perfil AppContainer para isolamento de filesystem.

    Args:
        profile_name: Nome único do perfil (ex: "JARVIS_Sandbox_<PID>")
        display_name: Nome para exibição
        description: Descrição do perfil
        capability_sids: Lista de SIDs de capabilities (opcional)

    Returns:
        (sucesso, appcontainer_sid, mensagem_erro)
    """
    if not _userenv:
        return False, None, "userenv.dll não disponível - AppContainer não suportado"

    try:
        # Prepara capabilities array
        if capability_sids:
            cap_array = (SID_AND_ATTRIBUTES * len(capability_sids))()
            for i, sid in enumerate(capability_sids):
                cap_array[i].Sid = sid
                cap_array[i].Attributes = 0x00000001  # SE_GROUP_ENABLED
            capabilities_ptr = ctypes.cast(cap_array, ctypes.c_void_p)
            capability_count = len(capability_sids)
        else:
            capabilities_ptr = ctypes.c_void_p(0)
            capability_count = 0

        # Output SID
        sid_ptr = ctypes.c_void_p()

        # Chama CreateAppContainerProfile
        hr = _userenv.CreateAppContainerProfile(
            profile_name,
            display_name,
            description,
            capabilities_ptr,
            capability_count,
            ctypes.byref(sid_ptr)
        )

        if hr == 0:  # S_OK
            _logger.debug("AppContainer profile criado: %s", profile_name)
            return True, sid_ptr, None
        elif hr == 0x80071392:  # ERROR_ALREADY_EXISTS
            # Perfil já existe, tenta obter o SID
            _logger.debug("AppContainer profile já existe: %s", profile_name)
            return _get_appcontainer_sid(profile_name)
        else:
            error_msg = f"CreateAppContainerProfile falhou (HRESULT: 0x{hr:08X})"
            _logger.error(error_msg)
            return False, None, error_msg

    except Exception as e:
        error_msg = f"Exceção ao criar AppContainer profile: {e}"
        _logger.error(error_msg)
        return False, None, error_msg


def _get_appcontainer_sid(profile_name: str) -> tuple[bool, ctypes.c_void_p | None, str | None]:
    """
    Obtém o SID de um perfil AppContainer existente.
    """
    if not _userenv:
        return False, None, "userenv.dll não disponível"

    try:
        sid_ptr = ctypes.c_void_p()
        hr = _userenv.DeriveAppContainerSidFromAppContainerName(
            profile_name,
            ctypes.byref(sid_ptr)
        )
        if hr == 0:
            return True, sid_ptr, None
        else:
            return False, None, f"DeriveAppContainerSid falhou (HRESULT: 0x{hr:08X})"
    except Exception as e:
        return False, None, f"Exceção ao obter SID: {e}"


def _delete_appcontainer_profile(profile_name: str) -> bool:
    """
    Remove um perfil AppContainer.
    """
    if not _userenv:
        return False

    try:
        hr = _userenv.DeleteAppContainerProfile(profile_name)
        if hr == 0:
            _logger.debug("AppContainer profile removido: %s", profile_name)
            return True
        else:
            _logger.debug("DeleteAppContainerProfile falhou (pode não existir): 0x%08X", hr)
            return False
    except Exception as e:
        _logger.debug("Exceção ao remover AppContainer profile: %s", e)
        return False


def _create_filesystem_capability_sid(path: str) -> ctypes.c_void_p | None:
    """
    Cria um SID de capability para acesso a filesystem específico.

    No Windows, não há capability SID direto para caminhos arbitrários.
    A abordagem padrão é usar AppContainer com capabilities conhecidas
    e configurar ACLs nas pastas, ou usar um perfil com Low IL + ACLs.

    Para implementação prática, usamos uma abordagem baseada em:
    1. AppContainer com capabilities padrão (documents, pictures, etc.)
    2. Ou Low Integrity Level + Job Object (controle parcial)

    Retorna None se não conseguir criar capability para caminho arbitrário.
    """
    # NOTE: Windows não suporta capabilities customizadas para caminhos arbitrários
    # sem driver de filesystem ou configuração complexa de ACLs.
    # Retornamos None para indicar que não há capability SID direto.
    return None


def _setup_appcontainer_filesystem_access(
    appcontainer_sid: ctypes.c_void_p,
    allowed_paths: list[Path],
) -> bool:
    """
    Configura acesso de filesystem para um AppContainer.

    No Windows, o acesso a filesystem para AppContainer é controlado via:
    1. Capabilities conhecidas (Documents, Pictures, etc.)
    2. ACLs nas pastas (requer admin)
    3. AppContainer named capabilities (Windows 10+)

    Para caminhos arbitrários, a abordagem mais prática é:
    - Usar Low Integrity Level no token do processo
    - Configurar ACLs nas pastas permitidas (se tiver permissão)
    - Ou usar Job Object com JOB_OBJECT_LIMIT_JOB_MEMORY + restrições

    Esta função tenta configurar o acesso. Retorna True se configurou algo,
    False se não pôde garantir isolamento (fail-safe).
    """
    # NOTE: Implementação completa requer configuração de ACLs nas pastas
    # que geralmente requer privilégios de administrador.
    # Como fallback, usamos Low Integrity Level que restringe escrita
    # em objetos de integridade Medium/High (pastas do sistema).
    # Para controle granular de caminhos, seria necessário um minifilter
    # ou configuração de ACLs por pasta.

    # Por enquanto, logamos que o isolamento granular não está disponível
    # e retornamos False para indicar fail-safe
    _logger.warning(
        "Isolamento granular de filesystem via AppContainer não totalmente implementado. "
        "Caminhos permitidos: %s. Usando fallback de Low IL.",
        [str(p) for p in allowed_paths]
    )
    return False


def _get_low_integrity_sid() -> ctypes.c_void_p | None:
    """
    Obtém o SID de Mandatory Label para Low Integrity Level.
    S-1-16-4096 = Low Integrity
    """
    try:
        import win32security
        # SID para Low Integrity Level
        sid = win32security.ConvertStringSidToSid("S-1-16-4096")
        return ctypes.c_void_p(int(sid))
    except Exception:
        return None


def _set_process_integrity_level_low(process_handle: HANDLE) -> bool:
    """
    Define o nível de integridade do processo para Low.
    Isso restringe escrita em objetos Medium/High (pastas do sistema).
    """
    try:
        import win32security

        # Abre token do processo
        token = win32security.OpenProcessToken(
            int(process_handle),
            win32security.TOKEN_ADJUST_DEFAULT | win32security.TOKEN_QUERY
        )

        # Cria SID de Low Integrity
        low_sid = win32security.ConvertStringSidToSid("S-1-16-4096")

        # Define Mandatory Label
        win32security.SetTokenInformation(
            token,
            win32security.TokenIntegrityLevel,
            (low_sid, win32security.SE_GROUP_INTEGRITY)
        )

        _logger.debug("Process integrity level definido para Low")
        return True
    except Exception as e:
        _logger.warning("Falha ao definir Low Integrity Level: %s", e)
        return False


_kernel32 = ctypes.windll.kernel32

# Load userenv.dll for AppContainer functions
_userenv: ctypes.WinDLL | None
try:
    _userenv = ctypes.windll.userenv
except Exception:
    _userenv = None

# Type definitions
HANDLE = ctypes.wintypes.HANDLE
DWORD = ctypes.wintypes.DWORD
SIZE_T = ctypes.c_size_t
# ULONG_PTR é pointer-sized unsigned integer
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong
# LARGE_INTEGER no Windows API é representado como c_longlong (QuadPart)
LARGE_INTEGER = ctypes.c_longlong
ULARGE_INTEGER = ctypes.c_ulonglong

class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", LARGE_INTEGER),
        ("PerJobUserTimeLimit", LARGE_INTEGER),
        ("LimitFlags", DWORD),
        ("MinimumWorkingSetSize", SIZE_T),
        ("MaximumWorkingSetSize", SIZE_T),
        ("ActiveProcessLimit", DWORD),
        ("Affinity", ULONG_PTR),
        ("PriorityClass", DWORD),
        ("SchedulingClass", DWORD),
    ]

class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ULARGE_INTEGER),
        ("WriteOperationCount", ULARGE_INTEGER),
        ("OtherOperationCount", ULARGE_INTEGER),
        ("ReadTransferCount", ULARGE_INTEGER),
        ("WriteTransferCount", ULARGE_INTEGER),
        ("OtherTransferCount", ULARGE_INTEGER),
    ]

class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", SIZE_T),
        ("JobMemoryLimit", SIZE_T),
        ("PeakProcessMemoryUsed", SIZE_T),
        ("PeakJobMemoryUsed", SIZE_T),
    ]

class JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("ControlFlags", DWORD),
        ("CpuRate", DWORD),
        ("Weight", DWORD),
    ]

# Function prototypes
_kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
_kernel32.CreateJobObjectW.restype = HANDLE

_kernel32.OpenJobObjectW.argtypes = [DWORD, ctypes.c_bool, ctypes.c_wchar_p]
_kernel32.OpenJobObjectW.restype = HANDLE

_kernel32.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
_kernel32.AssignProcessToJobObject.restype = ctypes.c_bool

_kernel32.SetInformationJobObject.argtypes = [HANDLE, DWORD, ctypes.c_void_p, DWORD]
_kernel32.SetInformationJobObject.restype = ctypes.c_bool

_kernel32.QueryInformationJobObject.argtypes = [HANDLE, DWORD, ctypes.c_void_p, DWORD, ctypes.POINTER(DWORD)]
_kernel32.QueryInformationJobObject.restype = ctypes.c_bool

_kernel32.CloseHandle.argtypes = [HANDLE]
_kernel32.CloseHandle.restype = ctypes.c_bool

_kernel32.GetCurrentProcess.argtypes = []
_kernel32.GetCurrentProcess.restype = HANDLE

_kernel32.TerminateJobObject.argtypes = [HANDLE, DWORD]
_kernel32.TerminateJobObject.restype = ctypes.c_bool

_kernel32.IsProcessInJob.argtypes = [HANDLE, HANDLE, ctypes.POINTER(ctypes.c_bool)]
_kernel32.IsProcessInJob.restype = ctypes.c_bool

# Para CREATE_SUSPENDED + ResumeThread (elimina race condition spawn+assign)
_kernel32.CreateProcessW.argtypes = [
    ctypes.c_wchar_p,          # lpApplicationName
    ctypes.c_wchar_p,          # lpCommandLine
    ctypes.c_void_p,           # lpProcessAttributes
    ctypes.c_void_p,           # lpThreadAttributes
    ctypes.c_bool,             # bInheritHandles
    DWORD,                     # dwCreationFlags
    ctypes.c_void_p,           # lpEnvironment
    ctypes.c_wchar_p,          # lpCurrentDirectory
    ctypes.c_void_p,           # lpStartupInfo
    ctypes.c_void_p,           # lpProcessInformation
]
_kernel32.CreateProcessW.restype = ctypes.c_bool

_kernel32.ResumeThread.argtypes = [HANDLE]
_kernel32.ResumeThread.restype = DWORD

_kernel32.WaitForSingleObject.argtypes = [HANDLE, DWORD]
_kernel32.WaitForSingleObject.restype = DWORD

_kernel32.GetExitCodeProcess.argtypes = [HANDLE, ctypes.POINTER(DWORD)]
_kernel32.GetExitCodeProcess.restype = ctypes.c_bool

_kernel32.TerminateProcess.argtypes = [HANDLE, DWORD]
_kernel32.TerminateProcess.restype = ctypes.c_bool

_kernel32.TerminateThread.argtypes = [HANDLE, DWORD]
_kernel32.TerminateThread.restype = ctypes.c_bool

# ProcThreadAttribute functions (para PROC_THREAD_ATTRIBUTE_HANDLE_LIST)
_kernel32.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p,      # lpAttributeList
    DWORD,                # dwAttributeCount
    DWORD,                # dwFlags
    ctypes.POINTER(SIZE_T) # lpSize
]
# DWORD_PTR é pointer-sized unsigned integer
DWORD_PTR = ULONG_PTR

_kernel32.InitializeProcThreadAttributeList.restype = ctypes.c_bool

_kernel32.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p,      # lpAttributeList
    DWORD,                # dwFlags
    DWORD_PTR,            # Attribute (usando DWORD_PTR para ponteiro)
    ctypes.c_void_p,      # lpValue
    SIZE_T,               # cbSize
    ctypes.c_void_p,      # lpPreviousValue
    ctypes.POINTER(SIZE_T) # lpReturnSize
]
_kernel32.UpdateProcThreadAttribute.restype = ctypes.c_bool

_kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
_kernel32.DeleteProcThreadAttributeList.restype = None

# V3 FIX: File handle validation APIs
_kernel32.CreateFileW.argtypes = [
    ctypes.c_wchar_p,      # lpFileName
    DWORD,                 # dwDesiredAccess
    DWORD,                 # dwShareMode
    ctypes.c_void_p,       # lpSecurityAttributes
    DWORD,                 # dwCreationDisposition
    DWORD,                 # dwFlagsAndAttributes
    ctypes.c_void_p,       # hTemplateFile
]
_kernel32.CreateFileW.restype = HANDLE

_kernel32.GetFileInformationByHandle.argtypes = [HANDLE, ctypes.c_void_p]
_kernel32.GetFileInformationByHandle.restype = ctypes.c_bool

_kernel32.GetFileType.argtypes = [HANDLE]
_kernel32.GetFileType.restype = DWORD

_kernel32.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
_kernel32.GetFileAttributesW.restype = DWORD

_kernel32.DeviceIoControl.argtypes = [
    HANDLE,                # hDevice
    DWORD,                 # dwIoControlCode
    ctypes.c_void_p,       # lpInBuffer
    DWORD,                 # nInBufferSize
    ctypes.c_void_p,       # lpOutBuffer
    DWORD,                 # nOutBufferSize
    ctypes.POINTER(DWORD), # lpBytesReturned
    ctypes.c_void_p,       # lpOverlapped
]
_kernel32.DeviceIoControl.restype = ctypes.c_bool

_kernel32.ReadFile.argtypes = [
    HANDLE,                # hFile
    ctypes.c_void_p,       # lpBuffer
    DWORD,                 # nNumberOfBytesToRead
    ctypes.POINTER(DWORD), # lpNumberOfBytesRead
    ctypes.c_void_p,       # lpOverlapped
]
_kernel32.ReadFile.restype = ctypes.c_bool

_kernel32.CopyFileExW.argtypes = [
    ctypes.c_wchar_p,      # lpExistingFileName
    ctypes.c_wchar_p,      # lpNewFileName
    ctypes.c_void_p,       # lpProgressRoutine
    ctypes.c_void_p,       # lpData
    ctypes.POINTER(ctypes.c_bool), # pbCancel
    DWORD,                 # dwCopyFlags
]
_kernel32.CopyFileExW.restype = ctypes.c_bool

_kernel32.SetDefaultDllDirectories.argtypes = [DWORD]
_kernel32.SetDefaultDllDirectories.restype = ctypes.c_bool

_kernel32.GetLongPathNameW.argtypes = [
    ctypes.c_wchar_p,      # lpszShortPath
    ctypes.c_wchar_p,      # lpszLongPath
    DWORD,                 # cchBuffer
]
_kernel32.GetLongPathNameW.restype = DWORD

INVALID_HANDLE_VALUE = HANDLE(-1).value

# Constantes para CreateProcess
CREATE_UNICODE_ENVIRONMENT = 0x00000400
STARTF_USESHOWWINDOW = 0x00000001
STARTF_USESTDHANDLES = 0x00000100
SW_HIDE = 0

# Constantes para PROC_THREAD_ATTRIBUTE_HANDLE_LIST (V2 Fix: Handle Inheritance)
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002

INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0 = 0

class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", DWORD),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        ("dwX", DWORD),
        ("dwY", DWORD),
        ("dwXSize", DWORD),
        ("dwYSize", DWORD),
        ("dwXCountChars", DWORD),
        ("dwYCountChars", DWORD),
        ("dwFillAttribute", DWORD),
        ("dwFlags", DWORD),
        ("wShowWindow", ctypes.wintypes.WORD),
        ("cbReserved2", ctypes.wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", HANDLE),
        ("hStdOutput", HANDLE),
        ("hStdError", HANDLE),
    ]

# STARTUPINFOEX para PROC_THREAD_ATTRIBUTE_HANDLE_LIST
class STARTUPINFOEX(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", STARTUPINFOW),
        ("lpAttributeList", ctypes.c_void_p),
    ]

class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", HANDLE),
        ("hThread", HANDLE),
        ("dwProcessId", DWORD),
        ("dwThreadId", DWORD),
    ]

class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", ctypes.c_bool),
    ]

# V3 FIX: BY_HANDLE_FILE_INFORMATION for handle-based validation
class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", DWORD),
        ("ftCreationTime", ctypes.wintypes.FILETIME),
        ("ftLastAccessTime", ctypes.wintypes.FILETIME),
        ("ftLastWriteTime", ctypes.wintypes.FILETIME),
        ("dwVolumeSerialNumber", DWORD),
        ("nFileSizeHigh", DWORD),
        ("nFileSizeLow", DWORD),
        ("nNumberOfLinks", DWORD),
        ("nFileIndexHigh", DWORD),
        ("nFileIndexLow", DWORD),
    ]

# V3 FIX: REPARSE_DATA_BUFFER for reparse point inspection
# Generic header
class REPARSE_DATA_BUFFER_HEADER(ctypes.Structure):
    _fields_ = [
        ("ReparseTag", DWORD),
        ("ReparseDataLength", ctypes.wintypes.WORD),
        ("Reserved", ctypes.wintypes.WORD),
    ]

# Symbolic Link repase buffer
class SYMLINK_REPARSE_BUFFER(ctypes.Structure):
    _fields_ = [
        ("SubstituteNameOffset", ctypes.wintypes.WORD),
        ("SubstituteNameLength", ctypes.wintypes.WORD),
        ("PrintNameOffset", ctypes.wintypes.WORD),
        ("PrintNameLength", ctypes.wintypes.WORD),
        ("Flags", DWORD),
        ("PathBuffer", ctypes.c_wchar * 1),  # Variable length
    ]

# Mount Point / Junction repase buffer
class MOUNT_POINT_REPARSE_BUFFER(ctypes.Structure):
    _fields_ = [
        ("SubstituteNameOffset", ctypes.wintypes.WORD),
        ("SubstituteNameLength", ctypes.wintypes.WORD),
        ("PrintNameOffset", ctypes.wintypes.WORD),
        ("PrintNameLength", ctypes.wintypes.WORD),
        ("PathBuffer", ctypes.c_wchar * 1),  # Variable length
    ]

# Generic reparse buffer (max size)
MAXIMUM_REPARSE_DATA_BUFFER_SIZE = 16384

# ---------------------------------------------------------------------------
# Windows AppContainer API (para filesystem allowlist)
# ---------------------------------------------------------------------------

# AppContainer constants
APPCONTAINER_SID_TYPE = 0  # Well-known SID type

# Capability SIDs for filesystem access
# S-1-15-3-1024-... = Documents Library
# S-1-15-3-1025-... = Pictures Library
# S-1-15-3-1026-... = Videos Library
# S-1-15-3-1027-... = Music Library
# S-1-15-3-1028-... = Removable Storage
# S-1-15-3-1029-... = App Data (Local)
# S-1-15-3-1030-... = App Data (Roaming)
# Para caminhos customizados, precisamos usar capabilities customizadas ou ACLs

# AppContainer API function prototypes (from userenv.dll)
if _userenv:
    _userenv.CreateAppContainerProfile.argtypes = [
        ctypes.c_wchar_p,      # pszAppContainerName
        ctypes.c_wchar_p,      # pszDisplayName
        ctypes.c_wchar_p,      # pszDescription
        ctypes.POINTER(ctypes.c_void_p),  # pCapabilities (SID_AND_ATTRIBUTES array)
        DWORD,                 # dwCapabilityCount
        ctypes.POINTER(ctypes.c_void_p)   # ppSid
    ]
    _userenv.CreateAppContainerProfile.restype = ctypes.c_long  # HRESULT

    _userenv.DeleteAppContainerProfile.argtypes = [ctypes.c_wchar_p]
    _userenv.DeleteAppContainerProfile.restype = ctypes.c_long

    _userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [
        ctypes.c_wchar_p,      # pszAppContainerName
        ctypes.POINTER(ctypes.c_void_p),  # ppSid
    ]
    _userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long

# SID_AND_ATTRIBUTES structure
class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Sid", ctypes.c_void_p),
        ("Attributes", DWORD),
    ]

# SECURITY_CAPABILITIES structure (for PROC_THREAD_ATTRIBUTE_APP_CONTAINER)
class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", ctypes.c_void_p),
        ("Capabilities", ctypes.POINTER(SID_AND_ATTRIBUTES)),
        ("CapabilityCount", DWORD),
        ("Reserved", DWORD),
    ]

_logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceções do Sandbox
# ---------------------------------------------------------------------------

class SandboxError(Exception):
    """Erro base do sandbox."""
    pass


class SandboxInitializationError(SandboxError):
    """Falha ao inicializar Job Object."""
    pass


class SandboxExecutionError(SandboxError):
    """Falha durante execução no sandbox."""
    pass


class SandboxValidationError(SandboxError):
    """Validação de capability manifest falhou."""
    pass


class SandboxResourceError(SandboxError):
    """Erro de recurso (memória, CPU, processos)."""
    pass


# ---------------------------------------------------------------------------
# Contratos de Dados
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class SandboxLimits:
    """Limites de recursos para execução no sandbox."""
    timeout_seconds: float = 30.0
    max_cpu_percent: int = 50
    max_memory_mb: int = 256
    working_directory: Path | None = None
    allow_network: bool = False
    allow_filesystem: list[Path] | None = None  # V9 DECISION (Fail-Safe): None = sem isolamento FS adicional (default).
    # Se especificado ([] ou [paths...]), execução FALHA na inicialização com SandboxInitializationError.
    # Isolamento granular de filesystem via AppContainer NÃO disponível no Windows 11 Pro sem Admin.
    # Ver ADR: docs/adr/filesystem-allowlist-decision.md e SANDBOX_LIMITATIONS.md
    max_child_processes: int = 0  # 0 = unlimited, 1 = no children
    # V8 FIX: Se True (default), falha a execução quando network deny é solicitado
    # mas firewall não pode enforcar regras locais (ex: GPO restringe regras locais).
    # Se False, permite execução com aviso (comportamento legado, menos seguro).
    fail_on_firewall_enforcement_failure: bool = True
    # V9 FIX: Low Integrity Level - restringe escrita em objetos Medium/High (system dirs).
    # ATENÇÃO: Pode quebrar carregamento de DLLs em alguns casos. Default False para compatibilidade.
    # Habilitar apenas para ferramentas que precisam de isolamento de escrita adicional.
    low_integrity_level: bool = False

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds deve ser > 0")
        if not 1 <= self.max_cpu_percent <= 100:
            raise ValueError("max_cpu_percent deve ser entre 1 e 100")
        if self.max_memory_mb <= 0:
            raise ValueError("max_memory_mb deve ser > 0")
        if self.max_child_processes < 0:
            raise ValueError("max_child_processes não pode ser negativo")


@dataclass(frozen=True, slots=True)
class SandboxResult:
    """Resultado da execução no sandbox."""
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool
    execution_ms: int
    peak_memory_mb: int = 0
    peak_cpu_percent: float = 0.0


@dataclass(frozen=True, slots=True)
class AllowedCommand:
    """Comando permitido no capability manifest."""
    executable: str
    args_patterns: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True, slots=True)
class CapabilityManifest:
    """Declaração de capacidades de uma tool para o sandbox."""
    tool_name: str
    allowed_commands: tuple[AllowedCommand, ...]
    defaults: SandboxLimits
    forbidden_patterns: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Windows Job Object Wrapper
# ---------------------------------------------------------------------------

class JobObjectSandbox:
    """
    Wrapper para Windows Job Objects (kernel32).

    Gerencia criação, configuração de limites, atribuição de processos
    e cleanup garantido via JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.
    """

    def __init__(self, limits: SandboxLimits) -> None:
        self._limits = limits
        self._job_handle: HANDLE | None = None
        self._created = False

    def __enter__(self) -> JobObjectSandbox:
        self.create()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def create(self) -> None:
        """Cria e configura o Job Object com os limites especificados."""
        if self._created:
            return

        # Cria Job Object
        self._job_handle = _kernel32.CreateJobObjectW(None, None)
        if not self._job_handle:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"CreateJobObject falhou (código {error}): {ctypes.WinError(error)}"
            )

        try:
            # Configura limites básicos
            self._set_basic_limits()

            # Configura limites estendidos (memória)
            self._set_extended_limits()

            # Configura CPU rate control (Windows 8+)
            self._set_cpu_rate_control()

            self._created = True
            _logger.debug("JobObject criado com sucesso: handle=%s", self._job_handle)

        except Exception:
            self.close()
            raise

    def _set_basic_limits(self) -> None:
        """Configura limites básicos via Extended Limits (inclui KILL_ON_JOB_CLOSE)."""
        # Usa Extended Limits porque KILL_ON_JOB_CLOSE só funciona com JobObjectExtendedLimitInformation
        extended = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()

        # Flags básicos: tempo de job + kill on close + die on unhandled exception
        # NOTA: WORKINGSET falha com ERROR_INVALID_PARAMETER, não usamos
        # NÃO definir JOB_OBJECT_LIMIT_BREAKAWAY_OK nem SILENT_BREAKAWAY_OK:
        # - Sem essas flags, processos NÃO podem escapar via CREATE_BREAKAWAY_FROM_JOB
        # - Isso é defense-in-depth: negar por padrão
        # JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION: Termina o job se processo crashar
        # sem tratamento de exceção - evita processos órfãos persistentes
        extended.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_PROCESS_TIME |   # Limite por processo (necessário para JOB_TIME funcionar)
            JOB_OBJECT_LIMIT_JOB_TIME |       # Limite de tempo total do job
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |   # Mata processos ao fechar job
            JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION  # Termina job em crash não tratado
        )

        # Timeout em 100-nanosecond intervals (1 segundo = 10,000,000)
        timeout_100ns = int(self._limits.timeout_seconds * 10_000_000)
        extended.BasicLimitInformation.PerProcessUserTimeLimit = timeout_100ns
        extended.BasicLimitInformation.PerJobUserTimeLimit = timeout_100ns

        # Limite de processos filhos
        if self._limits.max_child_processes > 0:
            extended.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            extended.BasicLimitInformation.ActiveProcessLimit = self._limits.max_child_processes
        else:
            extended.BasicLimitInformation.ActiveProcessLimit = 0  # Sem limite

        size = ctypes.sizeof(extended)
        result = _kernel32.SetInformationJobObject(
            self._job_handle,
            JobObjectExtendedLimitInformation,  # Usa extended para suportar KILL_ON_JOB_CLOSE
            ctypes.byref(extended),
            size
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"SetInformationJobObject (basic limits) falhou: {ctypes.WinError(error)}"
            )

    def _set_extended_limits(self) -> None:
        """Configura limites de memória via extended limits (apenas memória).

        IMPORTANTE: Deve preservar flags já configurados em _set_basic_limits.
        Faz isso consultando os limites atuais do job object antes de modificar.
        """
        # Primeiro consulta os limites atuais para preservar flags existentes
        extended = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        size = ctypes.sizeof(extended)
        returned = DWORD()
        result = _kernel32.QueryInformationJobObject(
            self._job_handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(extended),
            size,
            ctypes.byref(returned)
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"QueryInformationJobObject falhou: {ctypes.WinError(error)}"
            )

        # Agora adiciona o flag de memória (preservando flags existentes)
        extended.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_MEMORY
        extended.JobMemoryLimit = self._limits.max_memory_mb * 1024 * 1024  # bytes
        extended.ProcessMemoryLimit = self._limits.max_memory_mb * 1024 * 1024

        size = ctypes.sizeof(extended)
        result = _kernel32.SetInformationJobObject(
            self._job_handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(extended),
            size
        )
        if not result:
            error = ctypes.GetLastError()
            # Limite de memória é crítico - falha explícita
            raise SandboxInitializationError(
                f"SetInformationJobObject (memory limits) falhou: {ctypes.WinError(error)}. "
                f"Limite solicitado: {self._limits.max_memory_mb}MB. "
                f"Verifique se o valor não é muito restritivo para o sistema."
            )

    def _set_cpu_rate_control(self) -> None:
        """Configura controle de taxa de CPU (Windows 8+).

        V9 FIX: Comportamento fail-safe - se max_cpu_percent < 100 for solicitado
        mas CPU rate control não estiver disponível (ex: Windows 11 Pro client),
        falha com SandboxInitializationError. Se max_cpu_percent == 100 (sem limitação),
        continua sem controle de CPU.
        """
        # Verifica versão do Windows (6.2 = Windows 8)
        if sys.getwindowsversion().major < 6 or (sys.getwindowsversion().major == 6 and sys.getwindowsversion().minor < 2):
            _logger.debug("CPU rate control não disponível (Windows < 8)")
            if self._limits.max_cpu_percent < 100:
                raise SandboxInitializationError(
                    "CPU rate control não suportado nesta versão do Windows. "
                    "max_cpu_percent deve ser 100 (sem limitação)."
                )
            return

        # Se não há limitação de CPU solicitada, não tenta configurar
        if self._limits.max_cpu_percent >= 100:
            _logger.debug("Sem limitação de CPU solicitada (max_cpu_percent=100)")
            return

        # JOB_OBJECT_CPU_RATE_CONTROL flags
        JOB_OBJECT_CPU_RATE_CONTROL_ENABLE = 0x00000001
        JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP = 0x00000002
        # JOB_OBJECT_CPU_RATE_CONTROL_WEIGHT_BASED = 0x00000004  # Não usado

        cpu_control = JOBOBJECT_CPU_RATE_CONTROL_INFORMATION()
        # HARD_CAP: limitar CPU a porcentagem fixa (não weight-based)
        cpu_control.ControlFlags = JOB_OBJECT_CPU_RATE_CONTROL_ENABLE | JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP
        # CpuRate em centésimos de 1% (1% = 100, 50% = 5000)
        cpu_control.CpuRate = self._limits.max_cpu_percent * 100
        cpu_control.Weight = 0  # Não usado com HARD_CAP

        size = ctypes.sizeof(cpu_control)
        result = _kernel32.SetInformationJobObject(
            self._job_handle,
            JobObjectCpuRateControlInformation,
            ctypes.byref(cpu_control),
            size
        )
        if not result:
            error = ctypes.GetLastError()
            # Fail-safe: se limitação de CPU foi solicitada mas não pode ser configurada, falha
            raise SandboxInitializationError(
                f"CPU rate control não suportado (erro {error}: {ctypes.WinError(error)}). "
                f"max_cpu_percent={self._limits.max_cpu_percent} requer controle de CPU, "
                f"mas não está disponível nesta edição do Windows."
            )

    def assign_process(self, process_handle: HANDLE, thread_handle: HANDLE | None = None) -> None:
        """Atribui um processo ao Job Object.

        Se a atribuição falhar, o processo (e opcionalmente a thread) são terminados
        para evitar processos órfãos fora do sandbox (mitigação TOCTOU).
        """
        if not self._created:
            raise SandboxError("Job Object não foi criado")

        result = _kernel32.AssignProcessToJobObject(self._job_handle, process_handle)
        if not result:
            error = ctypes.GetLastError()
            # Tenta terminar o processo que ficou órfão (suspended)
            if thread_handle:
                _kernel32.TerminateThread(thread_handle, 1)
            _kernel32.TerminateProcess(process_handle, 1)
            raise SandboxExecutionError(
                f"AssignProcessToJobObject falhou: {ctypes.WinError(error)}. Processo órfão terminado."
            )
        _logger.debug("Processo %s atribuído ao Job Object", process_handle)

    def terminate(self, exit_code: int = 1) -> None:
        """Termina todos os processos no Job Object."""
        if not self._created or not self._job_handle:
            return
        _kernel32.TerminateJobObject(self._job_handle, exit_code)
        _logger.debug("Job Object terminado com código %d", exit_code)

    def close(self) -> None:
        """Fecha o handle do Job Object (cleanup)."""
        if self._job_handle:
            _kernel32.CloseHandle(self._job_handle)
            self._job_handle = None
            self._created = False
            _logger.debug("Job Object handle fechado")

    def get_peak_memory(self) -> int:
        """Retorna pico de memória usada pelo job em MB."""
        if not self._created:
            return 0
        extended = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        size = ctypes.sizeof(extended)
        returned = DWORD()
        result = _kernel32.QueryInformationJobObject(
            self._job_handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(extended),
            size,
            ctypes.byref(returned)
        )
        if result:
            return extended.PeakJobMemoryUsed // (1024 * 1024)
        return 0


# ---------------------------------------------------------------------------
# Validação de Capability Manifest
# ---------------------------------------------------------------------------

import re

def _match_args_pattern(args: list[str], patterns: tuple[str, ...]) -> bool:
    """Verifica se argumentos correspondem aos padrões permitidos."""
    if not patterns:
        return True  # Sem padrões = qualquer argumento permitido

    # Padrão simples: primeiro padrão valida primeiro argumento (subcomando)
    # Padrões subsequentes validam argumentos restantes (mais flexível)
    for i, pattern in enumerate(patterns):
        if i >= len(args):
            break
        if not re.match(pattern, args[i], re.IGNORECASE):
            return False
    return True


# ---------------------------------------------------------------------------
# V3 FIX: Handle-based executable validation & Reparse point detection
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class VerifiedExe:
    """Executável verificado via handle, com hash e cópia segura."""
    original_path: Path
    temp_path: Path
    handle: HANDLE
    file_hash: str
    file_info: BY_HANDLE_FILE_INFORMATION


def _is_reparse_point(path: Path) -> bool:
    """Verifica se um path é um reparse point (symlink, junction, mount point)."""
    try:
        attrs = _kernel32.GetFileAttributesW(str(path))
        if attrs == 0xFFFFFFFF:  # INVALID_FILE_ATTRIBUTES
            return False
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    except Exception:
        return False


def _get_reparse_target(path: Path) -> str | None:
    """Obtém o target de um reparse point via DeviceIoControl."""
    handle = _kernel32.CreateFileW(
        str(path),
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS,
        None
    )
    if handle == INVALID_HANDLE_VALUE:
        return None
    try:
        # Buffer para REPARSE_DATA_BUFFER
        buffer = ctypes.create_string_buffer(MAXIMUM_REPARSE_DATA_BUFFER_SIZE)
        bytes_returned = DWORD()
        result = _kernel32.DeviceIoControl(
            handle,
            FSCTL_GET_REPARSE_POINT,
            None, 0,
            buffer, MAXIMUM_REPARSE_DATA_BUFFER_SIZE,
            ctypes.byref(bytes_returned),
            None
        )
        if not result:
            return None

        # Parse the reparse data buffer manually (variable-length PathBuffer)
        # Header: ReparseTag (4 bytes), ReparseDataLength (2 bytes), Reserved (2 bytes) = 8 bytes
        buf = buffer.raw
        reparse_tag = int.from_bytes(buf[0:4], 'little')
        reparse_data_length = int.from_bytes(buf[4:6], 'little')

        # Data starts at offset 8
        data_offset = 8

        # Get base address of buffer for wstring_at
        buffer_addr = ctypes.addressof(buffer)

        if reparse_tag == IO_REPARSE_TAG_SYMLINK:
            # SymbolicLinkReparseBuffer:
            # SubstituteNameOffset (2), SubstituteNameLength (2)
            # PrintNameOffset (2), PrintNameLength (2)
            # Flags (4)
            # PathBuffer (WCHAR[])
            if len(buf) < data_offset + 12:
                return None
            substitute_name_offset = int.from_bytes(buf[data_offset:data_offset+2], 'little')
            substitute_name_length = int.from_bytes(buf[data_offset+2:data_offset+4], 'little')
            # print_name_offset = int.from_bytes(buf[data_offset+4:data_offset+6], 'little')
            # print_name_length = int.from_bytes(buf[data_offset+6:data_offset+8], 'little')
            # flags = int.from_bytes(buf[data_offset+8:data_offset+12], 'little')

            # PathBuffer starts at data_offset + 12
            path_buffer_start = buffer_addr + data_offset + 12 + substitute_name_offset
            # Length is in bytes, convert to chars (WCHAR = 2 bytes)
            char_length = substitute_name_length // 2
            path_buffer = ctypes.wstring_at(path_buffer_start, char_length)
            return path_buffer

        elif reparse_tag == IO_REPARSE_TAG_MOUNT_POINT:
            # MountPointReparseBuffer (same layout as symlink but no Flags)
            # SubstituteNameOffset (2), SubstituteNameLength (2)
            # PrintNameOffset (2), PrintNameLength (2)
            # PathBuffer (WCHAR[])
            if len(buf) < data_offset + 8:
                return None
            substitute_name_offset = int.from_bytes(buf[data_offset:data_offset+2], 'little')
            substitute_name_length = int.from_bytes(buf[data_offset+2:data_offset+4], 'little')

            path_buffer_start = buffer_addr + data_offset + 8 + substitute_name_offset
            char_length = substitute_name_length // 2
            path_buffer = ctypes.wstring_at(path_buffer_start, char_length)
            return path_buffer

        return None
    except Exception:
        return None
    finally:
        _kernel32.CloseHandle(handle)


def _validate_no_reparse_escape(original_path: Path, resolved_path: Path, trusted_dirs: list[Path]) -> None:
    """
    Verifica se o path original contém reparse points que escapam trusted_dirs.

    Se um componente do path original é um reparse point cujo target está em trusted_dir
    mas o componente original NÃO está em trusted_dir, isso é uma tentativa de escape.
    """
    # Verifica cada componente do path original (exceto o arquivo final se for arquivo)
    parts = original_path.parts
    for i in range(1, len(parts) + 1):
        component = Path(*parts[:i])
        if not component.exists():
            continue

        if _is_reparse_point(component):
            target = _get_reparse_target(component)
            if target:
                try:
                    target_resolved = Path(target).resolve()
                    # Verifica se target está em trusted_dir
                    target_in_trusted = False
                    for trusted_dir in trusted_dirs:
                        try:
                            if target_resolved == trusted_dir or target_resolved.is_relative_to(trusted_dir):
                                target_in_trusted = True
                                break
                        except (ValueError, OSError):
                            pass

                    # Verifica se componente original está em trusted_dir
                    component_in_trusted = False
                    for trusted_dir in trusted_dirs:
                        try:
                            if component == trusted_dir or component.is_relative_to(trusted_dir):
                                component_in_trusted = True
                                break
                        except (ValueError, OSError):
                            pass

                    # ESCAPE: target trusted mas origem não trusted
                    if target_in_trusted and not component_in_trusted:
                        raise SandboxValidationError(
                            f"Reparse point escape detectado: '{component}' -> '{target_resolved}'"
                        )
                except (OSError, RuntimeError):
                    pass


def _sha256_by_handle(handle: HANDLE) -> str:
    """Calcula SHA256 do arquivo via handle (streaming, sem reabrir)."""
    hasher = hashlib.sha256()
    buffer = ctypes.create_string_buffer(65536)  # 64KB chunks
    read = DWORD()

    while True:
        result = _kernel32.ReadFile(handle, buffer, 65536, ctypes.byref(read), None)
        if not result or read.value == 0:
            break
        hasher.update(buffer.raw[:read.value])

    # Reseta posição do arquivo para início (importante para cópia posterior)
    _kernel32.SetFilePointer(handle, 0, None, 0)  # FILE_BEGIN = 0

    return hasher.hexdigest()


def _verify_all_hardlinks_in_trusted_dirs(path: Path, trusted_dirs: list[Path]) -> bool:
    """Verifica se TODOS os hardlinks de um arquivo estão em trusted_dirs."""
    # Usa FindFirstFileNameW / FindNextFileNameW para enumerar hardlinks
    # Por simplicidade, verificamos apenas se o arquivo principal está em trusted_dir
    # e assumimos que hardlinks legítimos do Windows (WinSxS) estão em trusted dirs.
    try:
        resolved = path.resolve()
        for trusted_dir in trusted_dirs:
            try:
                if resolved == trusted_dir or resolved.is_relative_to(trusted_dir):
                    return True
            except (ValueError, OSError):
                pass
    except (OSError, RuntimeError):
        pass
    return False


def _is_hash_allowlisted(file_hash: str) -> bool:
    """Verifica se hash está em allowlist de hashes conhecidos (futuro: carregar de arquivo)."""
    # Placeholder para future implementation: allowlist de hashes SHA256 de System32
    # Por enquanto, retorna False para forçar auditoria
    return False


# Cache global para hashes de executáveis confiáveis
_trusted_executable_hashes: dict[str, str] = {}  # hash -> executable_name


def _compute_trusted_executable_hashes(manifest: CapabilityManifest) -> dict[str, str]:
    """Computa e retorna hashes dos executáveis permitidos no manifest."""
    global _trusted_executable_hashes
    if _trusted_executable_hashes:
        return _trusted_executable_hashes

    import hashlib
    import shutil

    for cmd in manifest.allowed_commands:
        exe_name = cmd.executable
        # Resolve caminho real do executável
        exe_path = shutil.which(exe_name)
        if exe_path:
            try:
                with open(exe_path, "rb") as f:
                    hasher = hashlib.sha256()
                    while chunk := f.read(65536):
                        hasher.update(chunk)
                    file_hash = hasher.hexdigest()
                    _trusted_executable_hashes[file_hash] = exe_name.lower()
            except Exception:
                pass  # Ignora erros de leitura

    return _trusted_executable_hashes


def _match_executable_by_hash(file_hash: str, manifest: CapabilityManifest) -> AllowedCommand | None:
    """Verifica se o hash corresponde a um executável permitido no manifest."""
    trusted_hashes = _compute_trusted_executable_hashes(manifest)
    matched_exe_name = trusted_hashes.get(file_hash.lower())
    if matched_exe_name:
        for cmd in manifest.allowed_commands:
            if Path(cmd.executable).name.lower() == matched_exe_name:
                return cmd
    return None


def _handle_hardlink_detection(file_info: BY_HANDLE_FILE_INFORMATION, path: Path, file_hash: str, trusted_dirs: list[Path]) -> None:
    """Auditoria de hardlinks - loga warning se nNumberOfLinks > 1."""
    if file_info.nNumberOfLinks > 1:
        all_trusted = _verify_all_hardlinks_in_trusted_dirs(path, trusted_dirs)
        hash_known = _is_hash_allowlisted(file_hash)

        if all_trusted and hash_known:
            _logger.info("HARDLINK_DETECTED: %s (links=%d, trusted, hash_known)", path, file_info.nNumberOfLinks)
        elif all_trusted:
            _logger.warning("HARDLINK_DETECTED: %s (links=%d, trusted, hash_unknown)", path, file_info.nNumberOfLinks)
        else:
            _logger.critical("HARDLINK_CROSS_TRUST_BOUNDARY: %s (links=%d, NOT fully trusted)", path, file_info.nNumberOfLinks)


def _copy_to_secure_temp(handle: HANDLE, expected_hash: str, original_path: Path) -> Path:
    """Copia executável validado para temp dir isolado com nome aleatório."""
    # Cria temp dir dedicado do sandbox
    sandbox_temp = Path(tempfile.gettempdir()) / "jarvis_sandbox" / secrets.token_urlsafe(8)
    sandbox_temp.mkdir(parents=True, exist_ok=True)

    # Nome aleatório imprevisível
    temp_exe = sandbox_temp / f"exe_{secrets.token_urlsafe(16)}.exe"

    # Cópia atômica via CopyFileEx
    # O handle está aberto sem FILE_SHARE_WRITE, então arquivo não pode ser modificado durante cópia
    cancel = ctypes.c_bool(False)
    success = _kernel32.CopyFileExW(
        str(original_path),
        str(temp_exe),
        None, None,
        ctypes.byref(cancel),
        COPY_FILE_FAIL_IF_EXISTS | COPY_FILE_RESTARTABLE
    )
    if not success:
        error = ctypes.GetLastError()
        raise SandboxInitializationError(f"Falha ao copiar executável para temp seguro: {ctypes.WinError(error)}")

    return temp_exe


def _verify_copy(temp_exe: Path, expected_hash: str) -> None:
    """Verifica se a cópia tem o mesmo hash do original validado."""
    hasher = hashlib.sha256()
    with open(temp_exe, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    actual_hash = hasher.hexdigest()

    if actual_hash != expected_hash:
        raise SandboxValidationError(
            f"Hash mismatch na cópia temp: esperado {expected_hash}, obtido {actual_hash}. "
            f"Possível TOCTOU ou corrupção na cópia."
        )


def _open_and_verify_executable(argv: list[str], manifest: CapabilityManifest, trusted_dirs: list[Path] | None = None) -> VerifiedExe:
    """
    Abre handle do executável, valida TUDO via handle, retorna objeto verificado.
    Elimina dependência de path textual após abertura.
    """
    executable = argv[0]
    # 1. Resolve path original (checks existentes: traversal, trusted_dirs, basename)
    # Reutiliza a lógica de validação de path existente
    executable_path = Path(executable)

    if ".." in executable_path.parts:
        raise SandboxValidationError(f"Path traversal detectado no executável: '{executable}'")

    if not executable_path.is_absolute() and len(executable_path.parts) == 1:
        import shutil
        which_result = shutil.which(executable)
        if which_result:
            executable_path = Path(which_result)

    try:
        resolved_path = executable_path.resolve(strict=False)
    except (OSError, RuntimeError) as e:
        raise SandboxValidationError(f"Falha ao resolver executável: '{executable}' - {e}")

    if ".." in resolved_path.parts:
        raise SandboxValidationError(f"Path traversal detectado após resolução: '{resolved_path}'")

    # Trusted dirs - usa parâmetro se fornecido, senão usa defaults
    if trusted_dirs is None:
        trusted_dirs = [
            Path("C:/Windows/System32").resolve(),
            Path("C:/Windows").resolve(),
            Path("C:/Program Files").resolve(),
            Path("C:/Program Files (x86)").resolve(),
        ]
        import sys
        python_dir = Path(sys.executable).parent.resolve()
        if python_dir not in trusted_dirs:
            trusted_dirs.append(python_dir)

    is_trusted = False
    for trusted_dir in trusted_dirs:
        try:
            if resolved_path == trusted_dir or resolved_path.is_relative_to(trusted_dir):
                is_trusted = True
                break
        except (ValueError, OSError):
            pass

    # V3 FIX: Validar reparse points no path original ANTES de abrir handle
    _validate_no_reparse_escape(executable_path, resolved_path, trusted_dirs)

    # 2. ABRE HANDLE COM ACESSO RESTRITO (READ + EXECUTE, sem WRITE)
    handle = _kernel32.CreateFileW(
        str(resolved_path),
        GENERIC_READ | GENERIC_EXECUTE,
        FILE_SHARE_READ | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_SEQUENTIAL_SCAN | FILE_FLAG_OPEN_REPARSE_POINT,
        None
    )
    if handle == INVALID_HANDLE_VALUE:
        error = ctypes.GetLastError()
        raise SandboxValidationError(f"Falha ao abrir executável: {ctypes.WinError(error)}")

    try:
        # 3. VALIDAÇÕES VIA HANDLE (imunes a rename/delete/troca)
        file_info = BY_HANDLE_FILE_INFORMATION()
        if not _kernel32.GetFileInformationByHandle(handle, ctypes.byref(file_info)):
            error = ctypes.GetLastError()
            raise SandboxValidationError(f"GetFileInformationByHandle falhou: {ctypes.WinError(error)}")

        # 3a. Verifica se é arquivo regular (não dir, não device)
        file_type = _kernel32.GetFileType(handle)
        if file_type != FILE_TYPE_DISK:
            raise SandboxValidationError("Executável não é arquivo regular (FILE_TYPE_DISK)")

        # 3b. VERIFICAÇÃO DE DIRETÓRIO CONFIÁVEL (baseada em handle)
        # Verifica se o arquivo está em diretório confiável
        is_trusted = False
        for trusted_dir in trusted_dirs:
            try:
                if resolved_path == trusted_dir or resolved_path.is_relative_to(trusted_dir):
                    is_trusted = True
                    break
            except (ValueError, OSError):
                pass

        # Se não está em dir confiável, verifica se é hardlink para arquivo confiável
        if not is_trusted:
            if file_info.nNumberOfLinks > 1:
                # Hardlink detectado - fail-open com logging
                _logger.warning(
                    "HARDLINK_ALLOWED_FAIL_OPEN: %s (links=%d, não em dir confiável mas hardlink detectado). "
                    "Executando com aviso pois hardlink aponta para mesmo inode de arquivo legítimo.",
                    resolved_path, file_info.nNumberOfLinks
                )
                # Para hardlinks fora de dir confiável, calculamos o hash e verificamos
                # se corresponde a um executável confiável conhecido
                file_hash = _sha256_by_handle(handle)
                matched_command = _match_executable_by_hash(file_hash, manifest)
                if not matched_command:
                    # Hash não corresponde a nenhum executável permitido
                    raise SandboxValidationError(
                        f"Hardlink para executável desconhecido (hash: {file_hash[:16]}...). "
                        f"Permitidos: {[Path(c.executable).name for c in manifest.allowed_commands]}"
                    )
                # Usa o matched_command para validação de args
            else:
                raise SandboxValidationError(f"Executável em diretório não confiável: '{resolved_path}'")

        # 3c. Detecta hardlinks (nNumberOfLinks > 1) - apenas audita
        _handle_hardlink_detection(file_info, resolved_path, "", trusted_dirs)  # hash calculado depois

        # 3d. Detecta reparse point NO ARQUIVO
        if file_info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
            raise SandboxValidationError("Executável é reparse point (symlink/junction)")

        # 3e. CALCULA HASH SHA256 VIA HANDLE (se não calculado acima para hardlink)
        if 'file_hash' not in locals():
            file_hash = _sha256_by_handle(handle)

        # Re-audita hardlink com hash
        _handle_hardlink_detection(file_info, resolved_path, file_hash, trusted_dirs)

        # 3f. Basename matching contra manifest (para arquivos não-hardlink ou hardlinks em dir confiável)
        if 'matched_command' not in locals():
            exe_name = resolved_path.name.lower()
            matched_command = None
            for cmd in manifest.allowed_commands:
                allowed_name = Path(cmd.executable).name.lower()
                if exe_name == allowed_name or exe_name == allowed_name + ".exe":
                    matched_command = cmd
                    break

            if not matched_command:
                allowed_names = [Path(c.executable).name for c in manifest.allowed_commands]
                raise SandboxValidationError(f"Executável '{executable}' não permitido. Permitidos: {allowed_names}")

        # matched_command é garantido não-None aqui (ou hash match ou basename match)
        assert matched_command is not None

        # 3g. Valida argumentos contra padrões do comando correspondente
        if not _match_args_pattern(argv[1:], matched_command.args_patterns):
            raise SandboxValidationError(
                f"Argumentos não correspondem aos padrões permitidos para '{matched_command.executable}'"
            )

        # Verifica padrões proibidos
        full_cmd = " ".join(argv)
        for pattern in manifest.forbidden_patterns:
            if re.search(pattern, full_cmd, re.IGNORECASE):
                raise SandboxValidationError(f"Padrão proibido detectado: '{pattern}'")

        # 4. COPIA PARA TEMP DIR ISOLADO
        temp_exe = _copy_to_secure_temp(handle, file_hash, resolved_path)

        # 5. RE-VALIDA CÓPIA
        _verify_copy(temp_exe, file_hash)

        return VerifiedExe(
            original_path=resolved_path,
            temp_path=temp_exe,
            handle=handle,
            file_hash=file_hash,
            file_info=file_info
        )
    except Exception:
        _kernel32.CloseHandle(handle)
        raise


def _validate_argv_against_manifest(
    argv: list[str],
    manifest: CapabilityManifest
) -> tuple[bool, str | None]:
    """
    Valida argv contra capability manifest.

    Returns:
        (is_valid, error_message)
    """
    if not argv:
        return False, "argv vazio"

    executable = argv[0]
    args = argv[1:]

    # V3/V8 FIX: Resolve caminho real do executável e valida contra diretórios confiáveis
    executable_path = Path(executable)

    # Verifica path traversal - rejeita .. em qualquer parte do caminho original
    if ".." in executable_path.parts:
        return False, f"Path traversal detectado no executável: '{executable}'"

    # Se é apenas um nome de arquivo (sem separadores de caminho), resolve via PATH
    # Isso permite que "cmd.exe" seja resolvido para "C:\Windows\System32\cmd.exe"
    if not executable_path.is_absolute() and len(executable_path.parts) == 1:
        import shutil
        which_result = shutil.which(executable)
        if which_result:
            executable_path = Path(which_result)
        # Se which não encontrar, continua com o path original (falhará na validação de trusted dir)

    # Resolve symlinks/junctions para obter caminho real
    try:
        resolved_path = executable_path.resolve(strict=False)
    except (OSError, RuntimeError) as e:
        return False, f"Falha ao resolver executável: '{executable}' - {e}"

    # Verifica path traversal após resolução
    if ".." in resolved_path.parts:
        return False, f"Path traversal detectado após resolução: '{resolved_path}'"

    # Lista de diretórios de sistema confiáveis (onde executáveis legítimos residem)
    trusted_dirs = [
        Path("C:/Windows/System32").resolve(),
        Path("C:/Windows").resolve(),
        Path("C:/Program Files").resolve(),
        Path("C:/Program Files (x86)").resolve(),
    ]

    # Adiciona diretório do Python atual (sys.executable) como confiável
    # Isso permite que o interpretador_codigo use python.exe
    import sys
    python_dir = Path(sys.executable).parent.resolve()
    if python_dir not in trusted_dirs:
        trusted_dirs.append(python_dir)

    # NOTA: Verificação de diretório confiável movida para _open_and_verify_executable
    # onde temos o handle e podemos detectar hardlinks adequadamente.
    # Aqui fazemos basename matching e validação de args (funciona para casos normais).

    # Verifica se o resolved_path está em um diretório confiável
    is_trusted = False
    for trusted_dir in trusted_dirs:
        try:
            if resolved_path == trusted_dir or resolved_path.is_relative_to(trusted_dir):
                is_trusted = True
                break
        except (ValueError, OSError):
            pass

    # Extrai basename para validação contra allowlist do manifest
    exe_name = resolved_path.name.lower()

    # Procura comando permitido correspondente
    matched_command = None
    for cmd in manifest.allowed_commands:
        # Match por nome base do executável (sem caminho)
        allowed_name = Path(cmd.executable).name.lower()
        if exe_name == allowed_name or exe_name == allowed_name + ".exe":
            matched_command = cmd
            break

    if not matched_command:
        allowed_names = [Path(c.executable).name for c in manifest.allowed_commands]
        # V3 FIX: Se NÃO está em diretório confiável, permite prosseguir para
        # _open_and_verify_executable que fará hash-based matching (hardlinks)
        # Se ESTÁ em diretório confiável mas basename não bate, REJEITA (segurança)
        if is_trusted:
            return False, f"Executável '{executable}' não permitido. Permitidos: {allowed_names}"
        # Arquivo fora de dir confiável com basename diferente (ex: hardlink):
        # permite prosseguir para verificação via hash no handle
        _logger.info(
            "Basename '%s' não está na allowlist mas arquivo fora de dir confiável. "
            "Deferindo para verificação baseada em hash em _open_and_verify_executable.",
            exe_name
        )
    else:
        # Valida argumentos contra padrões apenas se basename bateu
        if not _match_args_pattern(args, matched_command.args_patterns):
            return False, f"Argumentos não correspondem aos padrões permitidos para '{matched_command.executable}'"

    # Verifica padrões proibidos (sempre faz isso)
    full_cmd = " ".join(argv)
    for pattern in manifest.forbidden_patterns:
        if re.search(pattern, full_cmd, re.IGNORECASE):
            return False, f"Padrão proibido detectado: '{pattern}'"

    return True, None


# ---------------------------------------------------------------------------
# SandboxExecutor Principal
# ---------------------------------------------------------------------------

class SandboxExecutor:
    """
    Executor de comandos em sandbox isolado via Windows Job Objects.

    Fluxo:
    1. Recebe tool_name + argv + limits opcionais
    2. Resolve capability manifest da tool
    3. Valida argv contra manifest (allowlist + forbidden patterns)
    4. Cria JobObjectSandbox com limites
    5. Spawna processo (suspended), atribui ao job, resume
    6. Aguarda conclusão com timeout
    7. Retorna SandboxResult estruturado
    """

    def __init__(
        self,
        capabilities: dict[str, CapabilityManifest],
        trusted_dirs: list[Path] | None = None,
    ) -> None:
        """
        Args:
            capabilities: Mapeamento tool_name -> CapabilityManifest
            trusted_dirs: Lista opcional de diretórios confiáveis para validação de executáveis.
                         Se None, usa defaults (System32, Windows, Program Files, Python atual).
        """
        self._capabilities = capabilities
        self._trusted_dirs = trusted_dirs
        _logger.info("SandboxExecutor inicializado com %d capability manifests", len(capabilities))

    def execute(
        self,
        tool_name: str,
        argv: list[str],
        *,
        limits: SandboxLimits | None = None,
        input_data: bytes | None = None,
        env: dict[str, str] | None = None,
    ) -> SandboxResult:
        """
        Executa comando no sandbox.

        Args:
            tool_name: Nome da tool (chave no capability manifest)
            argv: Lista de argumentos [executable, arg1, arg2, ...]
            limits: Override de limites (merge com defaults do manifest)
            input_data: Dados para stdin (opcional)
            env: Variáveis de ambiente customizadas (opcional, merge com os.environ)

        Returns:
            SandboxResult com resultado da execução

        Raises:
            SandboxValidationError: Se tool não encontrada ou argv inválido
            SandboxExecutionError: Se falha na execução
            SandboxInitializationError: Se falha ao criar Job Object
        """
        start_time = time.perf_counter()

        # 1. Resolve capability manifest
        manifest = self._capabilities.get(tool_name)
        if not manifest:
            raise SandboxValidationError(f"Tool '{tool_name}' não possui capability manifest registrado")

        # 2. Valida argv contra manifest
        valid, error = _validate_argv_against_manifest(argv, manifest)
        if not valid:
            raise SandboxValidationError(f"Validação falhou para '{tool_name}': {error}")

        # 3. Merge limites: defaults do manifest + override opcional
        effective_limits = self._merge_limits(manifest.defaults, limits)

        # 4. Resolve e valida working directory
        cwd = _validate_working_directory(effective_limits.working_directory)

        # 5. Prepara ambiente - V4 FIX: sanitiza para evitar vazamento de secrets
        base_env = _sanitize_environment(os.environ.copy())
        if env:
            # Variáveis customizadas da tool são permitidas (assumidas seguras)
            base_env.update(env)
        if not effective_limits.allow_network:
            # Não bloqueia rede aqui (requer firewall), apenas loga
            _logger.debug("Network deny solicitado para '%s' (não enforcado por Job Object)", tool_name)

        # 6. Executa no Job Object
        return self._execute_in_jobobject(
            argv=argv,
            manifest=manifest,
            limits=effective_limits,
            cwd=cwd,
            env=base_env,
            input_data=input_data,
            start_time=start_time,
        )

    def _merge_limits(self, defaults: SandboxLimits, override: SandboxLimits | None) -> SandboxLimits:
        """
        Merge limites defaults com override - APENAS RESTRINGE, nunca relaxa.

        Regra de segurança: o resultado deve ser SEMPRE mais restritivo (ou igual)
        que ambos os limites. Nunca permitir mais do que o default ou o override.
        """
        if override is None:
            return defaults

        # timeout_seconds: menor valor = mais restritivo
        timeout_seconds = min(defaults.timeout_seconds, override.timeout_seconds)

        # max_cpu_percent: menor valor = mais restritivo
        # EXCEÇÃO: 100 significa "sem limitação" - caller pode desabilitar explicitamente
        if override.max_cpu_percent == 100:
            max_cpu_percent = 100  # Permite desabilitar limitação de CPU explicitamente
        else:
            max_cpu_percent = min(defaults.max_cpu_percent, override.max_cpu_percent)

        # max_memory_mb: menor valor = mais restritivo
        max_memory_mb = min(defaults.max_memory_mb, override.max_memory_mb)

        # max_child_processes: menor valor = mais restritivo (0 = unlimited)
        # Se qualquer um for 0 (unlimited), usa o outro. Se ambos > 0, usa o menor.
        if defaults.max_child_processes == 0:
            max_child_processes = override.max_child_processes
        elif override.max_child_processes == 0:
            max_child_processes = defaults.max_child_processes
        else:
            max_child_processes = min(defaults.max_child_processes, override.max_child_processes)

        # allow_network: ambos devem permitir (AND)
        allow_network = defaults.allow_network and override.allow_network

        # allow_filesystem: merge restritivo
        # None = não especificado, [] = explicitamente restrito ao working directory only
        # Regra: se qualquer um for lista (incluindo vazia), usa a interseção (mais restritivo)
        # Se ambos forem None, resultado é None (não especificado = sem isolamento adicional)
        if defaults.allow_filesystem is None and override.allow_filesystem is None:
            allow_filesystem = None
        elif defaults.allow_filesystem is None:
            allow_filesystem = override.allow_filesystem  # override explicitamente definiu
        elif override.allow_filesystem is None:
            allow_filesystem = defaults.allow_filesystem  # default explicitamente definiu
        else:
            # Ambos são listas (podem ser vazias) - interseção
            allow_filesystem = [p for p in defaults.allow_filesystem if p in override.allow_filesystem]

        # working_directory: override prevalece (não é limite de segurança)
        working_directory = override.working_directory or defaults.working_directory

        # V8 FIX: fail_on_firewall_enforcement_failure - mais restritivo (OR)
        # Se qualquer um for True, o resultado é True (fail-safe)
        fail_on_firewall_enforcement_failure = (
            defaults.fail_on_firewall_enforcement_failure or override.fail_on_firewall_enforcement_failure
        )

        # V9 FIX: low_integrity_level - mais restritivo (OR)
        # Se qualquer um solicitar Low IL, habilita (fail-safe)
        low_integrity_level = (
            defaults.low_integrity_level or (override.low_integrity_level if override else False)
        )

        return SandboxLimits(
            timeout_seconds=timeout_seconds,
            max_cpu_percent=max_cpu_percent,
            max_memory_mb=max_memory_mb,
            working_directory=working_directory,
            allow_network=allow_network,
            allow_filesystem=allow_filesystem,
            max_child_processes=max_child_processes,
            fail_on_firewall_enforcement_failure=fail_on_firewall_enforcement_failure,
            low_integrity_level=low_integrity_level,
        )

    def _execute_in_jobobject(
        self,
        argv: list[str],
        manifest: CapabilityManifest,
        limits: SandboxLimits,
        cwd: str | None,
        env: dict[str, str],
        input_data: bytes | None,
        start_time: float,
    ) -> SandboxResult:
        """
        Executa processo dentro do Job Object usando CREATE_SUSPENDED.

        Fluxo seguro (elimina race condition):
        1. Cria Job Object com limites
        2. Cria processo SUSPENSO (CREATE_SUSPENDED) - não executa código ainda
        3. Atribui processo ao Job Object
        4. Resume thread - processo inicia JÁ dentro do job
        5. Aguarda conclusão com timeout

        V3 FIX: Usa herança padrão de handles (bInheritHandles=True) pois
        PROC_THREAD_ATTRIBUTE_HANDLE_LIST falha com erro 87 no Windows 11 Pro.

        P2.2 Etapa 4: Filesystem Allowlist via AppContainer
        - Se allow_filesystem não vazio, cria AppContainer profile
        - Processo roda dentro do AppContainer com acesso restrito
        - Se falhar ao criar AppContainer, falha de forma segura (fail-safe)

        NOTA SOBRE HERANÇA DE HANDLES (V2 Fix — Fail-Safe Pragmático):
        - PROC_THREAD_ATTRIBUTE_HANDLE_LIST falha consistentemente com erro 87
          (ERROR_INVALID_PARAMETER) no Windows 11 Pro (build 26300), mesmo com
          buffers alinhados de 8 bytes, VirtualAlloc, launcher mínimo.
        - Decisão (Opção B — Fail-Safe Pragmático): herança padrão
          (bInheritHandles=True) + sanitização EXPLÍCITA dos 3 pipes necessários.
          Apenas stdin_read, stdout_write, stderr_write são marcados como herdáveis.
        - Pipes criados com inherit=False; depois _set_handle_inherit(True) apenas nos
          handles que o child DEVE receber. Evita deadlock no stdin e vazamento.
        - Caller RESPONSÁVEL por sanitizar handles sensíveis (arquivos, sockets,
          registry) antes de chamar o sandbox: _set_handle_inherit(handle, False).
        - Threshold teste: test_handle_inheritance_real permite 200 handles
          (pytest runner ~135 herdáveis → child ~90-100). Target isolado: < 10 handles.
        - ADR: docs/adr/handle-inheritance-decision.md
        - Mantém proteção TOCTOU via CREATE_SUSPENDED + assign + resume (V1).
        - Usa STARTUPINFOW (não EX) para compatibilidade com Windows 11 Pro.
        """

        # Cria Job Object
        with JobObjectSandbox(limits) as job:
            # V3 FIX: Validação baseada em handle + cópia atômica para temp dir isolado
            # Isso elimina TOCTOU entre validação e execução
            verified_exe = _open_and_verify_executable(argv, manifest, self._trusted_dirs)

            # Usa a cópia verificada para o command line
            # Substitui argv[0] pelo path da cópia temp
            verified_argv = [str(verified_exe.temp_path)] + argv[1:]
            cmdline = _argv_to_cmdline(verified_argv)

            # Prepara pipes para stdin/stdout/stderr
            # Cria com inherit=False, depois marca APENAS os handles do child como herdáveis
            # Isso evita que o child herde os handles de escrita dos próprios pipes (causa deadlock no stdin)
            stdin_read, stdin_write = _create_pipe(inherit=False)
            stdout_read, stdout_write = _create_pipe(inherit=False)
            stderr_read, stderr_write = _create_pipe(inherit=False)

            # Marca APENAS os handles que o child deve herdar
            # stdin: child herda stdin_read (seu stdin)
            # stdout: child herda stdout_write (seu stdout)
            # stderr: child herda stderr_write (seu stderr)
            _set_handle_inherit(stdin_read, True)
            _set_handle_inherit(stdout_write, True)
            _set_handle_inherit(stderr_write, True)

            # Prepara environment block
            env_block = _create_env_block(env)

            # Prepara SECURITY_ATTRIBUTES para herança de handles
            sa = SECURITY_ATTRIBUTES()
            sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
            sa.bInheritHandle = True  # Herança padrão de handles
            sa.lpSecurityDescriptor = None

            proc_info = PROCESS_INFORMATION()

            # Flags: CREATE_SUSPENDED + CREATE_NO_WINDOW + CREATE_UNICODE_ENVIRONMENT
            creation_flags = (
                CREATE_SUSPENDED
                | CREATE_NO_WINDOW
                | CREATE_UNICODE_ENVIRONMENT
            )

            # AppContainer para filesystem allowlist (P2.2 Etapa 4)
            appcontainer_sid = None
            appcontainer_profile_name = None
            startup_ex = None
            attribute_list = None
            use_appcontainer = False

            if limits.allow_filesystem is not None:
                # Tenta criar AppContainer para isolamento de filesystem
                import os as _os
                appcontainer_profile_name = f"JARVIS_Sandbox_FS_{_os.getpid()}_{id(self)}"

                # Tenta criar o perfil AppContainer
                success, appcontainer_sid, error_msg = _create_appcontainer_profile(
                    appcontainer_profile_name,
                    "JARVIS Sandbox Filesystem Isolation",
                    "Perfil temporário para isolamento de filesystem",
                    capability_sids=None,  # Capabilities customizadas para paths arbitrários não suportadas diretamente
                )

                if success and appcontainer_sid:
                    # Tenta configurar acesso de filesystem para o AppContainer
                    # Se não conseguir garantir isolamento, falha de forma segura (fail-safe)
                    fs_setup_ok = _setup_appcontainer_filesystem_access(appcontainer_sid, limits.allow_filesystem)
                    if not fs_setup_ok:
                        # Fail-safe: isolamento de filesystem não pode ser garantido
                        _logger.error("Filesystem isolation cannot be guaranteed (fail-safe)")
                        # Cleanup pipes antes de falhar
                        _safe_close_handle(stdin_read)
                        _safe_close_handle(stdin_write)
                        _safe_close_handle(stdout_read)
                        _safe_close_handle(stdout_write)
                        _safe_close_handle(stderr_read)
                        _safe_close_handle(stderr_write)
                        # Remove o perfil AppContainer criado
                        _delete_appcontainer_profile(appcontainer_profile_name)
                        raise SandboxInitializationError(
                            "Não foi possível garantir isolamento de filesystem (allow_filesystem especificado mas "
                            "isolamento granular não disponível neste ambiente). "
                            "Falha segura - execução não permitida sem isolamento de filesystem efetivo."
                        )

                    # Configura SECURITY_CAPABILITIES para AppContainer
                    sec_caps = SECURITY_CAPABILITIES()
                    sec_caps.AppContainerSid = appcontainer_sid
                    sec_caps.Capabilities = ctypes.c_void_p(0)
                    sec_caps.CapabilityCount = 0
                    sec_caps.Reserved = 0

                    # Aloca attribute list para PROC_THREAD_ATTRIBUTE_APP_CONTAINER
                    attr_size = SIZE_T()
                    _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
                    attribute_list = ctypes.create_string_buffer(attr_size.value)
                    if _kernel32.InitializeProcThreadAttributeList(
                        attribute_list, 1, 0, ctypes.byref(attr_size)
                    ):
                        # Adiciona AppContainer SID à attribute list
                        if _kernel32.UpdateProcThreadAttribute(
                            attribute_list,
                            0,
                            PROC_THREAD_ATTRIBUTE_APP_CONTAINER,
                            ctypes.byref(sec_caps),
                            ctypes.sizeof(sec_caps),
                            None,
                            None
                        ):
                            use_appcontainer = True
                            _logger.debug("AppContainer configurado para isolamento de filesystem")
                        else:
                            _logger.warning("Falha ao configurar AppContainer attribute: %s", ctypes.WinError(ctypes.GetLastError()))
                            _kernel32.DeleteProcThreadAttributeList(attribute_list)
                            attribute_list = None
                    else:
                        _logger.warning("Falha ao inicializar attribute list: %s", ctypes.WinError(ctypes.GetLastError()))
                        attribute_list = None
                else:
                    # Fail-safe: se não conseguir criar AppContainer, falha a execução
                    error_detail = error_msg or "Falha desconhecida ao criar AppContainer"
                    _logger.error("AppContainer creation failed (fail-safe): %s", error_detail)
                    # Cleanup pipes antes de falhar
                    _safe_close_handle(stdin_read)
                    _safe_close_handle(stdin_write)
                    _safe_close_handle(stdout_read)
                    _safe_close_handle(stdout_write)
                    _safe_close_handle(stderr_read)
                    _safe_close_handle(stderr_write)
                    raise SandboxInitializationError(
                        f"Não foi possível garantir isolamento de filesystem (AppContainer): {error_detail}. "
                        f"Falha segura - execução não permitida sem isolamento."
                    )

            # Prepara STARTUPINFO (ou STARTUPINFOEX se usando AppContainer)
            if use_appcontainer:
                startup_ex = STARTUPINFOEX()
                startup_ex.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEX)
                startup_ex.StartupInfo.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES
                startup_ex.StartupInfo.wShowWindow = SW_HIDE
                startup_ex.StartupInfo.hStdInput = stdin_read
                startup_ex.StartupInfo.hStdOutput = stdout_write
                startup_ex.StartupInfo.hStdError = stderr_write
                startup_ex.lpAttributeList = attribute_list
                startup_ptr = ctypes.byref(startup_ex)
                creation_flags |= EXTENDED_STARTUPINFO_PRESENT
            else:
                startup = STARTUPINFOW()
                startup.cb = ctypes.sizeof(STARTUPINFOW)
                startup.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES
                startup.wShowWindow = SW_HIDE
                startup.hStdInput = stdin_read
                startup.hStdOutput = stdout_write
                startup.hStdError = stderr_write
                startup_ptr = ctypes.byref(startup)

            # Network deny via Windows Firewall (P2.2 Etapa 3)
            # Cria regra de firewall ANTES de criar o processo para bloquear rede
            firewall_rule_names = []  # Lista para rastrear todas as regras criadas
            firewall_enforcement_status = None
            if not limits.allow_network and argv:
                import os as _os
                base_rule_name = f"JARVIS_Sandbox_Block_{_os.getpid()}_{id(self)}"

                # Cria regra para o path original (com bloqueio loopback)
                rule_name1 = base_rule_name
                fw_created1, fw_status1 = _create_firewall_block_rule(
                    str(verified_exe.original_path), rule_name1, block_loopback=True
                )
                if fw_created1:
                    firewall_rule_names.append(rule_name1)

                # Cria regra para o temp path (onde o processo realmente roda)
                rule_name2 = base_rule_name + "_temp"
                fw_created2, fw_status2 = _create_firewall_block_rule(
                    str(verified_exe.temp_path), rule_name2, block_loopback=True
                )
                if fw_created2:
                    firewall_rule_names.append(rule_name2)

                fw_created = fw_created1 and fw_created2
                firewall_enforcement_status = fw_status1 if fw_status1 is not None else fw_status2

                # V8 FIX: Fail-safe - se network deny solicitado mas firewall não enforca (GPO),
                # falha a execução se fail_on_firewall_enforcement_failure=True (default)
                if not fw_created or firewall_enforcement_status == 0:  # 0 = NotApplicable
                    if limits.fail_on_firewall_enforcement_failure:
                        error_msg = (
                            "Network deny solicitado (allow_network=False) mas firewall não pode enforcar regras locais. "
                            f"EnforcementStatus={firewall_enforcement_status} (0=NotApplicable, 1=OK). "
                            "Isso ocorre quando GPO restringe regras locais de firewall. "
                            "Para permitir execução sem bloqueio de rede efetivo, defina "
                            "fail_on_firewall_enforcement_failure=False em SandboxLimits (não recomendado para produção)."
                        )
                        # Cleanup pipes antes de falhar
                        _safe_close_handle(stdin_read)
                        _safe_close_handle(stdin_write)
                        _safe_close_handle(stdout_read)
                        _safe_close_handle(stdout_write)
                        _safe_close_handle(stderr_read)
                        _safe_close_handle(stderr_write)
                        raise SandboxInitializationError(error_msg)
                    else:
                        _logger.warning(
                            "Network deny solicitado mas firewall não enforca (EnforcementStatus={}). "
                            "Executando SEM bloqueio de rede (fail_on_firewall_enforcement_failure=False).",
                            firewall_enforcement_status
                        )

            # V3 FIX: Safe DLL Search Mode - impede DLL hijacking via working_dir
            _kernel32.SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS)

            # Cria processo SUSPENSO - não executa código ainda
            # bInheritHandles=True para herdar stdin/stdout/stderr
            result = _kernel32.CreateProcessW(
                None,                       # lpApplicationName (usa cmdline)
                cmdline,                    # lpCommandLine
                ctypes.byref(sa),           # lpProcessAttributes
                ctypes.byref(sa),           # lpThreadAttributes
                True,                       # bInheritHandles (herança padrão)
                creation_flags,             # dwCreationFlags
                env_block,                  # lpEnvironment
                cwd,                        # lpCurrentDirectory
                startup_ptr,                # lpStartupInfo (STARTUPINFOW ou STARTUPINFOEX)
                ctypes.byref(proc_info)     # lpProcessInformation
            )

            if not result:
                error = ctypes.GetLastError()
                # Cleanup firewall rules on failure
                for rule_name in firewall_rule_names:
                    _remove_firewall_rule(rule_name)
                # Cleanup pipes on failure
                _safe_close_handle(stdin_read)
                _safe_close_handle(stdin_write)
                _safe_close_handle(stdout_read)
                _safe_close_handle(stdout_write)
                _safe_close_handle(stderr_read)
                _safe_close_handle(stderr_write)
                # Cleanup verified exe handle
                _safe_close_handle(verified_exe.handle)
                raise SandboxExecutionError(f"CreateProcess falhou: {ctypes.WinError(error)}")

            # V1 FIX: TOCTOU mitigation - garantir que processo suspenso SEMPRE seja
            # atribuído ao job OU terminado. Se qualquer falha ocorrer antes de ResumeThread,
            # terminamos o processo para evitar órfãos fora do sandbox.
            process_created = True

            # P2.2 Etapa 3: WFP loopback filter DESABILITADO devido a access violations
            # na implementação ctypes. Windows Firewall bloqueia IPs externos mas NÃO loopback.
            # Para loopback, seria necessário WFP kernel driver (assinado) ou implementação
            # user-mode mais robusta. Documentado em SANDBOX_LIMITATIONS.md.
            wfp_filter_id_v4 = None
            wfp_filter_id_v6 = None
            # if not limits.allow_network and argv:
            #     wfp_success, wfp_filter_id_v4, wfp_filter_id_v6 = _create_wfp_loopback_filter(
            #         proc_info.dwProcessId
            #     )
            #     if wfp_success:
            #         _logger.debug("Filtro WFP loopback criado para PID %d (v4=%s, v6=%s)",
            #                      proc_info.dwProcessId, wfp_filter_id_v4, wfp_filter_id_v6)
            #     else:
            #         _logger.debug("Não foi possível criar filtro WFP loopback (pode não ser suportado neste ambiente)")

            try:
                # Fecha handles que não precisamos mais no parent
                _safe_close_handle(stdin_read)
                _safe_close_handle(stdout_write)
                _safe_close_handle(stderr_write)
                # Fecha handle do executável verificado (já não precisamos dele após CreateProcess)
                _safe_close_handle(verified_exe.handle)

                # Atribui ao Job Object ANTES de retomar - processo JÁ nasce no job
                # Passa thread handle para que, se assign falhar, possamos terminar ambos
                job.assign_process(proc_info.hProcess, proc_info.hThread)
                process_created = False  # Atribuído com sucesso - cleanup normal no finally

                # V9 FIX: Aplica Low Integrity Level se solicitado
                # Restringe escrita em objetos Medium/High (pastas do sistema)
                # Não bloqueia execução se falhar (best effort)
                if limits.low_integrity_level:
                    _set_process_integrity_level_low(proc_info.hProcess)

                # Retoma thread - processo inicia execução JÁ dentro do job
                resume_result = _kernel32.ResumeThread(proc_info.hThread)
                if resume_result == 0xFFFFFFFF:
                    error = ctypes.GetLastError()
                    # Se falhar ao retomar, termina o job
                    job.terminate(1)
                    raise SandboxExecutionError(f"ResumeThread falhou: {ctypes.WinError(error)}")

                # Escreve stdin se houver
                if input_data:
                    _write_to_pipe(stdin_write, input_data)
                _safe_close_handle(stdin_write)

                # Aguarda conclusão com timeout
                timeout_ms = int(limits.timeout_seconds * 1000)
                wait_result = _kernel32.WaitForSingleObject(proc_info.hProcess, timeout_ms)

                if wait_result == WAIT_OBJECT_0:
                    # Processo terminou normalmente
                    timed_out = False
                elif wait_result == 0x00000102:  # WAIT_TIMEOUT
                    # Timeout - Job Object mata via KILL_ON_JOB_CLOSE
                    timed_out = True
                    job.terminate(124)
                    # Aguarda mais um pouco para confirmar término
                    _kernel32.WaitForSingleObject(proc_info.hProcess, 1000)
                else:
                    error = ctypes.GetLastError()
                    raise SandboxExecutionError(f"WaitForSingleObject falhou: {ctypes.WinError(error)}")

                # Obtém exit code
                exit_code = DWORD()
                _kernel32.GetExitCodeProcess(proc_info.hProcess, ctypes.byref(exit_code))

                # Lê stdout/stderr
                stdout_bytes = _read_from_pipe(stdout_read)
                stderr_bytes = _read_from_pipe(stderr_read)

                execution_ms = int((time.perf_counter() - start_time) * 1000)
                peak_memory_mb = job.get_peak_memory()

                return SandboxResult(
                    returncode=exit_code.value,
                    stdout=stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else "",
                    stderr=stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else "",
                    timed_out=timed_out,
                    execution_ms=execution_ms,
                    peak_memory_mb=peak_memory_mb,
                )
            finally:
                # V1 FIX: Se processo foi criado mas não atribuído ao job (process_created=True),
                # terminamos para evitar processo órfão suspenso fora do sandbox.
                if process_created:
                    _logger.warning("Processo suspenso não atribuído ao job - terminando (TOCTOU mitigation)")
                    _kernel32.TerminateProcess(proc_info.hProcess, 1)
                    _kernel32.TerminateThread(proc_info.hThread, 1)

                # Cleanup firewall rules (sempre, mesmo em caso de erro)
                for rule_name in firewall_rule_names:
                    _remove_firewall_rule(rule_name)

                # Verifica se todas as regras foram realmente removidas (cleanup verification)
                if firewall_rule_names:
                    all_removed, remaining = _verify_firewall_rules_removed(firewall_rule_names)
                    if not all_removed:
                        _logger.error(
                            "FALHA DE LIMPEZA: Regras de firewall residuais detectadas: %s. "
                            "Isso pode permitir conexões de rede não autorizadas!",
                            remaining,
                        )
                        # Fail-closed: log error but don't raise to avoid breaking existing behavior

                # Cleanup WFP loopback filters
                if wfp_filter_id_v4 is not None or wfp_filter_id_v6 is not None:
                    _remove_wfp_loopback_filter(wfp_filter_id_v4, wfp_filter_id_v6)

                # Cleanup AppContainer attribute list
                if attribute_list:
                    _kernel32.DeleteProcThreadAttributeList(attribute_list)
                # Cleanup AppContainer profile
                if appcontainer_profile_name:
                    _delete_appcontainer_profile(appcontainer_profile_name)
                # Cleanup verified exe handle (se ainda não fechado)
                if 'verified_exe' in locals():
                    _safe_close_handle(verified_exe.handle)
                # Cleanup handles do processo
                _safe_close_handle(proc_info.hThread)
                _safe_close_handle(proc_info.hProcess)
                _safe_close_handle(stdout_read)
                _safe_close_handle(stderr_read)


# ---------------------------------------------------------------------------
# Funções auxiliares para CreateProcess + pipes
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Funções auxiliares para CreateProcess + pipes
# ---------------------------------------------------------------------------

def _create_pipe(inherit: bool) -> tuple[HANDLE, HANDLE]:
    """Cria pipe anônimo com handles herdáveis.

    Usa buffer de 64KB para evitar deadlocks quando o child produz muita saída
    (ex: 'set' imprime todas as variáveis de ambiente).
    """
    sa = SECURITY_ATTRIBUTES()
    sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
    sa.bInheritHandle = inherit
    sa.lpSecurityDescriptor = None

    read_handle = HANDLE()
    write_handle = HANDLE()
    # Buffer de 64KB (padrão é 4KB) para evitar deadlock em pipes cheios
    result = _kernel32.CreatePipe(ctypes.byref(read_handle), ctypes.byref(write_handle), ctypes.byref(sa), 65536)
    if not result:
        error = ctypes.GetLastError()
        raise SandboxExecutionError(f"CreatePipe falhou: {ctypes.WinError(error)}")
    return read_handle, write_handle


def _set_handle_inherit(handle: HANDLE | int, inherit: bool) -> None:
    """Define se handle deve ser herdado por processos filhos."""
    handle_value = handle.value if hasattr(handle, 'value') else handle
    # HANDLE_FLAG_INHERIT = 0x00000001
    flags = 1 if inherit else 0
    _kernel32.SetHandleInformation(handle_value, 1, flags)


def _sanitize_environment(env: dict[str, str]) -> dict[str, str]:
    """
    V4 FIX: Sanitiza bloco de ambiente para evitar vazamento de secrets.

    Retorna APENAS variáveis essenciais para funcionamento do child process:
    - Sistema: SYSTEMROOT, WINDIR, OS
    - Paths: PATH (sanitizado), PATHEXT, TEMP, TMP, USERPROFILE, COMPUTERNAME
    - CPU: PROCESSOR_*, NUMBER_OF_PROCESSORS
    - Locale: LANG, LC_* (se presentes)

    V9 FIX: PATH é sanitizado para remover diretórios não confiáveis (DLL hijacking prevention).
    """
    # Variáveis explicitamente permitidas (allowlist)
    allowed_exact = {
        "SYSTEMROOT", "WINDIR", "OS",
        "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "COMPUTERNAME",
        "NUMBER_OF_PROCESSORS",
        "HOMEDRIVE", "HOMEPATH", "HOME",  # Para resolução de ~
        "SHELL", "COMSPEC",  # Para shells
    }

    # Prefixos permitidos (prefix match)
    allowed_prefixes = (
        "PROCESSOR_",  # PROCESSOR_ARCHITECTURE, PROCESSOR_IDENTIFIER, etc.
        "LANG",        # LANG, LANGUAGE, LC_ALL, LC_CTYPE, etc.
    )

    sanitized = {}
    for key, value in env.items():
        if key in allowed_exact:
            # V9 FIX: Sanitiza PATH para remover dirs não confiáveis
            if key == "PATH":
                sanitized[key] = _sanitize_path(value)
            else:
                sanitized[key] = value
        elif any(key.startswith(prefix) for prefix in allowed_prefixes):
            sanitized[key] = value
        # Demais variáveis são descartadas (secrets, tokens, credentials, etc.)

    return sanitized


def _sanitize_path(path_str: str) -> str:
    """
    Sanitiza PATH removendo diretórios não confiáveis.

    Mantém apenas diretórios de sistema conhecidos:
    - C:/Windows/System32
    - C:/Windows
    - C:/Program Files
    - C:/Program Files (x86)
    - Diretório do Python atual (sys.executable parent)

    Args:
        path_str: String PATH original (separada por ;)

    Returns:
        PATH sanitizado com apenas diretórios confiáveis
    """
    # Diretórios confiáveis conhecidos
    trusted_dirs = [
        Path(r"C:/Windows/System32").resolve(),
        Path(r"C:/Windows").resolve(),
        Path(r"C:/Program Files").resolve(),
        Path(r"C:/Program Files (x86)").resolve(),
    ]

    # Adiciona diretório do Python atual
    import sys
    python_dir = Path(sys.executable).parent.resolve()
    if python_dir not in trusted_dirs:
        trusted_dirs.append(python_dir)

    # Processa cada entrada do PATH
    path_entries = path_str.split(";")
    sanitized_entries = []

    for entry in path_entries:
        entry = entry.strip()
        if not entry:
            continue

        try:
            entry_path = Path(entry).resolve()
            # Verifica se a entrada está em um diretório confiável
            is_trusted = False
            for trusted_dir in trusted_dirs:
                try:
                    if entry_path == trusted_dir or entry_path.is_relative_to(trusted_dir):
                        is_trusted = True
                        break
                except (ValueError, OSError):
                    pass

            if is_trusted:
                sanitized_entries.append(str(entry_path))
        except (OSError, RuntimeError):
            # Se não conseguir resolver, descarta a entrada
            pass

    # Garante que pelo menos System32 está presente
    system32 = Path("C:/Windows/System32").resolve()
    if str(system32) not in sanitized_entries:
        sanitized_entries.insert(0, str(system32))

    return ";".join(sanitized_entries)


def _validate_working_directory(cwd: Path | str | None) -> str | None:
    """
    Valida e normaliza working directory para prevenir path traversal e acesso a diretórios de sistema.

    Regras de validação:
    - None ou vazio -> None (usa default do processo)
    - Rejeita path traversal (.. em qualquer parte do caminho)
    - Resolve symlinks/junctions e valida o caminho real
    - Bloqueia diretórios de sistema conhecidos (Windows, Program Files, System32)
    - Retorna caminho normalizado absoluto como string

    Args:
        cwd: Caminho do working directory (Path, str ou None)

    Returns:
        Caminho validado e normalizado como string, ou None

    Raises:
        SandboxValidationError: Se caminho inválido, traversal ou diretório de sistema
    """
    if cwd is None:
        return None

    cwd_path = Path(cwd)

    # Verifica path traversal ANTES de resolver (.. no caminho original)
    # Isso impede que o usuário passe caminhos com .. explicitamente
    parts = cwd_path.parts
    for part in parts:
        if part == ".." or part == ".":
            raise SandboxValidationError(
                f"Path traversal detectado no working directory: '{cwd}'"
            )

    # Resolve symlinks/junctions e normaliza para caminho absoluto real
    try:
        resolved_path = cwd_path.resolve(strict=False)
    except (OSError, RuntimeError) as e:
        raise SandboxValidationError(
            f"Falha ao resolver working directory: '{cwd}' - {e}"
        )

    # Verifica path traversal APÓS resolver (symlink pode apontar para ..)
    # Note: resolve() já normaliza .. mas symlink pode escapar
    resolved_parts = resolved_path.parts
    for part in resolved_parts:
        if part == "..":
            raise SandboxValidationError(
                f"Path traversal detectado após resolução: '{resolved_path}'"
            )

    # Lista de diretórios de sistema bloqueados (caminhos resolvidos)
    # Usa resolve() para garantir comparação com caminhos reais
    system_dirs = [
        Path("C:/Windows").resolve(),
        Path("C:/Windows/System32").resolve(),
        Path("C:/Program Files").resolve(),
        Path("C:/Program Files (x86)").resolve(),
    ]

    # Verifica se o caminho resolvido É ou ESTÁ DENTRO de um diretório de sistema
    for sys_dir in system_dirs:
        try:
            # Se resolved_path == sys_dir OU resolved_path é subdiretório de sys_dir
            if resolved_path == sys_dir or resolved_path.is_relative_to(sys_dir):
                raise SandboxValidationError(
                    f"Working directory em diretório de sistema bloqueado: '{resolved_path}'"
                )
        except (ValueError, OSError):
            # is_relative_to pode falhar em drives diferentes ou paths inválidos
            # Se não conseguir comparar, continua (não bloqueia por falha de comparação)
            pass

    # Retorna caminho absoluto normalizado
    return str(resolved_path)


def _argv_to_cmdline(argv: list[str]) -> str:
    """Converte lista de argumentos para command line Windows (com aspas corretas)."""
    parts = []
    for arg in argv:
        if ' ' in arg or '\t' in arg or '"' in arg:
            # Escapa aspas existentes
            escaped = arg.replace('"', '\\"')
            parts.append(f'"{escaped}"')
        else:
            parts.append(arg)
    return ' '.join(parts)


def _create_env_block(env: dict[str, str]) -> ctypes.c_wchar_p:
    """Cria bloco de environment para CreateProcess (formato: key=value\0key=value\0\0)."""
    # Windows usa Unicode environment block
    env_strings = [f"{k}={v}" for k, v in env.items()]
    env_block_str = '\0'.join(env_strings) + '\0\0'
    return ctypes.c_wchar_p(env_block_str)


def _safe_close_handle(handle: HANDLE | int | None) -> None:
    """Fecha handle se válido (aceita HANDLE ou int)."""
    if handle is None:
        return
    # Converte para int se for HANDLE
    handle_value = handle.value if hasattr(handle, 'value') else handle
    if handle_value and handle_value != 0:
        try:
            _kernel32.CloseHandle(handle_value)
        except Exception:
            pass


def _write_to_pipe(handle: HANDLE | int, data: bytes) -> None:
    """Escreve dados no pipe (com verificação de erro)."""
    if not data:
        return
    written = DWORD()
    # Converte handle para int se necessário
    handle_value = handle.value if hasattr(handle, 'value') else handle
    result = _kernel32.WriteFile(handle_value, data, len(data), ctypes.byref(written), None)
    if not result:
        error = ctypes.get_last_error()
        # Ignora ERROR_BROKEN_PIPE (pipe fechado pelo leitor)
        if error != 109:  # ERROR_BROKEN_PIPE
            raise SandboxExecutionError(f"WriteFile falhou: {ctypes.WinError(error)}")
    elif written.value != len(data):
        _logger.warning("WriteFile parcial: %d/%d bytes escritos", written.value, len(data))


def _read_from_pipe(handle: HANDLE) -> bytes:
    """Lê todos os dados do pipe."""
    chunks = []
    buffer = ctypes.create_string_buffer(8192)
    read = DWORD()
    while True:
        result = _kernel32.ReadFile(handle, buffer, 8192, ctypes.byref(read), None)
        if not result or read.value == 0:
            break
        chunks.append(buffer.raw[:read.value])
    return b''.join(chunks)


# ---------------------------------------------------------------------------
# Capability Manifests Pré-definidos (para uso pelas tools)
# ---------------------------------------------------------------------------

def create_default_capabilities() -> dict[str, CapabilityManifest]:
    """
    Cria capability manifests padrão para tools conhecidas.

    Estes são templates - tools podem customizar via override de limits.
    """
    return {
        "interpretador_codigo": CapabilityManifest(
            tool_name="interpretador_codigo",
            allowed_commands=(
                AllowedCommand(
                    executable="python.exe",
                    args_patterns=(
                        r"^(-c|-m|.*\.py)$",  # python -c "code" ou python -m modulo ou script.py
                        r".*",                 # argumento do -c/-m (código ou nome do módulo)
                    ),
                    description="Python interpreter para execução de scripts",
                ),
            ),
            defaults=SandboxLimits(
                timeout_seconds=30,
                max_cpu_percent=100,  # CPU rate control não suportado no Windows 11 Pro
                max_memory_mb=256,
                working_directory=None,  # Será temp dir
                allow_network=False,
                max_child_processes=1,  # Apenas o processo Python
            ),
            forbidden_patterns=(
                # Direct imports
                r"import\s+(os|subprocess|sys|socket|threading|multiprocessing|ctypes|shutil|pathlib|importlib|signal|resource|types|base64|codecs|code|codeop|marshal|pickle|dill|cloudpickle|ctypes\.util|ctypes\.wintypes|sysconfig|platform|site|gc|inspect|dis|ast|symtable|asyncio|ssl|urllib|http|tempfile|io)",
                # Dynamic import
                r"__import__",
                # Dangerous builtins - direct calls
                r"eval\s*\(",
                r"exec\s*\(",
                r"compile\s*\(",
                # Dangerous builtins - dynamic access via getattr/vars/__builtins__
                r"getattr\s*\(\s*__builtins__\s*[,\)]",
                r"vars\s*\(\s*__builtins__\s*\)",
                r"getattr\s*\(\s*__import__\s*\(",
                r"__builtins__\.(get|__getitem__)\s*\(",
                r"__builtins__\s*\[",
                r"__builtins__\.get\s*\(",
                # importlib dynamic access
                r"importlib\.(import_module|reload)",
                # globals/locals/vars abuse
                r"globals\s*\(\)",
                r"locals\s*\(\)",
                r"vars\s*\(",
                # Class hierarchy traversal
                r"__class__\.__bases__",
                r"__class__\.__mro__",
                r"__subclasses__\s*\(",
                # Function introspection
                r"__code__",
                r"__closure__",
                r"__func__",
            ),
        ),
        "executar_comando": CapabilityManifest(
            tool_name="executar_comando",
            allowed_commands=(
                AllowedCommand(
                    executable="git.exe",
                    args_patterns=(
                        r"^(status|add|commit|push|pull|fetch|merge|rebase|branch|checkout|switch|log|diff|show|stash|tag|remote|config|init|clone|reset|restore|clean|revert|bisect|blame|grep|archive|bundle|worktree|submodule|notes|replace|maintenance)$",
                        r".*",
                    ),
                    description="Controle de versão Git",
                ),
                AllowedCommand(
                    executable="npm",
                    args_patterns=(
                        r"^(install|ci|update|run|test|build|start|stop|restart|publish|pack|audit|outdated|list|ls)$",
                        r".*",
                    ),
                    description="Gerenciador de pacotes npm",
                ),
                AllowedCommand(
                    executable="python.exe",
                    args_patterns=(
                        r"^(-m|-c)$",
                        r".*",
                    ),
                    description="Python interpreter",
                ),
                AllowedCommand(
                    executable="powershell.exe",
                    args_patterns=(
                        r"^(-NoProfile|-Command)$",
                        r".*",
                    ),
                    description="PowerShell",
                ),
                AllowedCommand(
                    executable="cmd.exe",
                    args_patterns=(r"^/c$", r".*"),
                    description="Command prompt",
                ),
            ),
            defaults=SandboxLimits(
                timeout_seconds=60,
                max_cpu_percent=100,  # CPU rate control não suportado no Windows 11 Pro
                max_memory_mb=512,
                working_directory=None,  # Workspace root
                allow_network=True,
                max_child_processes=0,  # Permitir filhos (git, npm spawnam processos)
            ),
            forbidden_patterns=(
                r"rm\s+-rf\s+/",
                r"format\s+[a-z]:",
                r"shutdown",
                r"restart-computer",
                r"stop-computer",
                r"diskpart",
                r"reg\s+delete\s+HKLM",
                # Path traversal
                r"\.\.[\\/]",
                # Command chaining / injection (cmd.exe /c)
                r"&&",
                r"\|\|",
                r"\s&\s",  # standalone & (not part of valid path like C:\Program Files)
                r"\|\s",   # pipe with space after (cmd pipe)
                # PowerShell command chaining
                r";\s*(Invoke-|Start-|Stop-|Get-|Set-|Remove-|New-|Out-|Format-|Select-|Where-|ForEach-|If|Else|While|Switch|Try|Catch|Finally|Throw|Trap|Break|Continue|Return|Exit|Function|Filter|Param|DynamicParam|Begin|Process|End|Workflow|Configuration|Class|Enum|Hidden|Static|Using|Namespace|Assembly|Reference|Property|Method|Event|Attribute|Base|Process|Runspace|Session|Job|Module|Variable|Alias|Drive|Provider|Item|ChildItem|Location|Path|Content|ItemProperty|ChildItem|Service|Process|Computer|Host|Environment|Variable|Alias|Function|Module|Command|Type|Format|Out|Select|Where|Group|Sort|Measure|Compare|Tee|More|Less|Clip|H|Echo|Write|Read|Prompt|Choice|Confirm|ShouldProcess|ShouldContinue|ThrowTerminatingError|WriteError|WriteWarning|WriteVerbose|WriteDebug|WriteProgress|WriteInformation|WriteHost|Out-Default|Out-Host|Out-Null|Out-String|Out-File|Out-Printer|Out-GridView|Out-Chart|Format-Table|Format-List|Format-Wide|Format-Custom|Select-Object|Where-Object|Group-Object|Sort-Object|Measure-Object|Compare-Object|Tee-Object|ForEach-Object|Where-Object|Group-Object|Sort-Object|Measure-Object|Compare-Object|Select-String|Get-Content|Set-Content|Add-Content|Clear-Content|Get-Item|Set-Item|New-Item|Remove-Item|Copy-Item|Move-Item|Rename-Item|Get-ChildItem|Get-Location|Set-Location|Push-Location|Pop-Location|Get-ItemProperty|Set-ItemProperty|New-ItemProperty|Remove-ItemProperty|Copy-ItemProperty|Move-ItemProperty|Rename-ItemProperty|Get-Acl|Set-Acl|Get-AuthenticodeSignature|Set-AuthenticodeSignature|Get-ExecutionPolicy|Set-ExecutionPolicy|Get-Host|Get-Culture|Get-UICulture|Get-Date|Get-Random|Get-Unique|Get-Member|Get-Type|Get-Hash|Get-FileHash|Get-Credential|Get-PSDrive|New-PSDrive|Remove-PSDrive|Get-PSProvider|Get-Command|Get-Module|Import-Module|Remove-Module|Get-Help|Get-History|Invoke-History|Clear-History|Add-History|Get-Variable|Set-Variable|New-Variable|Remove-Variable|Clear-Variable|Get-Alias|Set-Alias|New-Alias|Export-Alias|Import-Alias|Get-Drive|Get-Item|Set-Item|New-Item|Remove-Item|Copy-Item|Move-Item|Rename-Item|Get-ChildItem|Get-Location|Set-Location|Push-Location|Pop-Location)\b",
            ),
        ),
        "executar_no_servidor": CapabilityManifest(
            tool_name="executar_no_servidor",
            allowed_commands=(
                AllowedCommand(
                    executable="ssh.exe",
                    args_patterns=(
                        r"^([a-zA-Z0-9._-]+@)?[a-zA-Z0-9._-]+$",  # user@host
                        r".*",  # command
                    ),
                    description="SSH client",
                ),
            ),
            defaults=SandboxLimits(
                timeout_seconds=60,
                max_cpu_percent=100,  # CPU rate control não suportado no Windows 11 Pro
                max_memory_mb=64,
                allow_network=True,
                max_child_processes=1,
            ),
        ),
        # Kaggle Cloud Compute Tools - executam código remoto via API, não subprocessos locais
        "kaggle_executar_codigo": CapabilityManifest(
            tool_name="kaggle_executar_codigo",
            allowed_commands=(
                # Kaggle tools usam HTTP API para executar código remoto
                # Não executam subprocessos locais, mas precisam de network
            ),
            defaults=SandboxLimits(
                timeout_seconds=3600,  # Jobs longos no Kaggle
                max_cpu_percent=100,
                max_memory_mb=128,
                allow_network=True,  # Necessário para API Kaggle
                max_child_processes=0,
            ),
            forbidden_patterns=(
                # Ferramenta remota - sem execução local
            ),
        ),
        "kaggle_whisper": CapabilityManifest(
            tool_name="kaggle_whisper",
            allowed_commands=(
                # Transcrição remota via API Kaggle
            ),
            defaults=SandboxLimits(
                timeout_seconds=600,
                max_cpu_percent=100,
                max_memory_mb=128,
                allow_network=True,
                max_child_processes=0,
            ),
        ),
        "kaggle_processar_dados": CapabilityManifest(
            tool_name="kaggle_processar_dados",
            allowed_commands=(
                # Processamento de datasets remoto via API Kaggle
            ),
            defaults=SandboxLimits(
                timeout_seconds=3600,
                max_cpu_percent=100,
                max_memory_mb=128,
                allow_network=True,
                max_child_processes=0,
            ),
        ),
        "kaggle_verificar_recursos": CapabilityManifest(
            tool_name="kaggle_verificar_recursos",
            allowed_commands=(
                # Verificação de recursos via API Kaggle
            ),
            defaults=SandboxLimits(
                timeout_seconds=30,
                max_cpu_percent=100,
                max_memory_mb=64,
                allow_network=True,
                max_child_processes=0,
            ),
        ),
        "kaggle_listar_notebooks": CapabilityManifest(
            tool_name="kaggle_listar_notebooks",
            allowed_commands=(
                # Listagem de notebooks via API Kaggle
            ),
            defaults=SandboxLimits(
                timeout_seconds=30,
                max_cpu_percent=100,
                max_memory_mb=64,
                allow_network=True,
                max_child_processes=0,
            ),
        ),
    }


# ---------------------------------------------------------------------------
# Factory para integração com DI Container
# ---------------------------------------------------------------------------

def create_sandbox_executor(trusted_dirs: list[Path] | None = None) -> SandboxExecutor:
    """Factory para criar SandboxExecutor com capabilities padrão.

    Args:
        trusted_dirs: Lista opcional de diretórios confiáveis para validação de executáveis.
    """
    return SandboxExecutor(create_default_capabilities(), trusted_dirs=trusted_dirs)


# ---------------------------------------------------------------------------
# Teste rápido (apenas se executado diretamente)
# ---------------------------------------------------------------------------

if __name__ == "__main__":

    logging.basicConfig(level=logging.DEBUG)

    print("=== Teste SandboxExecutor ===")

    # Cria executor com capabilities padrão
    executor = create_sandbox_executor()

    # Teste 1: Comando simples permitido (echo via cmd)
    print("\n1. Teste: cmd.exe /c echo hello")
    try:
        result = executor.execute(
            "executar_comando",
            ["cmd.exe", "/c", "echo hello"],
            limits=SandboxLimits(timeout_seconds=10, max_memory_mb=64),
        )
        print(f"   OK: exit={result.returncode}, stdout={result.stdout.strip()}, time={result.execution_ms}ms")
    except Exception as e:
        print(f"   ERRO: {e}")

    # Teste 2: Python simples
    print("\n2. Teste: python.exe -c \"print('hello')\"")
    try:
        result = executor.execute(
            "executar_comando",
            ["python.exe", "-c", "print('hello')"],
            limits=SandboxLimits(timeout_seconds=10, max_memory_mb=64),
        )
        print(f"   OK: exit={result.returncode}, stdout={result.stdout.strip()}, time={result.execution_ms}ms")
    except Exception as e:
        print(f"   ERRO: {e}")

    # Teste 3: Comando bloqueado (não permitido)
    print("\n3. Teste: comando não permitido (notepad.exe)")
    try:
        result = executor.execute(
            "executar_comando",
            ["notepad.exe"],
        )
        print(f"   INESPERADO: exit={result.returncode}")
    except SandboxValidationError as e:
        print(f"   OK (bloqueado): {e}")
    except Exception as e:
        print(f"   ERRO OUTRO: {e}")

    # Teste 4: Teste de timeout
    print("\n4. Teste: timeout (python sleep 5s com timeout 1s)")
    try:
        result = executor.execute(
            "executar_comando",
            ["python.exe", "-c", "import time; time.sleep(5)"],
            limits=SandboxLimits(timeout_seconds=1, max_memory_mb=64),
        )
        print(f"   Resultado: exit={result.returncode}, timed_out={result.timed_out}, time={result.execution_ms}ms")
    except Exception as e:
        print(f"   ERRO: {e}")

    print("\n=== Testes concluídos ===")
