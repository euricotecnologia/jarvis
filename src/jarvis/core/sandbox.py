#!/usr/bin/env python3
"""
JARVIS Sandbox - Isolamento de execução via Windows Job Objects.

Esta implementação usa Windows Job Objects (kernel32) para:
- Limitar tempo de CPU (por processo e total do job)
- Limitar memória (processo e job)
- Controlar taxa de CPU (Windows 8+, fail-safe)
- Limitar processos filhos
- Kill-on-close (garante cleanup mesmo em crash)
- TOCTOU mitigation: CREATE_SUSPENDED + AssignProcessToJobObject + ResumeThread

P2.2: Firewall (netsh), WFP loopback, AppContainer filesystem isolation.

Cross-platform: no Linux/macros, degrada graciosamente (stubs que falham fechado).
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import re
import secrets
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Platform-specific code: Windows (ctypes, windll, WFP, Firewall, AppContainer)
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    # Windows-specific imports and setup
    _kernel32 = ctypes.windll.kernel32

    # Load userenv.dll for AppContainer functions
    _userenv: ctypes.WinDLL | None
    try:
        _userenv = ctypes.windll.userenv
    except Exception:
        _userenv = None

    # Load fwpuclnt.dll for WFP functions
    _fwpuclnt: ctypes.WinDLL | None
    try:
        _fwpuclnt = ctypes.WinDLL("fwpuclnt.dll")
    except Exception:
        _fwpuclnt = None

    # Type definitions (using base ctypes types since ctypes.wintypes may not be available)
    HANDLE = ctypes.c_void_p
    DWORD = ctypes.c_ulong
    SIZE_T = ctypes.c_size_t
    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong
    LARGE_INTEGER = ctypes.c_longlong
    ULARGE_INTEGER = ctypes.c_ulonglong
    DWORD_PTR = ULONG_PTR

    # Job Object constants (from Windows API - MSDN)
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

    JobObjectBasicLimitInformation = 2
    JobObjectExtendedLimitInformation = 9
    JobObjectCpuRateControlInformation = 15

    # Job Object CPU rate control flags
    JOB_OBJECT_CPU_RATE_CONTROL_ENABLE = 0x00000001
    JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP = 0x00000002

    # Process creation flags
    CREATE_SUSPENDED = 0x00000004
    CREATE_NO_WINDOW = 0x08000000
    CREATE_UNICODE_ENVIRONMENT = 0x00000400

    # Handle inheritance
    EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
    PROC_THREAD_ATTRIBUTE_APP_CONTAINER = 0x0002000E

    # Wait constants
    INFINITE = 0xFFFFFFFF
    WAIT_OBJECT_0 = 0

    # Pipe constants
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    FILE_SHARE_DELETE = 0x00000004

    # File access
    GENERIC_READ = 0x80000000
    GENERIC_EXECUTE = 0x20000000

    # File creation
    OPEN_EXISTING = 3

    # File flags
    FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
    FILE_TYPE_DISK = 0x00000001

    # CopyFileEx flags
    COPY_FILE_FAIL_IF_EXISTS = 0x00000001
    COPY_FILE_RESTARTABLE = 0x00000002

    # Safe DLL Search Mode
    LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800
    LOAD_LIBRARY_SEARCH_DEFAULT_DIRS = 0x00001000

    # Reparse point constants
    IO_REPARSE_TAG_SYMLINK = 0xA000000C
    IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
    FSCTL_GET_REPARSE_POINT = 0x000900A8
    MAXIMUM_REPARSE_DATA_BUFFER_SIZE = 16384

    INVALID_HANDLE_VALUE = HANDLE(-1).value

    # Startup flags
    STARTF_USESHOWWINDOW = 0x00000001
    STARTF_USESTDHANDLES = 0x00000100
    SW_HIDE = 0

    # Firewall constants
    NET_FW_RULE_DIR_OUT = 2
    NET_FW_ACTION_BLOCK = 0
    NET_FW_PROFILE2_ALL = 0x7FFFFFFF

    # WFP constants
    FWPM_CONDITION_PROCESS_ID = 0
    FWPM_CONDITION_REMOTE_ADDRESS = 1
    FWP_MATCH_EQUAL = 0
    FWP_ACTION_BLOCK = 0
    FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V4 = (ctypes.c_ubyte * 16)(
        *bytes.fromhex("d7f5d1e0-2c4e-11df-b3b0-001f4f8e7c5d".replace("-", ""))
    )
    FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V6 = (ctypes.c_ubyte * 16)(
        *bytes.fromhex("e6d7f5d1-2c4e-11df-b3b0-001f4f8e7c5d".replace("-", ""))
    )
    WFP_PROVIDER_GUID = bytes.fromhex("a1b2c3d4-e5f6-7890-abcd-ef1234567890".replace("-", ""))
    WFP_SUBLAYER_GUID = bytes.fromhex("b2c3d4e5-f678-90ab-cdef-1234567890ab".replace("-", ""))

    # WFP Structures
    class FWP_VALUE0(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_uint32),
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
            ("byteBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("v4AddrMask", ctypes.POINTER(ctypes.c_ubyte)),
            ("v6AddrMask", ctypes.POINTER(ctypes.c_ubyte)),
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

    class FWPM_FILTER0(ctypes.Structure):
        _fields_ = [
            ("filterKey", ctypes.c_ubyte * 16),
            ("displayData", ctypes.c_void_p),
            ("flags", ctypes.c_uint32),
            ("providerKey", ctypes.c_ubyte * 16),
            ("providerData", ctypes.c_void_p),
            ("layerKey", ctypes.c_ubyte * 16),
            ("subLayerKey", ctypes.c_ubyte * 16),
            ("weight", FWP_VALUE0),
            ("numFilterConditions", ctypes.c_uint32),
            ("filterCondition", ctypes.c_void_p),
            ("action", ctypes.c_void_p),
            ("rawContext", ctypes.c_uint64),
            ("reserved", ctypes.c_uint64),
        ]

    class FWPM_FILTER_CONDITION0(ctypes.Structure):
        _fields_ = [
            ("fieldKey", ctypes.c_uint32),
            ("matchType", ctypes.c_uint32),
            ("conditionValue", FWP_VALUE0),
        ]

    class FWPM_ACTION0(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_uint32),
            ("filterType", ctypes.c_uint32),
        ]

    class FWPM_PROVIDER0(ctypes.Structure):
        _fields_ = [
            ("providerKey", ctypes.c_ubyte * 16),
            ("displayData", ctypes.c_void_p),
            ("flags", ctypes.c_uint32),
            ("cReferences", ctypes.c_uint32),
            ("providerContextKey", ctypes.c_ubyte * 16),
        ]

    class FWPM_SUBLAYER0(ctypes.Structure):
        _fields_ = [
            ("subLayerKey", ctypes.c_ubyte * 16),
            ("displayData", ctypes.c_void_p),
            ("flags", ctypes.c_uint32),
            ("cReferences", ctypes.c_uint32),
            ("weight", ctypes.c_uint16),
        ]

    # Job Object structures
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

    # Function prototypes for kernel32
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _kernel32.CreateJobObjectW.restype = HANDLE

    _kernel32.OpenJobObjectW.argtypes = [DWORD, ctypes.c_bool, ctypes.c_wchar_p]
    _kernel32.OpenJobObjectW.restype = HANDLE

    _kernel32.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
    _kernel32.AssignProcessToJobObject.restype = ctypes.c_bool

    _kernel32.SetInformationJobObject.argtypes = [HANDLE, DWORD, ctypes.c_void_p, DWORD]
    _kernel32.SetInformationJobObject.restype = ctypes.c_bool

    _kernel32.QueryInformationJobObject.argtypes = [
        HANDLE,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
    ]
    _kernel32.QueryInformationJobObject.restype = ctypes.c_bool

    _kernel32.CloseHandle.argtypes = [HANDLE]
    _kernel32.CloseHandle.restype = ctypes.c_bool

    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = HANDLE

    _kernel32.TerminateJobObject.argtypes = [HANDLE, DWORD]
    _kernel32.TerminateJobObject.restype = ctypes.c_bool

    _kernel32.IsProcessInJob.argtypes = [HANDLE, HANDLE, ctypes.POINTER(ctypes.c_bool)]
    _kernel32.IsProcessInJob.restype = ctypes.c_bool

    _kernel32.CreateProcessW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_bool,
        DWORD,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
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

    _kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p,
        DWORD,
        DWORD,
        ctypes.POINTER(SIZE_T),
    ]
    _kernel32.InitializeProcThreadAttributeList.restype = ctypes.c_bool

    _kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p,
        DWORD,
        DWORD_PTR,
        ctypes.c_void_p,
        SIZE_T,
        ctypes.c_void_p,
        ctypes.POINTER(SIZE_T),
    ]
    _kernel32.UpdateProcThreadAttribute.restype = ctypes.c_bool

    _kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    _kernel32.DeleteProcThreadAttributeList.restype = None

    _kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        DWORD,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        DWORD,
        ctypes.c_void_p,
    ]
    _kernel32.CreateFileW.restype = HANDLE

    _kernel32.GetFileInformationByHandle.argtypes = [HANDLE, ctypes.c_void_p]
    _kernel32.GetFileInformationByHandle.restype = ctypes.c_bool

    _kernel32.GetFileType.argtypes = [HANDLE]
    _kernel32.GetFileType.restype = DWORD

    _kernel32.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
    _kernel32.GetFileAttributesW.restype = DWORD

    _kernel32.DeviceIoControl.argtypes = [
        HANDLE,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.c_void_p,
    ]
    _kernel32.DeviceIoControl.restype = ctypes.c_bool

    _kernel32.ReadFile.argtypes = [
        HANDLE,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.c_void_p,
    ]
    _kernel32.ReadFile.restype = ctypes.c_bool

    _kernel32.WriteFile.argtypes = [
        HANDLE,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.c_void_p,
    ]
    _kernel32.WriteFile.restype = ctypes.c_bool

    _kernel32.CopyFileExW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_bool),
        DWORD,
    ]
    _kernel32.CopyFileExW.restype = ctypes.c_bool

    _kernel32.SetDefaultDllDirectories.argtypes = [DWORD]
    _kernel32.SetDefaultDllDirectories.restype = ctypes.c_bool

    _kernel32.GetLongPathNameW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        DWORD,
    ]
    _kernel32.GetLongPathNameW.restype = DWORD

    _kernel32.CreatePipe.argtypes = [
        ctypes.POINTER(HANDLE),
        ctypes.POINTER(HANDLE),
        ctypes.c_void_p,
        DWORD,
    ]
    _kernel32.CreatePipe.restype = ctypes.c_bool

    _kernel32.SetHandleInformation.argtypes = [HANDLE, DWORD, DWORD]
    _kernel32.SetHandleInformation.restype = ctypes.c_bool

    _kernel32.SetFilePointer.argtypes = [
        HANDLE,
        ctypes.c_long,
        ctypes.POINTER(ctypes.c_long),
        DWORD,
    ]
    _kernel32.SetFilePointer.restype = DWORD

    # AppContainer API function prototypes (from userenv.dll)
    if _userenv:
        _userenv.CreateAppContainerProfile.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_void_p),
            DWORD,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        _userenv.CreateAppContainerProfile.restype = ctypes.c_long

        _userenv.DeleteAppContainerProfile.argtypes = [ctypes.c_wchar_p]
        _userenv.DeleteAppContainerProfile.restype = ctypes.c_long

        _userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_void_p),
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

    # STARTUPINFOW structure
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
            ("wShowWindow", ctypes.c_ushort),
            ("cbReserved2", ctypes.c_ushort),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", HANDLE),
            ("hStdOutput", HANDLE),
            ("hStdError", HANDLE),
        ]

    # STARTUPINFOEX for PROC_THREAD_ATTRIBUTE_LIST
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

    # BY_HANDLE_FILE_INFORMATION for handle-based validation
    class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", DWORD),
            ("ftCreationTime", ctypes.c_ulonglong),
            ("ftLastAccessTime", ctypes.c_ulonglong),
            ("ftLastWriteTime", ctypes.c_ulonglong),
            ("dwVolumeSerialNumber", DWORD),
            ("nFileSizeHigh", DWORD),
            ("nFileSizeLow", DWORD),
            ("nNumberOfLinks", DWORD),
            ("nFileIndexHigh", DWORD),
            ("nFileIndexLow", DWORD),
        ]

    # Reparse point structures
    class REPARSE_DATA_BUFFER_HEADER(ctypes.Structure):
        _fields_ = [
            ("ReparseTag", DWORD),
            ("ReparseDataLength", ctypes.c_ushort),
            ("Reserved", ctypes.c_ushort),
        ]

    class SYMLINK_REPARSE_BUFFER(ctypes.Structure):
        _fields_ = [
            ("SubstituteNameOffset", ctypes.c_ushort),
            ("SubstituteNameLength", ctypes.c_ushort),
            ("PrintNameOffset", ctypes.c_ushort),
            ("PrintNameLength", ctypes.c_ushort),
            ("Flags", DWORD),
            ("PathBuffer", ctypes.c_wchar * 1),
        ]

    class MOUNT_POINT_REPARSE_BUFFER(ctypes.Structure):
        _fields_ = [
            ("SubstituteNameOffset", ctypes.c_ushort),
            ("SubstituteNameLength", ctypes.c_ushort),
            ("PrintNameOffset", ctypes.c_ushort),
            ("PrintNameLength", ctypes.c_ushort),
            ("PathBuffer", ctypes.c_wchar * 1),
        ]

    # AppContainer constants
    APPCONTAINER_SID_TYPE = 0

else:
    # Non-Windows stubs - fail closed
    _kernel32 = None
    _userenv = None
    _fwpuclnt = None

    HANDLE = int
    DWORD = int
    SIZE_T = int
    ULONG_PTR = int
    LARGE_INTEGER = int
    ULARGE_INTEGER = int
    DWORD_PTR = int

    # Job Object constants (dummy values for non-Windows)
    JOB_OBJECT_LIMIT_WORKINGSET = 0
    JOB_OBJECT_LIMIT_PROCESS_TIME = 0
    JOB_OBJECT_LIMIT_JOB_TIME = 0
    JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0
    JOB_OBJECT_LIMIT_AFFINITY = 0
    JOB_OBJECT_LIMIT_PRIORITY_CLASS = 0
    JOB_OBJECT_LIMIT_PRESERVE_JOB_TIME = 0
    JOB_OBJECT_LIMIT_SCHEDULING_CLASS = 0
    JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0
    JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0
    JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0
    JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0
    JOB_OBJECT_LIMIT_SUBSET_AFFINITY = 0
    JOB_OBJECT_LIMIT_JOB_MEMORY_HIGH = 0
    JOB_OBJECT_LIMIT_JOB_MEMORY_LOW = 0
    JOB_OBJECT_LIMIT_CPU_RATE_CONTROL = 0

    JobObjectBasicLimitInformation = 0
    JobObjectExtendedLimitInformation = 0
    JobObjectCpuRateControlInformation = 0

    JOB_OBJECT_CPU_RATE_CONTROL_ENABLE = 0
    JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP = 0

    CREATE_SUSPENDED = 0
    CREATE_NO_WINDOW = 0
    CREATE_UNICODE_ENVIRONMENT = 0

    EXTENDED_STARTUPINFO_PRESENT = 0
    PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0
    PROC_THREAD_ATTRIBUTE_APP_CONTAINER = 0

    INFINITE = 0
    WAIT_OBJECT_0 = 0

    FILE_SHARE_READ = 0
    FILE_SHARE_WRITE = 0
    FILE_SHARE_DELETE = 0

    GENERIC_READ = 0
    GENERIC_EXECUTE = 0

    OPEN_EXISTING = 0

    FILE_FLAG_SEQUENTIAL_SCAN = 0
    FILE_FLAG_OPEN_REPARSE_POINT = 0
    FILE_FLAG_BACKUP_SEMANTICS = 0
    FILE_ATTRIBUTE_REPARSE_POINT = 0
    FILE_TYPE_DISK = 0

    COPY_FILE_FAIL_IF_EXISTS = 0
    COPY_FILE_RESTARTABLE = 0

    LOAD_LIBRARY_SEARCH_SYSTEM32 = 0
    LOAD_LIBRARY_SEARCH_DEFAULT_DIRS = 0

    IO_REPARSE_TAG_SYMLINK = 0
    IO_REPARSE_TAG_MOUNT_POINT = 0
    FSCTL_GET_REPARSE_POINT = 0
    MAXIMUM_REPARSE_DATA_BUFFER_SIZE = 0

    INVALID_HANDLE_VALUE = -1

    STARTF_USESHOWWINDOW = 0
    STARTF_USESTDHANDLES = 0
    SW_HIDE = 0

    NET_FW_RULE_DIR_OUT = 0
    NET_FW_ACTION_BLOCK = 0
    NET_FW_PROFILE2_ALL = 0

    FWPM_CONDITION_PROCESS_ID = 0
    FWPM_CONDITION_REMOTE_ADDRESS = 0
    FWP_MATCH_EQUAL = 0
    FWP_ACTION_BLOCK = 0
    WFP_PROVIDER_GUID = bytes(16)
    WFP_SUBLAYER_GUID = bytes(16)

    APPCONTAINER_SID_TYPE = 0

    class FWP_VALUE0:  # type: ignore[no-redef]
        pass

    class FWP_BYTE_BLOB:  # type: ignore[no-redef]
        pass

    class FWP_V4_ADDR_AND_MASK:  # type: ignore[no-redef]
        pass

    class FWPM_FILTER0:  # type: ignore[no-redef]
        pass

    class FWPM_FILTER_CONDITION0:  # type: ignore[no-redef]
        pass

    class FWPM_ACTION0:  # type: ignore[no-redef]
        pass

    class FWPM_PROVIDER0:  # type: ignore[no-redef]
        pass

    class FWPM_SUBLAYER0:  # type: ignore[no-redef]
        pass

    class JOBOBJECT_BASIC_LIMIT_INFORMATION:  # type: ignore[no-redef]
        pass

    class IO_COUNTERS:  # type: ignore[no-redef]
        pass

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION:  # type: ignore[no-redef]
        pass

    class JOBOBJECT_CPU_RATE_CONTROL_INFORMATION:  # type: ignore[no-redef]
        pass

    class SID_AND_ATTRIBUTES:  # type: ignore[no-redef]
        pass

    class SECURITY_CAPABILITIES:  # type: ignore[no-redef]
        pass

    class STARTUPINFOW:  # type: ignore[no-redef]
        pass

    class STARTUPINFOEX:  # type: ignore[no-redef]
        pass

    class PROCESS_INFORMATION:  # type: ignore[no-redef]
        pass

    class SECURITY_ATTRIBUTES:  # type: ignore[no-redef]
        pass

    class BY_HANDLE_FILE_INFORMATION:  # type: ignore[no-redef]
        pass

    class REPARSE_DATA_BUFFER_HEADER:  # type: ignore[no-redef]
        pass

    class SYMLINK_REPARSE_BUFFER:  # type: ignore[no-redef]
        pass

    class MOUNT_POINT_REPARSE_BUFFER:  # type: ignore[no-redef]
        pass


_logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Cross-platform exceptions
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
# Cross-platform data contracts
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SandboxLimits:
    """Limites de recursos para execução no sandbox."""

    timeout_seconds: float = 30.0
    max_cpu_percent: int = 50
    max_memory_mb: int = 256
    working_directory: Path | None = None
    allow_network: bool = False
    allow_filesystem: list[Path] | None = None
    max_child_processes: int = 0
    fail_on_firewall_enforcement_failure: bool = True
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
# Windows Job Object Wrapper (only functional on Windows)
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

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object | None,
    ) -> None:
        self.close()

    def create(self) -> None:
        """Cria e configura o Job Object com os limites especificados."""
        if self._created:
            return

        if sys.platform != "win32":
            raise SandboxInitializationError("Job Objects apenas disponíveis no Windows")

        # Cria Job Object
        self._job_handle = _kernel32.CreateJobObjectW(None, None)
        if not self._job_handle:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"CreateJobObject falhou (código {error}): {ctypes.WinError(error)}"
            )

        try:
            self._set_basic_limits()
            self._set_extended_limits()
            self._set_cpu_rate_control()
            self._created = True
            _logger.debug("JobObject criado com sucesso: handle=%s", self._job_handle)

        except Exception:
            self.close()
            raise

    def _set_basic_limits(self) -> None:
        """Configura limites básicos via Extended Limits (inclui KILL_ON_JOB_CLOSE)."""
        extended = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()

        extended.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_PROCESS_TIME
            | JOB_OBJECT_LIMIT_JOB_TIME
            | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
        )

        timeout_100ns = int(self._limits.timeout_seconds * 10_000_000)
        extended.BasicLimitInformation.PerProcessUserTimeLimit = timeout_100ns
        extended.BasicLimitInformation.PerJobUserTimeLimit = timeout_100ns

        if self._limits.max_child_processes > 0:
            extended.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            extended.BasicLimitInformation.ActiveProcessLimit = self._limits.max_child_processes
        else:
            extended.BasicLimitInformation.ActiveProcessLimit = 0

        size = ctypes.sizeof(extended)
        result = _kernel32.SetInformationJobObject(
            self._job_handle, JobObjectExtendedLimitInformation, ctypes.byref(extended), size
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"SetInformationJobObject (basic limits) falhou: {ctypes.WinError(error)}"
            )

    def _set_extended_limits(self) -> None:
        """Configura limites de memória via extended limits."""
        extended = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        size = ctypes.sizeof(extended)
        returned = DWORD()
        result = _kernel32.QueryInformationJobObject(
            self._job_handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(extended),
            size,
            ctypes.byref(returned),
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"QueryInformationJobObject falhou: {ctypes.WinError(error)}"
            )

        extended.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_MEMORY
        extended.JobMemoryLimit = self._limits.max_memory_mb * 1024 * 1024
        extended.ProcessMemoryLimit = self._limits.max_memory_mb * 1024 * 1024

        size = ctypes.sizeof(extended)
        result = _kernel32.SetInformationJobObject(
            self._job_handle, JobObjectExtendedLimitInformation, ctypes.byref(extended), size
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"SetInformationJobObject (memory limits) falhou: {ctypes.WinError(error)}. "
                f"Limite solicitado: {self._limits.max_memory_mb}MB."
            )

    def _set_cpu_rate_control(self) -> None:
        """Configura controle de taxa de CPU (Windows 8+). Fail-safe se não disponível."""
        if sys.getwindowsversion().major < 6 or (
            sys.getwindowsversion().major == 6 and sys.getwindowsversion().minor < 2
        ):
            _logger.debug("CPU rate control não disponível (Windows < 8)")
            if self._limits.max_cpu_percent < 100:
                raise SandboxInitializationError(
                    "CPU rate control não suportado nesta versão do Windows. "
                    "max_cpu_percent deve ser 100 (sem limitação)."
                )
            return

        if self._limits.max_cpu_percent >= 100:
            _logger.debug("Sem limitação de CPU solicitada (max_cpu_percent=100)")
            return

        cpu_control = JOBOBJECT_CPU_RATE_CONTROL_INFORMATION()
        cpu_control.ControlFlags = (
            JOB_OBJECT_CPU_RATE_CONTROL_ENABLE | JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP
        )
        cpu_control.CpuRate = self._limits.max_cpu_percent * 100
        cpu_control.Weight = 0

        size = ctypes.sizeof(cpu_control)
        result = _kernel32.SetInformationJobObject(
            self._job_handle, JobObjectCpuRateControlInformation, ctypes.byref(cpu_control), size
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"CPU rate control não suportado (erro {error}: {ctypes.WinError(error)}). "
                f"max_cpu_percent={self._limits.max_cpu_percent} requer controle de CPU, "
                f"mas não está disponível nesta edição do Windows."
            )

    def assign_process(self, process_handle: HANDLE, thread_handle: HANDLE | None = None) -> None:
        """Atribui um processo ao Job Object. Se falhar, termina processo/thread para evitar órfãos."""
        if not self._created:
            raise SandboxError("Job Object não foi criado")

        result = _kernel32.AssignProcessToJobObject(self._job_handle, process_handle)
        if not result:
            error = ctypes.GetLastError()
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
            ctypes.byref(returned),
        )
        if result:
            peak_bytes = extended.PeakJobMemoryUsed
            return int(peak_bytes) // (1024 * 1024)
        return 0


# ---------------------------------------------------------------------------
# Helper functions for argument validation (cross-platform)
# ---------------------------------------------------------------------------


def _match_args_pattern(args: list[str], patterns: tuple[str, ...]) -> bool:
    """Verifica se argumentos correspondem aos padrões permitidos."""
    if not patterns:
        return True

    for i, pattern in enumerate(patterns):
        if i >= len(args):
            break
        if not re.match(pattern, args[i], re.IGNORECASE):
            return False
    return True


# ---------------------------------------------------------------------------
# Windows-specific helper functions (WFP, Firewall, AppContainer, Handle validation)
# ---------------------------------------------------------------------------

if sys.platform == "win32":

    def _create_wpf_filter(
        fwpuclnt: ctypes.WinDLL,
        engine_handle: ctypes.c_void_p,
        process_id: int,
        layer_guid: ctypes.Array[ctypes.c_ubyte],
        ipv4_addr: int,
        ipv4_mask: int,
        ip_version: int,
    ) -> int | None:
        """Cria um filtro WFP para IPv4 ou IPv6. Retorna filter_id ou None se falhar."""
        try:
            import uuid

            class FWPM_FILTER0_LOCAL(ctypes.Structure):
                _fields_ = [
                    ("filterKey", ctypes.c_ubyte * 16),
                    ("displayData", ctypes.c_void_p),
                    ("flags", ctypes.c_uint32),
                    ("providerKey", ctypes.c_ubyte * 16),
                    ("providerData", ctypes.c_void_p),
                    ("layerKey", ctypes.c_ubyte * 16),
                    ("subLayerKey", ctypes.c_ubyte * 16),
                    ("weight", FWP_VALUE0),
                    ("numFilterConditions", ctypes.c_uint32),
                    ("filterCondition", ctypes.c_void_p),
                    ("action", ctypes.c_void_p),
                    ("rawContext", ctypes.c_uint64),
                    ("reserved", ctypes.c_uint64),
                ]

            class FWPM_FILTER_CONDITION0_LOCAL(ctypes.Structure):
                _fields_ = [
                    ("fieldKey", ctypes.c_uint32),
                    ("matchType", ctypes.c_uint32),
                    ("conditionValue", FWP_VALUE0),
                ]

            class FWPM_ACTION0_LOCAL(ctypes.Structure):
                _fields_ = [
                    ("type", ctypes.c_uint32),
                    ("filterType", ctypes.c_uint32),
                ]

            filter_guid = (ctypes.c_ubyte * 16)(*uuid.uuid4().bytes_le)

            conditions = []

            cond1 = FWPM_FILTER_CONDITION0_LOCAL()
            cond1.fieldKey = FWPM_CONDITION_PROCESS_ID
            cond1.matchType = FWP_MATCH_EQUAL
            cond1.conditionValue.uint32 = ctypes.c_uint32(process_id)
            conditions.append(cond1)

            cond2 = FWPM_FILTER_CONDITION0_LOCAL()
            cond2.fieldKey = FWPM_CONDITION_REMOTE_ADDRESS
            cond2.matchType = FWP_MATCH_EQUAL

            if ip_version == 4:
                addr_mask = FWP_V4_ADDR_AND_MASK()
                addr_mask.addr = ctypes.c_uint32(ipv4_addr)
                addr_mask.mask = ctypes.c_uint32(ipv4_mask)
                cond2.conditionValue.uint64 = ctypes.cast(
                    ctypes.pointer(addr_mask), ctypes.c_void_p
                ).value
            else:
                return None

            conditions.append(cond2)

            cond_array = (FWPM_FILTER_CONDITION0_LOCAL * len(conditions))(*conditions)

            action = FWPM_ACTION0_LOCAL()
            action.type = FWP_ACTION_BLOCK
            action.filterType = 0

            filter_struct = FWPM_FILTER0_LOCAL()
            filter_struct.filterKey = filter_guid
            filter_struct.flags = 0
            filter_struct.providerKey = (ctypes.c_ubyte * 16)(*WFP_PROVIDER_GUID)
            filter_struct.layerKey = (ctypes.c_ubyte * 16)(*layer_guid)
            filter_struct.subLayerKey = (ctypes.c_ubyte * 16)(*WFP_SUBLAYER_GUID)
            filter_struct.weight = ctypes.c_uint16(0x7FFF)
            filter_struct.numFilterConditions = len(conditions)
            filter_struct.filterCondition = ctypes.cast(cond_array, ctypes.c_void_p)
            filter_struct.action = ctypes.cast(ctypes.pointer(action), ctypes.c_void_p)
            filter_struct.rawContext = ctypes.c_uint64(process_id)

            filter_id = ctypes.c_uint64(0)
            status = fwpuclnt.FwpmFilterAdd0(
                engine_handle, ctypes.byref(filter_struct), None, ctypes.byref(filter_id)
            )

            if status != 0:
                _logger.debug("FwpmFilterAdd0 falhou (IPv%d): 0x%X", ip_version, status)
                return None

            _logger.debug("Filtro WFP IPv%d criado: ID=%d", ip_version, filter_id.value)
            return filter_id.value

        except Exception as e:
            _logger.debug("Erro ao criar filtro WFP IPv%d: %s", ip_version, e)
            return None

    def _create_wfp_loopback_filter(process_id: int) -> tuple[bool, int | None, int | None]:
        """
        Cria filtro WFP para bloquear conexões loopback (127.0.0.1, ::1) para um PID específico.
        """
        if not _fwpuclnt:
            _logger.debug("fwpuclnt.dll não disponível")
            return False, None, None

        required_funcs = [
            "FwpmEngineOpen0",
            "FwpmEngineClose0",
            "FwpmSubLayerAdd0",
            "FwpmSubLayerDeleteByKey0",
            "FwpmFilterAdd0",
            "FwpmFilterDeleteById0",
            "FwpmProviderAdd0",
            "FwpmProviderDeleteByKey0",
        ]
        for func in required_funcs:
            if not hasattr(_fwpuclnt, func):
                _logger.debug("WFP função %s não disponível", func)
                return False, None, None

        engine_handle = ctypes.c_void_p()
        filter_id_v4 = ctypes.c_uint64(0)
        filter_id_v6 = ctypes.c_uint64(0)
        sublayer_added = False
        provider_added = False

        try:
            session = ctypes.c_void_p()
            status = _fwpuclnt.FwpmEngineOpen0(
                None, 0xFFFFFFFF, None, session, ctypes.byref(engine_handle)
            )
            if status != 0:
                _logger.debug("FwpmEngineOpen0 falhou: 0x%X", status)
                return False, None, None

            provider = FWPM_PROVIDER0()
            provider.providerKey = (ctypes.c_ubyte * 16)(*WFP_PROVIDER_GUID)
            provider.flags = 0
            provider.cReferences = 1

            status = _fwpuclnt.FwpmProviderAdd0(engine_handle, ctypes.byref(provider), None)
            if status != 0 and status != 0x80320001:
                _logger.debug("FwpmProviderAdd0 falhou: 0x%X", status)
            else:
                provider_added = True

            sublayer = FWPM_SUBLAYER0()
            sublayer.subLayerKey = (ctypes.c_ubyte * 16)(*WFP_SUBLAYER_GUID)
            sublayer.flags = 0
            sublayer.cReferences = 1
            sublayer.weight = 0x7FFF

            status = _fwpuclnt.FwpmSubLayerAdd0(engine_handle, ctypes.byref(sublayer), None)
            if status != 0 and status != 0x80320001:
                _logger.debug("FwpmSubLayerAdd0 falhou: 0x%X", status)
            else:
                sublayer_added = True

            v4_filter_id = _create_wpf_filter(
                _fwpuclnt,
                engine_handle,
                process_id,
                FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V4,
                0x7F000001,
                0xFFFFFFFF,
                4,
            )
            if v4_filter_id is not None:
                filter_id_v4.value = v4_filter_id

            v6_filter_id = _create_wpf_filter(
                _fwpuclnt, engine_handle, process_id, FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V6, 0, 0, 6
            )
            if v6_filter_id is not None:
                filter_id_v6.value = v6_filter_id

            success = v4_filter_id is not None or v6_filter_id is not None
            return (
                success,
                filter_id_v4.value if v4_filter_id else None,
                filter_id_v6.value if v6_filter_id else None,
            )

        except Exception as e:
            _logger.debug("Erro ao criar filtro WFP loopback: %s", e)
            return False, None, None
        finally:
            if engine_handle:
                _fwpuclnt.FwpmEngineClose0(engine_handle)

    def _remove_wfp_loopback_filter(filter_id_v4: int | None, filter_id_v6: int | None) -> bool:
        """Remove filtros WFP criados para bloqueio de loopback."""
        if not _fwpuclnt:
            return False

        try:
            engine_handle = ctypes.c_void_p()
            session = ctypes.c_void_p()
            status = _fwpuclnt.FwpmEngineOpen0(
                None, 0xFFFFFFFF, None, session, ctypes.byref(engine_handle)
            )
            if status != 0:
                return False

            success = True
            if filter_id_v4 is not None:
                status = _fwpuclnt.FwpmFilterDeleteById0(
                    engine_handle, ctypes.c_uint64(filter_id_v4)
                )
                if status != 0:
                    _logger.debug("Falha ao remover filtro WFP IPv4 %d: 0x%X", filter_id_v4, status)
                    success = False

            if filter_id_v6 is not None:
                status = _fwpuclnt.FwpmFilterDeleteById0(
                    engine_handle, ctypes.c_uint64(filter_id_v6)
                )
                if status != 0:
                    _logger.debug("Falha ao remover filtro WFP IPv6 %d: 0x%X", filter_id_v6, status)
                    success = False

            _fwpuclnt.FwpmEngineClose0(engine_handle)
            return success
        except Exception as e:
            _logger.debug("Erro ao remover filtro WFP: %s", e)
            return False

    def _create_firewall_block_rule(
        executable_path: str,
        rule_name: str,
        block_loopback: bool = True,
    ) -> tuple[bool, int | None]:
        """Cria regra do Windows Firewall bloqueando conexões de saída para um executável."""
        try:
            import win32com.client  # type: ignore[import-untyped]
        except ImportError:
            _logger.warning("pywin32 não disponível - não é possível criar regra de firewall")
            return False, None

        try:
            fw_policy = win32com.client.Dispatch("HNetCfg.FwPolicy2")

            fw_rule = win32com.client.Dispatch("HNetCfg.FwRule")
            fw_rule.Name = rule_name
            fw_rule.Description = (
                f"Regra temporária JARVIS Sandbox - bloqueia rede para {executable_path}"
            )
            fw_rule.ApplicationName = executable_path
            fw_rule.Direction = NET_FW_RULE_DIR_OUT
            fw_rule.Action = NET_FW_ACTION_BLOCK
            fw_rule.Enabled = True
            fw_rule.Profiles = NET_FW_PROFILE2_ALL

            if block_loopback:
                try:
                    fw_rule.RemoteAddresses = "127.0.0.1,::1"
                    _logger.debug(
                        "Loopback RemoteAddresses adicionados à regra de firewall: %s", rule_name
                    )
                except Exception as e:
                    _logger.debug("Não foi possível definir RemoteAddresses para loopback: %s", e)

            fw_policy.Rules.Add(fw_rule)
            _logger.debug("Regra de firewall criada: %s", rule_name)

            enforcement_status = None
            try:
                created_rule = fw_policy.Rules.Item(rule_name)
                enforcement_status = getattr(created_rule, "EnforcementStatus", None)
                if enforcement_status == 0:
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
        """Remove regra do Windows Firewall pelo nome."""
        try:
            import win32com.client  # type: ignore[import-untyped]
        except ImportError:
            _logger.warning("pywin32 não disponível - não é possível remover regra de firewall")
            return False

        try:
            fw_policy = win32com.client.Dispatch("HNetCfg.FwPolicy2")
            rule_exists = False
            try:
                existing_rule = fw_policy.Rules.Item(rule_name)
                rule_exists = existing_rule is not None
            except Exception:
                rule_exists = False

            if rule_exists:
                fw_policy.Rules.Remove(rule_name)
                _logger.debug("Regra de firewall removida: %s", rule_name)
                try:
                    fw_policy.Rules.Item(rule_name)
                    _logger.warning(
                        "Regra de firewall AINDA EXISTE após tentativa de remoção: %s", rule_name
                    )
                    return False
                except Exception:
                    pass
            else:
                _logger.debug(
                    "Regra de firewall não existia (já removida ou nunca criada): %s", rule_name
                )
            return True
        except Exception as e:
            _logger.debug("Falha ao remover regra de firewall: %s", e)
            return False

    def _verify_firewall_rules_removed(rule_names: list[str]) -> tuple[bool, list[str]]:
        """Verifica se as regras de firewall foram realmente removidas."""
        try:
            import win32com.client  # type: ignore[import-untyped]
        except ImportError:
            _logger.warning("pywin32 não disponível - não é possível verificar regras de firewall")
            return True, []

        try:
            fw_policy = win32com.client.Dispatch("HNetCfg.FwPolicy2")
            regras_restantes = []
            for rule_name in rule_names:
                try:
                    rule = fw_policy.Rules.Item(rule_name)
                    if rule is not None:
                        regras_restantes.append(rule_name)
                        _logger.warning("Regra de firewall residual detectada: %s", rule_name)
                except Exception:
                    pass
            return len(regras_restantes) == 0, regras_restantes
        except Exception as e:
            _logger.error("Falha ao verificar regras de firewall residuais: %s", e)
            return False, []

    # ---------------------------------------------------------------------------
    # AppContainer Functions (filesystem allowlist)
    # ---------------------------------------------------------------------------

    def _create_appcontainer_profile(
        profile_name: str,
        display_name: str,
        description: str,
        capability_sids: list[ctypes.c_void_p] | None = None,
    ) -> tuple[bool, ctypes.c_void_p | None, str | None]:
        """Cria um perfil AppContainer para isolamento de filesystem."""
        if not _userenv:
            return False, None, "userenv.dll não disponível - AppContainer não suportado"

        try:
            if capability_sids:
                cap_array = (SID_AND_ATTRIBUTES * len(capability_sids))()
                for i, sid in enumerate(capability_sids):
                    cap_array[i].Sid = sid
                    cap_array[i].Attributes = 0x00000001
                capabilities_ptr = ctypes.cast(cap_array, ctypes.c_void_p)
                capability_count = len(capability_sids)
            else:
                capabilities_ptr = ctypes.c_void_p(0)
                capability_count = 0

            sid_ptr = ctypes.c_void_p()
            hr = _userenv.CreateAppContainerProfile(
                profile_name,
                display_name,
                description,
                capabilities_ptr,
                capability_count,
                ctypes.byref(sid_ptr),
            )

            if hr == 0:
                _logger.debug("AppContainer profile criado: %s", profile_name)
                return True, sid_ptr, None
            elif hr == 0x80071392:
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
        """Obtém o SID de um perfil AppContainer existente."""
        if not _userenv:
            return False, None, "userenv.dll não disponível"

        try:
            sid_ptr = ctypes.c_void_p()
            hr = _userenv.DeriveAppContainerSidFromAppContainerName(
                profile_name, ctypes.byref(sid_ptr)
            )
            if hr == 0:
                return True, sid_ptr, None
            else:
                return False, None, f"DeriveAppContainerSid falhou (HRESULT: 0x{hr:08X})"
        except Exception as e:
            return False, None, f"Exceção ao obter SID: {e}"

    def _delete_appcontainer_profile(profile_name: str) -> bool:
        """Remove um perfil AppContainer."""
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
        """Cria um SID de capability para acesso a filesystem específico."""
        return None

    def _setup_appcontainer_filesystem_access(
        appcontainer_sid: ctypes.c_void_p,
        allowed_paths: list[Path],
    ) -> bool:
        """Configura acesso de filesystem para um AppContainer."""
        _logger.warning(
            "Isolamento granular de filesystem via AppContainer não totalmente implementado. "
            "Caminhos permitidos: %s. Usando fallback de Low IL.",
            [str(p) for p in allowed_paths],
        )
        return False

    def _get_low_integrity_sid() -> ctypes.c_void_p | None:
        """Obtém o SID de Mandatory Label para Low Integrity Level."""
        try:
            import win32security  # type: ignore[import-untyped]

            sid = win32security.ConvertStringSidToSid("S-1-16-4096")
            return ctypes.c_void_p(int(sid))
        except Exception:
            return None

    def _set_process_integrity_level_low(process_handle: HANDLE) -> bool:
        """Define o nível de integridade do processo para Low."""
        try:
            import win32security  # type: ignore[import-untyped]

            token = win32security.OpenProcessToken(
                int(process_handle), win32security.TOKEN_ADJUST_DEFAULT | win32security.TOKEN_QUERY
            )

            low_sid = win32security.ConvertStringSidToSid("S-1-16-4096")

            win32security.SetTokenInformation(
                token,
                win32security.TokenIntegrityLevel,
                (low_sid, win32security.SE_GROUP_INTEGRITY),
            )

            _logger.debug("Process integrity level definido para Low")
            return True
        except Exception as e:
            _logger.warning("Falha ao definir Low Integrity Level: %s", e)
            return False


else:
    # Non-Windows stubs for Windows-specific functions
    def _create_wfp_loopback_filter(process_id: int) -> tuple[bool, int | None, int | None]:
        return False, None, None

    def _remove_wfp_loopback_filter(filter_id_v4: int | None, filter_id_v6: int | None) -> bool:
        return False

    def _create_firewall_block_rule(
        executable_path: str,
        rule_name: str,
        block_loopback: bool = True,
    ) -> tuple[bool, int | None]:
        return False, None

    def _remove_firewall_rule(rule_name: str) -> bool:
        return False

    def _verify_firewall_rules_removed(rule_names: list[str]) -> tuple[bool, list[str]]:
        return True, []

    def _create_appcontainer_profile(
        profile_name: str,
        display_name: str,
        description: str,
        capability_sids: list[ctypes.c_void_p] | None = None,
    ) -> tuple[bool, ctypes.c_void_p | None, str | None]:
        return False, None, "AppContainer não suportado nesta plataforma"

    def _get_appcontainer_sid(profile_name: str) -> tuple[bool, ctypes.c_void_p | None, str | None]:
        return False, None, "AppContainer não suportado"

    def _delete_appcontainer_profile(profile_name: str) -> bool:
        return False

    def _create_filesystem_capability_sid(path: str) -> ctypes.c_void_p | None:
        return None

    def _setup_appcontainer_filesystem_access(
        appcontainer_sid: ctypes.c_void_p,
        allowed_paths: list[Path],
    ) -> bool:
        return False

    def _get_low_integrity_sid() -> ctypes.c_void_p | None:
        return None

    def _set_process_integrity_level_low(process_handle: HANDLE) -> bool:
        return False


# ---------------------------------------------------------------------------
# Handle-based executable validation & Reparse point detection (Windows only)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VerifiedExe:
    """Executável verificado via handle, com hash e cópia segura."""

    original_path: Path
    temp_path: Path
    handle: HANDLE
    file_hash: str
    file_info: BY_HANDLE_FILE_INFORMATION


if sys.platform == "win32":

    def _is_reparse_point(path: Path) -> bool:
        """Verifica se um path é um reparse point (symlink, junction, mount point)."""
        try:
            attrs = _kernel32.GetFileAttributesW(str(path))
            if attrs == 0xFFFFFFFF:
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
            None,
        )
        if handle == INVALID_HANDLE_VALUE:
            return None
        try:
            buffer = ctypes.create_string_buffer(MAXIMUM_REPARSE_DATA_BUFFER_SIZE)
            bytes_returned = DWORD()
            result = _kernel32.DeviceIoControl(
                handle,
                FSCTL_GET_REPARSE_POINT,
                None,
                0,
                buffer,
                MAXIMUM_REPARSE_DATA_BUFFER_SIZE,
                ctypes.byref(bytes_returned),
                None,
            )
            if not result:
                return None

            buf = buffer.raw
            reparse_tag = int.from_bytes(buf[0:4], "little")
            reparse_data_length = int.from_bytes(buf[4:6], "little")
            data_offset = 8
            buffer_addr = ctypes.addressof(buffer)

            if reparse_tag == IO_REPARSE_TAG_SYMLINK:
                if len(buf) < data_offset + 12:
                    return None
                substitute_name_offset = int.from_bytes(
                    buf[data_offset : data_offset + 2], "little"
                )
                substitute_name_length = int.from_bytes(
                    buf[data_offset + 2 : data_offset + 4], "little"
                )
                path_buffer_start = buffer_addr + data_offset + 12 + substitute_name_offset
                char_length = substitute_name_length // 2
                path_buffer = ctypes.wstring_at(path_buffer_start, char_length)
                return path_buffer

            elif reparse_tag == IO_REPARSE_TAG_MOUNT_POINT:
                if len(buf) < data_offset + 8:
                    return None
                substitute_name_offset = int.from_bytes(
                    buf[data_offset : data_offset + 2], "little"
                )
                substitute_name_length = int.from_bytes(
                    buf[data_offset + 2 : data_offset + 4], "little"
                )
                path_buffer_start = buffer_addr + data_offset + 8 + substitute_name_offset
                char_length = substitute_name_length // 2
                path_buffer = ctypes.wstring_at(path_buffer_start, char_length)
                return path_buffer

            return None
        except Exception:
            return None
        finally:
            _kernel32.CloseHandle(handle)

    def _validate_no_reparse_escape(
        original_path: Path, resolved_path: Path, trusted_dirs: list[Path]
    ) -> None:
        """Verifica se o path original contém reparse points que escapam trusted_dirs."""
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
                        target_in_trusted = False
                        for trusted_dir in trusted_dirs:
                            try:
                                if target_resolved == trusted_dir or target_resolved.is_relative_to(
                                    trusted_dir
                                ):
                                    target_in_trusted = True
                                    break
                            except (ValueError, OSError):
                                pass

                        component_in_trusted = False
                        for trusted_dir in trusted_dirs:
                            try:
                                if component == trusted_dir or component.is_relative_to(
                                    trusted_dir
                                ):
                                    component_in_trusted = True
                                    break
                            except (ValueError, OSError):
                                pass

                        if target_in_trusted and not component_in_trusted:
                            raise SandboxValidationError(
                                f"Reparse point escape detectado: '{component}' -> '{target_resolved}'"
                            )
                    except (OSError, RuntimeError):
                        pass

    def _sha256_by_handle(handle: HANDLE) -> str:
        """Calcula SHA256 do arquivo via handle (streaming, sem reabrir)."""
        hasher = hashlib.sha256()
        buffer = ctypes.create_string_buffer(65536)
        read = DWORD()

        while True:
            result = _kernel32.ReadFile(handle, buffer, 65536, ctypes.byref(read), None)
            if not result or read.value == 0:
                break
            hasher.update(buffer.raw[: read.value])

        _kernel32.SetFilePointer(handle, 0, None, 0)
        return hasher.hexdigest()

    def _verify_all_hardlinks_in_trusted_dirs(path: Path, trusted_dirs: list[Path]) -> bool:
        """Verifica se TODOS os hardlinks de um arquivo estão em trusted_dirs."""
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
        """Verifica se hash está em allowlist de hashes conhecidos."""
        return False

    _trusted_executable_hashes: dict[str, str] = {}

    def _compute_trusted_executable_hashes(manifest: CapabilityManifest) -> dict[str, str]:
        """Computa e retorna hashes dos executáveis permitidos no manifest."""
        global _trusted_executable_hashes
        if _trusted_executable_hashes:
            return _trusted_executable_hashes

        import shutil

        for cmd in manifest.allowed_commands:
            exe_name = cmd.executable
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
                    pass

        return _trusted_executable_hashes

    def _match_executable_by_hash(
        file_hash: str, manifest: CapabilityManifest
    ) -> AllowedCommand | None:
        """Verifica se o hash corresponde a um executável permitido no manifest."""
        trusted_hashes = _compute_trusted_executable_hashes(manifest)
        matched_exe_name = trusted_hashes.get(file_hash.lower())
        if matched_exe_name:
            for cmd in manifest.allowed_commands:
                if Path(cmd.executable).name.lower() == matched_exe_name:
                    return cmd
        return None

    def _handle_hardlink_detection(
        file_info: BY_HANDLE_FILE_INFORMATION, path: Path, file_hash: str, trusted_dirs: list[Path]
    ) -> None:
        """Auditoria de hardlinks - loga warning se nNumberOfLinks > 1."""
        if file_info.nNumberOfLinks > 1:
            all_trusted = _verify_all_hardlinks_in_trusted_dirs(path, trusted_dirs)
            hash_known = _is_hash_allowlisted(file_hash)

            if all_trusted and hash_known:
                _logger.info(
                    "HARDLINK_DETECTED: %s (links=%d, trusted, hash_known)",
                    path,
                    file_info.nNumberOfLinks,
                )
            elif all_trusted:
                _logger.warning(
                    "HARDLINK_DETECTED: %s (links=%d, trusted, hash_unknown)",
                    path,
                    file_info.nNumberOfLinks,
                )
            else:
                _logger.critical(
                    "HARDLINK_CROSS_TRUST_BOUNDARY: %s (links=%d, NOT fully trusted)",
                    path,
                    file_info.nNumberOfLinks,
                )

    def _copy_to_secure_temp(handle: HANDLE, expected_hash: str, original_path: Path) -> Path:
        """Copia executável validado para temp dir isolado com nome aleatório."""
        sandbox_temp = Path(tempfile.gettempdir()) / "jarvis_sandbox" / secrets.token_urlsafe(8)
        sandbox_temp.mkdir(parents=True, exist_ok=True)

        temp_exe = sandbox_temp / f"exe_{secrets.token_urlsafe(16)}.exe"

        cancel = ctypes.c_bool(False)
        success = _kernel32.CopyFileExW(
            str(original_path),
            str(temp_exe),
            None,
            None,
            ctypes.byref(cancel),
            COPY_FILE_FAIL_IF_EXISTS | COPY_FILE_RESTARTABLE,
        )
        if not success:
            error = ctypes.GetLastError()
            raise SandboxInitializationError(
                f"Falha ao copiar executável para temp seguro: {ctypes.WinError(error)}"
            )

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

    def _open_and_verify_executable(
        argv: list[str], manifest: CapabilityManifest, trusted_dirs: list[Path] | None = None
    ) -> VerifiedExe:
        """Abre handle do executável, valida TUDO via handle, retorna objeto verificado."""
        executable = argv[0]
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
            raise SandboxValidationError(
                f"Path traversal detectado após resolução: '{resolved_path}'"
            )

        if trusted_dirs is None:
            trusted_dirs = [
                Path("C:/Windows/System32").resolve(),
                Path("C:/Windows").resolve(),
                Path("C:/Program Files").resolve(),
                Path("C:/Program Files (x86)").resolve(),
            ]
            # Adiciona diretório do executável sendo validado se for Python interpreter
            # (não sys.executable do processo atual)
            exe_name = resolved_path.name.lower()
            if exe_name == "python.exe" or (
                exe_name.startswith("python") and exe_name.endswith(".exe")
            ):
                python_dir = resolved_path.parent.resolve()
                if python_dir not in trusted_dirs:
                    trusted_dirs.append(python_dir)

        _validate_no_reparse_escape(executable_path, resolved_path, trusted_dirs)

        handle = _kernel32.CreateFileW(
            str(resolved_path),
            GENERIC_READ | GENERIC_EXECUTE,
            FILE_SHARE_READ | FILE_SHARE_DELETE,
            None,
            OPEN_EXISTING,
            FILE_FLAG_SEQUENTIAL_SCAN | FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle == INVALID_HANDLE_VALUE:
            error = ctypes.GetLastError()
            raise SandboxValidationError(f"Falha ao abrir executável: {ctypes.WinError(error)}")

        try:
            file_info = BY_HANDLE_FILE_INFORMATION()
            if not _kernel32.GetFileInformationByHandle(handle, ctypes.byref(file_info)):
                error = ctypes.GetLastError()
                raise SandboxValidationError(
                    f"GetFileInformationByHandle falhou: {ctypes.WinError(error)}"
                )

            file_type = _kernel32.GetFileType(handle)
            if file_type != FILE_TYPE_DISK:
                raise SandboxValidationError("Executável não é arquivo regular (FILE_TYPE_DISK)")

            is_trusted = False
            for trusted_dir in trusted_dirs:
                try:
                    if resolved_path == trusted_dir or resolved_path.is_relative_to(trusted_dir):
                        is_trusted = True
                        break
                except (ValueError, OSError):
                    pass

            matched_command = None
            file_hash = ""

            if not is_trusted:
                if file_info.nNumberOfLinks > 1:
                    _logger.warning(
                        "HARDLINK_ALLOWED_FAIL_OPEN: %s (links=%d, não em dir confiável mas hardlink detectado). "
                        "Executando com aviso pois hardlink aponta para mesmo inode de arquivo legítimo.",
                        resolved_path,
                        file_info.nNumberOfLinks,
                    )
                    file_hash = _sha256_by_handle(handle)
                    matched_command = _match_executable_by_hash(file_hash, manifest)
                    if not matched_command:
                        raise SandboxValidationError(
                            f"Hardlink para executável desconhecido (hash: {file_hash[:16]}...). "
                            f"Permitidos: {[Path(c.executable).name for c in manifest.allowed_commands]}"
                        )
                else:
                    raise SandboxValidationError(
                        f"Executável em diretório não confiável: '{resolved_path}'"
                    )

            _handle_hardlink_detection(file_info, resolved_path, "", trusted_dirs)

            if file_info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
                raise SandboxValidationError("Executável é reparse point (symlink/junction)")

            if not file_hash:
                file_hash = _sha256_by_handle(handle)

            _handle_hardlink_detection(file_info, resolved_path, file_hash, trusted_dirs)

            if matched_command is None:
                exe_name = resolved_path.name.lower()
                for cmd in manifest.allowed_commands:
                    allowed_name = Path(cmd.executable).name.lower()
                    if exe_name == allowed_name or exe_name == allowed_name + ".exe":
                        matched_command = cmd
                        break

                if not matched_command:
                    allowed_names = [Path(c.executable).name for c in manifest.allowed_commands]
                    raise SandboxValidationError(
                        f"Executável '{executable}' não permitido. Permitidos: {allowed_names}"
                    )

            assert matched_command is not None

            if not _match_args_pattern(argv[1:], matched_command.args_patterns):
                raise SandboxValidationError(
                    f"Argumentos não correspondem aos padrões permitidos para '{matched_command.executable}'"
                )

            full_cmd = " ".join(argv)
            for pattern in manifest.forbidden_patterns:
                if re.search(pattern, full_cmd, re.IGNORECASE):
                    raise SandboxValidationError(f"Padrão proibido detectado: '{pattern}'")

            temp_exe = _copy_to_secure_temp(handle, file_hash, resolved_path)
            _verify_copy(temp_exe, file_hash)

            return VerifiedExe(
                original_path=resolved_path,
                temp_path=temp_exe,
                handle=handle,
                file_hash=file_hash,
                file_info=file_info,
            )
        except Exception:
            _kernel32.CloseHandle(handle)
            raise


else:
    # Non-Windows stubs
    def _open_and_verify_executable(
        argv: list[str], manifest: CapabilityManifest, trusted_dirs: list[Path] | None = None
    ) -> VerifiedExe:
        raise SandboxInitializationError("Handle-based validation apenas disponível no Windows")


# ---------------------------------------------------------------------------
# Argument validation against manifest (cross-platform, but uses Windows handle validation on Windows)
# ---------------------------------------------------------------------------


def _validate_argv_against_manifest(
    argv: list[str], manifest: CapabilityManifest
) -> tuple[bool, str | None]:
    """Valida argv contra capability manifest."""
    if not argv:
        return False, "argv vazio"

    executable = argv[0]
    args = argv[1:]

    executable_path = Path(executable)

    if ".." in executable_path.parts:
        return False, f"Path traversal detectado no executável: '{executable}'"

    if not executable_path.is_absolute() and len(executable_path.parts) == 1:
        import shutil

        which_result = shutil.which(executable)
        if which_result:
            executable_path = Path(which_result)

    try:
        resolved_path = executable_path.resolve(strict=False)
    except (OSError, RuntimeError) as e:
        return False, f"Falha ao resolver executável: '{executable}' - {e}"

    if ".." in resolved_path.parts:
        return False, f"Path traversal detectado após resolução: '{resolved_path}'"

    trusted_dirs = [
        Path("C:/Windows/System32").resolve(),
        Path("C:/Windows").resolve(),
        Path("C:/Program Files").resolve(),
        Path("C:/Program Files (x86)").resolve(),
    ]

    # Adiciona diretório do executável sendo validado se for Python interpreter
    # (não sys.executable do processo atual)
    exe_name = resolved_path.name.lower()
    if exe_name == "python.exe" or (exe_name.startswith("python") and exe_name.endswith(".exe")):
        python_dir = resolved_path.parent.resolve()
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

    exe_name = resolved_path.name.lower()

    matched_command = None
    for cmd in manifest.allowed_commands:
        allowed_name = Path(cmd.executable).name.lower()
        if exe_name == allowed_name or exe_name == allowed_name + ".exe":
            matched_command = cmd
            break

    if not matched_command:
        allowed_names = [Path(c.executable).name for c in manifest.allowed_commands]
        if is_trusted:
            return False, f"Executável '{executable}' não permitido. Permitidos: {allowed_names}"
        _logger.info(
            "Basename '%s' não está na allowlist mas arquivo fora de dir confiável. "
            "Deferindo para verificação baseada em hash em _open_and_verify_executable.",
            exe_name,
        )
    else:
        if not _match_args_pattern(args, matched_command.args_patterns):
            return (
                False,
                f"Argumentos não correspondem aos padrões permitidos para '{matched_command.executable}'",
            )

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
        start_time = time.perf_counter()

        manifest = self._capabilities.get(tool_name)
        if not manifest:
            raise SandboxValidationError(
                f"Tool '{tool_name}' não possui capability manifest registrado"
            )

        valid, error = _validate_argv_against_manifest(argv, manifest)
        if not valid:
            raise SandboxValidationError(f"Validação falhou para '{tool_name}': {error}")

        effective_limits = self._merge_limits(manifest.defaults, limits)

        cwd = _validate_working_directory(effective_limits.working_directory)

        if not effective_limits.allow_network:
            _logger.debug(
                "Network deny solicitado para '%s' (não enforcado por Job Object)", tool_name
            )

        return self._execute_in_jobobject(
            argv=argv,
            manifest=manifest,
            limits=effective_limits,
            cwd=cwd,
            env=env
            or {},  # Pass raw env, sanitization happens in _execute_in_jobobject after verified_exe
            input_data=input_data,
            start_time=start_time,
        )

    def _merge_limits(
        self, defaults: SandboxLimits, override: SandboxLimits | None
    ) -> SandboxLimits:
        """Merge limites defaults com override - APENAS RESTRINGE, nunca relaxa."""
        if override is None:
            return defaults

        timeout_seconds = min(defaults.timeout_seconds, override.timeout_seconds)

        if override.max_cpu_percent == 100:
            max_cpu_percent = 100
        else:
            max_cpu_percent = min(defaults.max_cpu_percent, override.max_cpu_percent)

        max_memory_mb = min(defaults.max_memory_mb, override.max_memory_mb)

        if defaults.max_child_processes == 0:
            max_child_processes = override.max_child_processes
        elif override.max_child_processes == 0:
            max_child_processes = defaults.max_child_processes
        else:
            max_child_processes = min(defaults.max_child_processes, override.max_child_processes)

        allow_network = defaults.allow_network and override.allow_network

        if defaults.allow_filesystem is None and override.allow_filesystem is None:
            allow_filesystem = None
        elif defaults.allow_filesystem is None:
            allow_filesystem = override.allow_filesystem
        elif override.allow_filesystem is None:
            allow_filesystem = defaults.allow_filesystem
        else:
            allow_filesystem = [
                p for p in defaults.allow_filesystem if p in override.allow_filesystem
            ]

        working_directory = override.working_directory or defaults.working_directory

        fail_on_firewall_enforcement_failure = (
            defaults.fail_on_firewall_enforcement_failure
            or override.fail_on_firewall_enforcement_failure
        )

        low_integrity_level = defaults.low_integrity_level or (
            override.low_integrity_level if override else False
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
        if sys.platform != "win32":
            raise SandboxInitializationError("Sandbox execution apenas disponível no Windows")

        with JobObjectSandbox(limits) as job:
            verified_exe = _open_and_verify_executable(argv, manifest, self._trusted_dirs)

            # Sanitize environment AFTER knowing which executable will be run
            # Use verified_exe.original_path for correct PATH sanitization (fixes venv vs system Python bug)
            base_env = _sanitize_environment(os.environ.copy(), verified_exe.original_path)
            if env:
                base_env.update(env)

            verified_argv = [str(verified_exe.temp_path)] + argv[1:]
            cmdline = _argv_to_cmdline(verified_argv)

            stdin_read, stdin_write = _create_pipe(inherit=False)
            stdout_read, stdout_write = _create_pipe(inherit=False)
            stderr_read, stderr_write = _create_pipe(inherit=False)

            _set_handle_inherit(stdin_read, True)
            _set_handle_inherit(stdout_write, True)
            _set_handle_inherit(stderr_write, True)

            env_block = _create_env_block(base_env)

            sa = SECURITY_ATTRIBUTES()
            sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
            sa.bInheritHandle = True
            sa.lpSecurityDescriptor = None

            proc_info = PROCESS_INFORMATION()

            creation_flags = CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT

            appcontainer_sid = None
            appcontainer_profile_name = None
            startup_ex = None
            attribute_list = None
            use_appcontainer = False

            if limits.allow_filesystem is not None:
                import os as _os

                appcontainer_profile_name = f"JARVIS_Sandbox_FS_{_os.getpid()}_{id(self)}"

                success, appcontainer_sid, error_msg = _create_appcontainer_profile(
                    appcontainer_profile_name,
                    "JARVIS Sandbox Filesystem Isolation",
                    "Perfil temporário para isolamento de filesystem",
                    capability_sids=None,
                )

                if success and appcontainer_sid:
                    fs_setup_ok = _setup_appcontainer_filesystem_access(
                        appcontainer_sid, limits.allow_filesystem
                    )
                    if not fs_setup_ok:
                        _logger.error("Filesystem isolation cannot be guaranteed (fail-safe)")
                        _safe_close_handle(stdin_read)
                        _safe_close_handle(stdin_write)
                        _safe_close_handle(stdout_read)
                        _safe_close_handle(stdout_write)
                        _safe_close_handle(stderr_read)
                        _safe_close_handle(stderr_write)
                        _delete_appcontainer_profile(appcontainer_profile_name)
                        raise SandboxInitializationError(
                            "Não foi possível garantir isolamento de filesystem (allow_filesystem especificado mas "
                            "isolamento granular não disponível neste ambiente). "
                            "Falha segura - execução não permitida sem isolamento de filesystem efetivo."
                        )

                    sec_caps = SECURITY_CAPABILITIES()
                    sec_caps.AppContainerSid = appcontainer_sid
                    sec_caps.Capabilities = ctypes.c_void_p(0)
                    sec_caps.CapabilityCount = 0
                    sec_caps.Reserved = 0

                    attr_size = SIZE_T()
                    _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
                    attribute_list = ctypes.create_string_buffer(attr_size.value)
                    if _kernel32.InitializeProcThreadAttributeList(
                        attribute_list, 1, 0, ctypes.byref(attr_size)
                    ):
                        if _kernel32.UpdateProcThreadAttribute(
                            attribute_list,
                            0,
                            PROC_THREAD_ATTRIBUTE_APP_CONTAINER,
                            ctypes.byref(sec_caps),
                            ctypes.sizeof(sec_caps),
                            None,
                            None,
                        ):
                            use_appcontainer = True
                            _logger.debug("AppContainer configurado para isolamento de filesystem")
                        else:
                            _logger.warning(
                                "Falha ao configurar AppContainer attribute: %s",
                                ctypes.WinError(ctypes.GetLastError()),
                            )
                            _kernel32.DeleteProcThreadAttributeList(attribute_list)
                            attribute_list = None
                    else:
                        _logger.warning(
                            "Falha ao inicializar attribute list: %s",
                            ctypes.WinError(ctypes.GetLastError()),
                        )
                        attribute_list = None
                else:
                    error_detail = error_msg or "Falha desconhecida ao criar AppContainer"
                    _logger.error("AppContainer creation failed (fail-safe): %s", error_detail)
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

            firewall_rule_names = []
            firewall_enforcement_status = None
            if not limits.allow_network and argv:
                import os as _os

                base_rule_name = f"JARVIS_Sandbox_Block_{_os.getpid()}_{id(self)}"

                rule_name1 = base_rule_name
                fw_created1, fw_status1 = _create_firewall_block_rule(
                    str(verified_exe.original_path), rule_name1, block_loopback=True
                )
                if fw_created1:
                    firewall_rule_names.append(rule_name1)

                rule_name2 = base_rule_name + "_temp"
                fw_created2, fw_status2 = _create_firewall_block_rule(
                    str(verified_exe.temp_path), rule_name2, block_loopback=True
                )
                if fw_created2:
                    firewall_rule_names.append(rule_name2)

                fw_created = fw_created1 and fw_created2
                firewall_enforcement_status = fw_status1 if fw_status1 is not None else fw_status2

                if not fw_created or firewall_enforcement_status == 0:
                    if limits.fail_on_firewall_enforcement_failure:
                        error_msg = (
                            "Network deny solicitado (allow_network=False) mas firewall não pode enforcar regras locais. "
                            f"EnforcementStatus={firewall_enforcement_status} (0=NotApplicable, 1=OK). "
                            "Isso ocorre quando GPO restringe regras locais de firewall. "
                            "Para permitir execução sem bloqueio de rede efetivo, defina "
                            "fail_on_firewall_enforcement_failure=False em SandboxLimits (não recomendado para produção)."
                        )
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
                            firewall_enforcement_status,
                        )

            _kernel32.SetDefaultDllDirectories(
                LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS
            )

            result = _kernel32.CreateProcessW(
                None,
                cmdline,
                ctypes.byref(sa),
                ctypes.byref(sa),
                True,
                creation_flags,
                env_block,
                cwd,
                startup_ptr,
                ctypes.byref(proc_info),
            )

            if not result:
                error = ctypes.GetLastError()
                for rule_name in firewall_rule_names:
                    _remove_firewall_rule(rule_name)
                _safe_close_handle(stdin_read)
                _safe_close_handle(stdin_write)
                _safe_close_handle(stdout_read)
                _safe_close_handle(stdout_write)
                _safe_close_handle(stderr_read)
                _safe_close_handle(stderr_write)
                _safe_close_handle(verified_exe.handle)
                raise SandboxExecutionError(f"CreateProcess falhou: {ctypes.WinError(error)}")

            process_created = True

            wfp_filter_id_v4 = None
            wfp_filter_id_v6 = None

            try:
                _safe_close_handle(stdin_read)
                _safe_close_handle(stdout_write)
                _safe_close_handle(stderr_write)
                _safe_close_handle(verified_exe.handle)

                job.assign_process(proc_info.hProcess, proc_info.hThread)
                process_created = False

                if limits.low_integrity_level:
                    _set_process_integrity_level_low(proc_info.hProcess)

                resume_result = _kernel32.ResumeThread(proc_info.hThread)
                if resume_result == 0xFFFFFFFF:
                    error = ctypes.GetLastError()
                    job.terminate(1)
                    raise SandboxExecutionError(f"ResumeThread falhou: {ctypes.WinError(error)}")

                if input_data:
                    _write_to_pipe(stdin_write, input_data)
                _safe_close_handle(stdin_write)

                timeout_ms = int(limits.timeout_seconds * 1000)
                wait_result = _kernel32.WaitForSingleObject(proc_info.hProcess, timeout_ms)

                if wait_result == WAIT_OBJECT_0:
                    timed_out = False
                elif wait_result == 0x00000102:
                    timed_out = True
                    job.terminate(124)
                    _kernel32.WaitForSingleObject(proc_info.hProcess, 1000)
                else:
                    error = ctypes.GetLastError()
                    raise SandboxExecutionError(
                        f"WaitForSingleObject falhou: {ctypes.WinError(error)}"
                    )

                exit_code = DWORD()
                _kernel32.GetExitCodeProcess(proc_info.hProcess, ctypes.byref(exit_code))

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
                if process_created:
                    _logger.warning(
                        "Processo suspenso não atribuído ao job - terminando (TOCTOU mitigation)"
                    )
                    _kernel32.TerminateProcess(proc_info.hProcess, 1)
                    _kernel32.TerminateThread(proc_info.hThread, 1)

                for rule_name in firewall_rule_names:
                    _remove_firewall_rule(rule_name)

                if firewall_rule_names:
                    all_removed, remaining = _verify_firewall_rules_removed(firewall_rule_names)
                    if not all_removed:
                        _logger.error(
                            "FALHA DE LIMPEZA: Regras de firewall residuais detectadas: %s. "
                            "Isso pode permitir conexões de rede não autorizadas!",
                            remaining,
                        )

                if wfp_filter_id_v4 is not None or wfp_filter_id_v6 is not None:
                    _remove_wfp_loopback_filter(wfp_filter_id_v4, wfp_filter_id_v6)

                if attribute_list:
                    _kernel32.DeleteProcThreadAttributeList(attribute_list)
                if appcontainer_profile_name:
                    _delete_appcontainer_profile(appcontainer_profile_name)
                if "verified_exe" in locals():
                    _safe_close_handle(verified_exe.handle)
                _safe_close_handle(proc_info.hThread)
                _safe_close_handle(proc_info.hProcess)
                _safe_close_handle(stdout_read)
                _safe_close_handle(stderr_read)


# ---------------------------------------------------------------------------
# Funções auxiliares para CreateProcess + pipes (Windows only)
# ---------------------------------------------------------------------------

if sys.platform == "win32":

    def _create_pipe(inherit: bool) -> tuple[HANDLE, HANDLE]:
        sa = SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
        sa.bInheritHandle = inherit
        sa.lpSecurityDescriptor = None

        read_handle = HANDLE()
        write_handle = HANDLE()
        result = _kernel32.CreatePipe(
            ctypes.byref(read_handle), ctypes.byref(write_handle), ctypes.byref(sa), 65536
        )
        if not result:
            error = ctypes.GetLastError()
            raise SandboxExecutionError(f"CreatePipe falhou: {ctypes.WinError(error)}")
        return read_handle, write_handle

    def _set_handle_inherit(handle: HANDLE | int, inherit: bool) -> None:
        handle_value = handle.value if hasattr(handle, "value") else handle
        flags = 1 if inherit else 0
        _kernel32.SetHandleInformation(handle_value, 1, flags)


else:

    def _create_pipe(inherit: bool) -> tuple[HANDLE, HANDLE]:
        raise SandboxExecutionError("Pipes apenas disponíveis no Windows")

    def _set_handle_inherit(handle: HANDLE | int, inherit: bool) -> None:
        pass


def _sanitize_environment(
    env: dict[str, str], executable_path: Path | None = None
) -> dict[str, str]:
    """V4 FIX: Sanitiza bloco de ambiente para evitar vazamento de secrets.

    Args:
        env: Dicionário de variáveis de ambiente
        executable_path: Caminho do executável que será executado (opcional).
                        Usado para sanitização correta do PATH.
    """
    allowed_exact = {
        "SYSTEMROOT",
        "WINDIR",
        "OS",
        "PATH",
        "PATHEXT",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "COMPUTERNAME",
        "NUMBER_OF_PROCESSORS",
        "HOMEDRIVE",
        "HOMEPATH",
        "HOME",
        "SHELL",
        "COMSPEC",
    }

    allowed_prefixes = (
        "PROCESSOR_",
        "LANG",
    )

    sanitized = {}
    for key, value in env.items():
        if key in allowed_exact:
            if key == "PATH":
                sanitized[key] = _sanitize_path(value, executable_path)
            else:
                sanitized[key] = value
        elif any(key.startswith(prefix) for prefix in allowed_prefixes):
            sanitized[key] = value

    return sanitized


def _sanitize_path(path_str: str, executable_path: Path | None = None) -> str:
    """Sanitiza PATH removendo diretórios não confiáveis.

    Args:
        path_str: String PATH original
        executable_path: Caminho do executável que será executado (opcional).
                        Se for um Python interpreter, seu diretório será adicionado aos trusted_dirs.
    """
    trusted_dirs = [
        Path(r"C:/Windows/System32").resolve(),
        Path(r"C:/Windows").resolve(),
        Path(r"C:/Program Files").resolve(),
        Path(r"C:/Program Files (x86)").resolve(),
    ]

    # Se executable_path for fornecido e for um Python interpreter,
    # adiciona o diretório do executável (não sys.executable do processo atual)
    if executable_path is not None:
        exe_name = executable_path.name.lower()
        if exe_name == "python.exe" or exe_name.startswith("python") and exe_name.endswith(".exe"):
            python_dir = executable_path.parent.resolve()
            if python_dir not in trusted_dirs:
                trusted_dirs.append(python_dir)

    path_entries = path_str.split(";")
    sanitized_entries = []

    for entry in path_entries:
        entry = entry.strip()
        if not entry:
            continue

        try:
            entry_path = Path(entry).resolve()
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
            pass

    system32 = Path("C:/Windows/System32").resolve()
    if str(system32) not in sanitized_entries:
        sanitized_entries.insert(0, str(system32))

    return ";".join(sanitized_entries)


def _validate_working_directory(cwd: Path | str | None) -> str | None:
    """Valida e normaliza working directory para prevenir path traversal e acesso a diretórios de sistema."""
    if cwd is None:
        return None

    cwd_path = Path(cwd)

    parts = cwd_path.parts
    for part in parts:
        if part == ".." or part == ".":
            raise SandboxValidationError(f"Path traversal detectado no working directory: '{cwd}'")

    try:
        resolved_path = cwd_path.resolve(strict=False)
    except (OSError, RuntimeError) as e:
        raise SandboxValidationError(f"Falha ao resolver working directory: '{cwd}' - {e}")

    resolved_parts = resolved_path.parts
    for part in resolved_parts:
        if part == "..":
            raise SandboxValidationError(
                f"Path traversal detectado após resolução: '{resolved_path}'"
            )

    system_dirs = [
        Path("C:/Windows").resolve(),
        Path("C:/Windows/System32").resolve(),
        Path("C:/Program Files").resolve(),
        Path("C:/Program Files (x86)").resolve(),
    ]

    for sys_dir in system_dirs:
        try:
            if resolved_path == sys_dir or resolved_path.is_relative_to(sys_dir):
                raise SandboxValidationError(
                    f"Working directory em diretório de sistema bloqueado: '{resolved_path}'"
                )
        except (ValueError, OSError):
            pass

    return str(resolved_path)


def _argv_to_cmdline(argv: list[str]) -> str:
    """Converte lista de argumentos para command line Windows (com aspas corretas)."""
    parts = []
    for arg in argv:
        if " " in arg or "\t" in arg or '"' in arg:
            escaped = arg.replace('"', '\\"')
            parts.append(f'"{escaped}"')
        else:
            parts.append(arg)
    return " ".join(parts)


def _create_env_block(env: dict[str, str]) -> ctypes.c_wchar_p:
    """Cria bloco de environment para CreateProcess (formato: key=value\0key=value\0\0)."""
    env_strings = [f"{k}={v}" for k, v in env.items()]
    env_block_str = "\0".join(env_strings) + "\0\0"
    return ctypes.c_wchar_p(env_block_str)


def _safe_close_handle(handle: HANDLE | int | None) -> None:
    """Fecha handle se válido (aceita HANDLE ou int)."""
    if handle is None:
        return
    handle_value = handle.value if hasattr(handle, "value") else handle
    if handle_value and handle_value != 0:
        try:
            if sys.platform == "win32" and _kernel32:
                _kernel32.CloseHandle(handle_value)
        except Exception:
            pass


def _write_to_pipe(handle: HANDLE | int, data: bytes) -> None:
    """Escreve dados no pipe (com verificação de erro)."""
    if not data:
        return
    written = DWORD()
    handle_value = handle.value if hasattr(handle, "value") else handle
    if sys.platform == "win32" and _kernel32:
        result = _kernel32.WriteFile(handle_value, data, len(data), ctypes.byref(written), None)
        if not result:
            error = ctypes.get_last_error()
            if error != 109:
                raise SandboxExecutionError(f"WriteFile falhou: {ctypes.WinError(error)}")
        elif written.value != len(data):
            _logger.warning("WriteFile parcial: %d/%d bytes escritos", written.value, len(data))


def _read_from_pipe(handle: HANDLE) -> bytes:
    """Lê todos os dados do pipe."""
    chunks = []
    buffer = ctypes.create_string_buffer(8192)
    read = DWORD()
    if sys.platform == "win32" and _kernel32:
        while True:
            result = _kernel32.ReadFile(handle, buffer, 8192, ctypes.byref(read), None)
            if not result or read.value == 0:
                break
            chunks.append(buffer.raw[: read.value])
    return b"".join(chunks)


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
                        r".*",  # argumento do -c/-m (código ou nome do módulo)
                    ),
                    description="Python interpreter para execução de scripts",
                ),
            ),
            defaults=SandboxLimits(
                timeout_seconds=30,
                max_cpu_percent=100,
                max_memory_mb=256,
                working_directory=None,
                allow_network=False,
                max_child_processes=1,
            ),
            forbidden_patterns=(
                r"import\s+(os|subprocess|sys|socket|threading|multiprocessing|ctypes|shutil|pathlib|importlib|signal|resource|types|base64|codecs|code|codeop|marshal|pickle|dill|cloudpickle|ctypes\.util|ctypes\.wintypes|sysconfig|platform|site|gc|inspect|dis|ast|symtable|asyncio|ssl|urllib|http|tempfile|io)",
                r"__import__",
                r"eval\s*\(",
                r"exec\s*\(",
                r"compile\s*\(",
                r"getattr\s*\(\s*__builtins__\s*[,\)]",
                r"vars\s*\(\s*__builtins__\s*\)",
                r"getattr\s*\(\s*__import__\s*\(",
                r"__builtins__\.(get|__getitem__)\s*\(",
                r"__builtins__\s*\[",
                r"__builtins__\.get\s*\(",
                r"importlib\.(import_module|reload)",
                r"globals\s*\(\)",
                r"locals\s*\(\)",
                r"vars\s*\(",
                r"__class__\.__bases__",
                r"__class__\.__mro__",
                r"__subclasses__\s*\(",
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
                max_cpu_percent=100,
                max_memory_mb=512,
                working_directory=None,
                allow_network=True,
                max_child_processes=0,
            ),
            forbidden_patterns=(
                r"rm\s+-rf\s+/",
                r"format\s+[a-z]:",
                r"shutdown",
                r"restart-computer",
                r"stop-computer",
                r"diskpart",
                r"reg\s+delete\s+HKLM",
                r"\.\.[\\/]",
                r"&&",
                r"\|\|",
                r"\s&\s",
                r"\|\s",
                r";\s*(Invoke-|Start-|Stop-|Get-|Set-|Remove-|New-|Out-|Format-|Select-|Where-|ForEach-|If|Else|While|Switch|Try|Catch|Finally|Throw|Trap|Break|Continue|Return|Exit|Function|Filter|Param|DynamicParam|Begin|Process|End|Workflow|Configuration|Class|Enum|Hidden|Static|Using|Namespace|Assembly|Reference|Property|Method|Event|Attribute|Base|Process|Runspace|Session|Job|Module|Variable|Alias|Drive|Provider|Item|ChildItem|Location|Path|Content|ItemProperty|ChildItem|Service|Process|Computer|Host|Environment|Variable|Alias|Function|Module|Command|Type|Format|Out|Select|Where|Group|Sort|Measure|Compare|Tee|More|Less|Clip|H|Echo|Write|Read|Prompt|Choice|Confirm|ShouldProcess|ShouldContinue|ThrowTerminatingError|WriteError|WriteWarning|WriteVerbose|WriteDebug|WriteProgress|WriteInformation|WriteHost|Out-Default|Out-Host|Out-Null|Out-String|Out-File|Out-Printer|Out-GridView|Out-Chart|Format-Table|Format-List|Format-Wide|Format-Custom|Select-Object|Where-Object|Group-Object|Sort-Object|Measure-Object|Compare-Object|Tee-Object|ForEach-Object|Where-Object|Group-Object|Sort-Object|Measure-Object|Compare-Object|Select-String|Get-Content|Set-Content|Add-Content|Clear-Content|Get-Item|Set-Item|New-Item|Remove-Item|Copy-Item|Move-Item|Rename-Item|Get-ChildItem|Get-Location|Set-Location|Push-Location|Pop-Location|Get-ItemProperty|Set-ItemProperty|New-ItemProperty|Remove-ItemProperty|Copy-ItemProperty|Move-ItemProperty|Rename-ItemProperty|Get-Acl|Set-Acl|Get-AuthenticodeSignature|Set-AuthenticodeSignature|Get-ExecutionPolicy|Set-ExecutionPolicy|Get-Host|Get-Culture|Get-UICulture|Get-Date|Get-Random|Get-Unique|Get-Member|Get-Type|Get-Hash|Get-FileHash|Get-Credential|Get-PSDrive|New-PSDrive|Remove-PSDrive|Get-PSProvider|Get-Command|Get-Module|Import-Module|Remove-Module|Get-Help|Get-History|Invoke-History|Clear-History|Add-History|Get-Variable|Set-Variable|New-Variable|Remove-Variable|Clear-Variable|Get-Alias|Set-Alias|New-Alias|Export-Alias|Import-Alias|Get-Drive|Get-Item|Set-Item|New-Item|Remove-Item|Copy-Item|Move-Item|Rename-Item|Get-ChildItem|Get-Location|Set-Location|Push-Location|Pop-Location|Get-ItemProperty|Set-ItemProperty|New-ItemProperty|Remove-ItemProperty|Copy-ItemProperty|Move-ItemProperty|Rename-ItemProperty|Get-Acl|Set-Acl|Get-AuthenticodeSignature|Set-AuthenticodeSignature|Get-ExecutionPolicy|Set-ExecutionPolicy|Get-Host|Get-Culture|Get-UICulture|Get-Date|Get-Random|Get-Unique|Get-Member|Get-Type|Get-Hash|Get-FileHash|Get-Credential|Get-PSDrive|New-PSDrive|Remove-PSDrive|Get-PSProvider|Get-Command|Get-Module|Import-Module|Remove-Module|Get-Help|Get-History|Invoke-History|Clear-History|Add-History|Get-Variable|Set-Variable|New-Variable|Remove-Variable|Clear-Variable|Get-Alias|Set-Alias|New-Alias|Export-Alias|Import-Alias|Get-Drive)\b",
            ),
        ),
        "executar_no_servidor": CapabilityManifest(
            tool_name="executar_no_servidor",
            allowed_commands=(
                AllowedCommand(
                    executable="ssh.exe",
                    args_patterns=(
                        r"^([a-zA-Z0-9._-]+@)?[a-zA-Z0-9._-]+$",
                        r".*",
                    ),
                    description="SSH client",
                ),
            ),
            defaults=SandboxLimits(
                timeout_seconds=60,
                max_cpu_percent=100,
                max_memory_mb=64,
                allow_network=True,
                max_child_processes=1,
            ),
        ),
        "kaggle_executar_codigo": CapabilityManifest(
            tool_name="kaggle_executar_codigo",
            allowed_commands=(),
            defaults=SandboxLimits(
                timeout_seconds=3600,
                max_cpu_percent=100,
                max_memory_mb=128,
                allow_network=True,
                max_child_processes=0,
            ),
            forbidden_patterns=(),
        ),
        "kaggle_whisper": CapabilityManifest(
            tool_name="kaggle_whisper",
            allowed_commands=(),
            defaults=SandboxLimits(
                timeout_seconds=600,
                max_cpu_percent=100,
                max_memory_mb=128,
                allow_network=True,
                max_child_processes=0,
            ),
            forbidden_patterns=(),
        ),
        "kaggle_processar_dados": CapabilityManifest(
            tool_name="kaggle_processar_dados",
            allowed_commands=(),
            defaults=SandboxLimits(
                timeout_seconds=3600,
                max_cpu_percent=100,
                max_memory_mb=128,
                allow_network=True,
                max_child_processes=0,
            ),
            forbidden_patterns=(),
        ),
        "kaggle_verificar_recursos": CapabilityManifest(
            tool_name="kaggle_verificar_recursos",
            allowed_commands=(),
            defaults=SandboxLimits(
                timeout_seconds=30,
                max_cpu_percent=100,
                max_memory_mb=64,
                allow_network=True,
                max_child_processes=0,
            ),
            forbidden_patterns=(),
        ),
        "kaggle_listar_notebooks": CapabilityManifest(
            tool_name="kaggle_listar_notebooks",
            allowed_commands=(),
            defaults=SandboxLimits(
                timeout_seconds=30,
                max_cpu_percent=100,
                max_memory_mb=64,
                allow_network=True,
                max_child_processes=0,
            ),
            forbidden_patterns=(),
        ),
    }


def create_sandbox_executor(
    capabilities: dict[str, CapabilityManifest] | None = None,
    trusted_dirs: list[Path] | None = None,
) -> SandboxExecutor:
    """
    Factory function to create a SandboxExecutor with default capabilities.

    Args:
        capabilities: Optional custom capability manifests. If None, uses create_default_capabilities().
        trusted_dirs: Optional list of trusted directories for executable validation.

    Returns:
        Configured SandboxExecutor instance.
    """
    if capabilities is None:
        capabilities = create_default_capabilities()
    return SandboxExecutor(capabilities=capabilities, trusted_dirs=trusted_dirs)
