from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path


BI_RGB = 0
DIB_RGB_COLORS = 0
GDI_ERROR = 0xFFFFFFFF
MM_ANISOTROPIC = 8
SRCCOPY = 0x00CC0020


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _load_gdi32() -> ctypes.WinDLL:
    if sys.platform != "win32":
        raise OSError("EMF output is only supported on Windows.")

    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    gdi32.CreateEnhMetaFileW.argtypes = [
        wintypes.HDC,
        wintypes.LPCWSTR,
        ctypes.POINTER(RECT),
        wintypes.LPCWSTR,
    ]
    gdi32.CreateEnhMetaFileW.restype = wintypes.HDC

    gdi32.SetMapMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetMapMode.restype = ctypes.c_int

    gdi32.SetWindowOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.SetWindowOrgEx.restype = wintypes.BOOL

    gdi32.SetWindowExtEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.SetWindowExtEx.restype = wintypes.BOOL

    gdi32.SetViewportOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.SetViewportOrgEx.restype = wintypes.BOOL

    gdi32.SetViewportExtEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.SetViewportExtEx.restype = wintypes.BOOL

    gdi32.StretchDIBits.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
        wintypes.DWORD,
    ]
    gdi32.StretchDIBits.restype = ctypes.c_int

    gdi32.CloseEnhMetaFile.argtypes = [wintypes.HDC]
    gdi32.CloseEnhMetaFile.restype = wintypes.HANDLE

    gdi32.DeleteEnhMetaFile.argtypes = [wintypes.HANDLE]
    gdi32.DeleteEnhMetaFile.restype = wintypes.BOOL

    return gdi32


def _raise_last_error(function_name: str) -> None:
    code = ctypes.get_last_error()
    raise OSError(code, f"{function_name} failed")


def _rgb_to_bgrx(rgb: bytes | bytearray | memoryview, width: int, height: int) -> bytes:
    expected = width * height * 3
    view = memoryview(rgb)
    if len(view) != expected:
        raise ValueError(f"Expected {expected} RGB bytes, got {len(view)}.")

    out = bytearray(width * height * 4)
    di = 0
    for si in range(0, expected, 3):
        out[di] = view[si + 2]
        out[di + 1] = view[si + 1]
        out[di + 2] = view[si]
        out[di + 3] = 0
        di += 4
    return bytes(out)


def write_rgb_bitmap_emf(
    width: int,
    height: int,
    rgb_bytes: bytes | bytearray | memoryview,
    output_file: str | Path,
    dpi: int,
) -> None:
    """Write RGB pixels as a raster image embedded in an Enhanced Metafile."""
    if sys.platform != "win32":
        raise OSError("PDF to EMF conversion is supported on Windows only.")
    if width <= 0 or height <= 0:
        raise ValueError("Bitmap dimensions must be positive.")
    if dpi <= 0:
        raise ValueError("DPI must be positive.")

    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    gdi32 = _load_gdi32()
    rect = RECT(
        0,
        0,
        max(1, round(width / dpi * 2540)),
        max(1, round(height / dpi * 2540)),
    )
    description = "PDF2EMF\0Raster page\0\0"
    hdc = gdi32.CreateEnhMetaFileW(None, str(output_path), ctypes.byref(rect), description)
    if not hdc:
        _raise_last_error("CreateEnhMetaFileW")

    error: BaseException | None = None
    metafile_handle = None
    try:
        if not gdi32.SetMapMode(hdc, MM_ANISOTROPIC):
            _raise_last_error("SetMapMode")
        if not gdi32.SetWindowOrgEx(hdc, 0, 0, None):
            _raise_last_error("SetWindowOrgEx")
        if not gdi32.SetWindowExtEx(hdc, width, height, None):
            _raise_last_error("SetWindowExtEx")
        if not gdi32.SetViewportOrgEx(hdc, 0, 0, None):
            _raise_last_error("SetViewportOrgEx")
        if not gdi32.SetViewportExtEx(hdc, width, height, None):
            _raise_last_error("SetViewportExtEx")

        bits = _rgb_to_bgrx(rgb_bytes, width, height)
        bits_buffer = ctypes.create_string_buffer(bits)
        header = BITMAPINFOHEADER(
            ctypes.sizeof(BITMAPINFOHEADER),
            width,
            -height,
            1,
            32,
            BI_RGB,
            len(bits),
            round(dpi / 0.0254),
            round(dpi / 0.0254),
            0,
            0,
        )

        copied = gdi32.StretchDIBits(
            hdc,
            0,
            0,
            width,
            height,
            0,
            0,
            width,
            height,
            ctypes.cast(bits_buffer, ctypes.c_void_p),
            ctypes.byref(header),
            DIB_RGB_COLORS,
            SRCCOPY,
        )
        if copied == 0 or copied == GDI_ERROR:
            _raise_last_error("StretchDIBits")
    except BaseException as exc:  # noqa: BLE001 - preserve original Win32 error after closing HDC.
        error = exc
    finally:
        metafile_handle = gdi32.CloseEnhMetaFile(hdc)

    if metafile_handle:
        gdi32.DeleteEnhMetaFile(metafile_handle)
    elif error is None:
        _raise_last_error("CloseEnhMetaFile")

    if error is not None:
        try:
            output_path.unlink(missing_ok=True)
        finally:
            raise error
