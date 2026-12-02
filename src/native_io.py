import ctypes
from ctypes import wintypes
import hashlib
import os


KERNEL = ctypes.WinDLL('kernel32', use_last_error=True)

INVALID_HANDLE = ctypes.c_void_p(-1).value

class AppError(Exception):
    def __init__(self, code, message, backup=None):
        super().__init__(message)
        self.code = code
        self.backup = backup

class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD),
        ('heap', ctypes.c_size_t), ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
        ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD),
        ('name', wintypes.WCHAR * 260),
    ]

KERNEL.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]

KERNEL.CreateToolhelp32Snapshot.restype = wintypes.HANDLE

KERNEL.CloseHandle.argtypes = [wintypes.HANDLE]

KERNEL.CloseHandle.restype = wintypes.BOOL

for processor in (KERNEL.Process32FirstW, KERNEL.Process32NextW):
    processor.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    processor.restype = wintypes.BOOL

KERNEL.ReplaceFileW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]

KERNEL.ReplaceFileW.restype = wintypes.BOOL

def require_closed_game():
    handle = KERNEL.CreateToolhelp32Snapshot(2, 0)
    if handle in (None, INVALID_HANDLE):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        has_entry = KERNEL.Process32FirstW(handle, ctypes.byref(entry))
        while has_entry:
            if entry.name.casefold() == 'crimsondesert.exe':
                raise AppError('game_running', 'Close Crimson Desert and scan again.')
            has_entry = KERNEL.Process32NextW(handle, ctypes.byref(entry))
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        KERNEL.CloseHandle(handle)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def write_new(path, contents):
    with path.open('xb') as handle:
        handle.write(contents)
        handle.flush()
        os.fsync(handle.fileno())
    if path.read_bytes() != contents:
        raise OSError('Written data did not verify.')

def replace_file(source, staged, previous):
    if not KERNEL.ReplaceFileW(str(source), str(staged), str(previous), 0, None, None):
        error = ctypes.get_last_error()
        if not source.exists() and previous.is_file():
            os.rename(previous, source)  # Windows must not overwrite a competing save.
        raise ctypes.WinError(error)
