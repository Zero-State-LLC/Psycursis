"""A transparent, click-through OpenGL window, and the browser overlay's own shaders compiled for it.

The shader text is read from `overlay/*.js`, so the desktop and the browser cannot drift apart.
Importing this module is safe on every OS; nothing touches Windows until a `GlWindow` is made.
"""

from __future__ import annotations

import ctypes
import re
from array import array
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from .win_com import lib

_ct: Any = cast(Any, ctypes)
_VP = ctypes.c_void_p
_INT = ctypes.c_int
_UINT = ctypes.c_uint
_OVERLAY_DIR = Path(__file__).with_name("overlay")

_ARRAY_BUFFER, _STREAM_DRAW, _STATIC_DRAW = 0x8892, 0x88E0, 0x88E4
_TEXTURE_2D, _RGBA, _UNSIGNED_BYTE, _FLOAT = 0x0DE1, 0x1908, 0x1401, 0x1406
_TRIANGLE_STRIP, _FRAMEBUFFER = 0x0005, 0x8D40
_CLASS_NAME = "PsycursisOverlay"
# layered, transparent to clicks, on top, no taskbar button, never focused
EX_STYLE = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000

_TYPES: dict[str, object] = {
    "i": _INT, "u": _UINT, "f": ctypes.c_float, "p": _VP, "s": ctypes.c_ssize_t, "c": ctypes.c_char_p,
}
# name: (argument types, returns an int)
_FUNCTIONS: dict[str, tuple[str, bool]] = {
    "glClear": ("u", False), "glClearColor": ("ffff", False), "glViewport": ("iiii", False),
    "glEnable": ("u", False), "glDisable": ("u", False), "glBlendFunc": ("uu", False),
    "glDrawArrays": ("uii", False), "glGetError": ("", True),
    "glGenTextures": ("ip", False), "glBindTexture": ("uu", False), "glTexParameteri": ("uui", False),
    "glTexImage2D": ("uiiiiiuup", False), "glTexSubImage2D": ("uiiiiiuup", False),
    "glCreateShader": ("u", True), "glShaderSource": ("uipp", False), "glCompileShader": ("u", False),
    "glGetShaderiv": ("uup", False), "glGetShaderInfoLog": ("uipp", False),
    "glCreateProgram": ("", True), "glAttachShader": ("uu", False), "glLinkProgram": ("u", False),
    "glGetProgramiv": ("uup", False), "glDeleteShader": ("u", False), "glUseProgram": ("u", False),
    "glGetUniformLocation": ("uc", True), "glUniform1i": ("ii", False), "glUniform1f": ("if", False),
    "glUniform2f": ("iff", False), "glUniform4f": ("iffff", False), "glUniform4fv": ("iip", False),
    "glGenBuffers": ("ip", False), "glBindBuffer": ("uu", False), "glBufferData": ("uspu", False),
    "glGenVertexArrays": ("ip", False), "glBindVertexArray": ("u", False),
    "glEnableVertexAttribArray": ("u", False), "glVertexAttribPointer": ("uiuiip", False),
    "glVertexAttribDivisor": ("uu", False), "glDrawArraysInstanced": ("uiii", False),
    "glGenFramebuffers": ("ip", False), "glBindFramebuffer": ("uu", False),
    "glFramebufferTexture2D": ("uuuui", False), "glCheckFramebufferStatus": ("u", True),
}


@lru_cache(maxsize=None)
def _overlay_text(filename: str) -> str:
    return (_OVERLAY_DIR / filename).read_text(encoding="utf-8")


def overlay_constant(filename: str, name: str) -> float:
    """Read a numeric `const NAME = 12;` from one of the browser overlay's files."""
    found = re.search(rf"\bconst {name} = ([0-9.]+)\s*;", _overlay_text(filename))
    if found is None:
        raise LookupError(f"{filename} has no numeric constant {name}")
    return float(found[1])


def shader_source(filename: str, name: str) -> str:
    """Take one shader out of the browser overlay and make it valid for desktop OpenGL."""
    found = re.search(rf"\bconst {name} = `(#version 300 es\b.*?)`", _overlay_text(filename), re.DOTALL)
    if found is None:
        raise LookupError(f"{filename} has no shader {name}")

    def fill(match: re.Match[str]) -> str:
        value = overlay_constant(filename, match[1])
        return f"{value:.1f}" if match[2] else str(int(value))

    source = re.sub(r"\$\{(\w+)(\.toFixed\(1\))?\}", fill, found[1])
    if "${" in source:
        raise LookupError(f"Shader {name} in {filename} uses an expression this reader does not know")
    return source.replace("#version 300 es", "#version 330 core", 1)


class _PIXELFORMAT(ctypes.Structure):
    _fields_ = [
        ("nSize", ctypes.c_ushort), ("nVersion", ctypes.c_ushort), ("dwFlags", ctypes.c_uint32),
        ("iPixelType", ctypes.c_ubyte), ("cColorBits", ctypes.c_ubyte), ("colors", ctypes.c_ubyte * 6),
        ("cAlphaBits", ctypes.c_ubyte), ("cAlphaShift", ctypes.c_ubyte), ("accum", ctypes.c_ubyte * 5),
        ("cDepthBits", ctypes.c_ubyte), ("cStencilBits", ctypes.c_ubyte), ("cAuxBuffers", ctypes.c_ubyte),
        ("iLayerType", ctypes.c_ubyte), ("bReserved", ctypes.c_ubyte), ("masks", ctypes.c_uint32 * 3),
    ]


class _WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", _UINT), ("lpfnWndProc", _VP), ("cbClsExtra", _INT), ("cbWndExtra", _INT), ("hInstance", _VP),
        ("hIcon", _VP), ("hCursor", _VP), ("hbrBackground", _VP), ("lpszMenuName", ctypes.c_wchar_p),
        ("lpszClassName", ctypes.c_wchar_p),
    ]


class _BLURBEHIND(ctypes.Structure):
    _fields_ = [("dwFlags", ctypes.c_uint32), ("fEnable", _INT), ("hRgnBlur", _VP), ("fTransition", _INT)]


class GlWindow:
    """One transparent window with an OpenGL 3.3 context. Use only on the thread that made it."""

    def __init__(self, left: int, top: int, width: int, height: int, affinity: int) -> None:
        self.left, self.top, self.width, self.height = left, top, width, height
        self._functions: dict[str, object] = {}
        self._dc = self._context = None
        self.hwnd = self._create_window(affinity)
        try:
            self._create_context()
        except BaseException:
            self.close()
            raise

    def __getattr__(self, name: str) -> Any:
        """Look up a `gl...` function on first use."""
        if not name.startswith("gl"):
            raise AttributeError(name)
        argtypes, returns = _FUNCTIONS[name]
        opengl = lib("opengl32")
        opengl.wglGetProcAddress.argtypes, opengl.wglGetProcAddress.restype = [ctypes.c_char_p], _VP
        address = opengl.wglGetProcAddress(name.encode())
        proto = _ct.WINFUNCTYPE(_UINT if returns else None, *(_TYPES[c] for c in argtypes))
        if address and address not in {1, 2, 3, ctypes.c_size_t(-1).value}:
            function = proto(address)
        else:
            function = proto((name, opengl))
        setattr(self, name, function)
        return function

    @staticmethod
    def _create_window(affinity: int) -> int:
        user32, kernel32 = lib("user32"), lib("kernel32")
        kernel32.GetModuleHandleW.argtypes, kernel32.GetModuleHandleW.restype = [_VP], _VP
        instance = kernel32.GetModuleHandleW(None)
        cls = _WNDCLASS()
        cls.style = 0x0020  # its own device context, as OpenGL wants
        cls.lpfnWndProc = ctypes.cast(user32.DefWindowProcW, _VP)
        cls.hInstance, cls.lpszClassName = instance, _CLASS_NAME
        user32.RegisterClassW.argtypes = [_VP]
        user32.RegisterClassW(ctypes.byref(cls))  # fails harmlessly when it is already registered
        user32.CreateWindowExW.restype = _VP
        user32.CreateWindowExW.argtypes = [
            ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32,
            _INT, _INT, _INT, _INT, _VP, _VP, _VP, _VP,
        ]
        user32.SetWindowDisplayAffinity.argtypes = [_VP, ctypes.c_uint32]
        user32.SetLayeredWindowAttributes.argtypes = [_VP, ctypes.c_uint32, ctypes.c_ubyte, ctypes.c_uint32]
        hwnd = user32.CreateWindowExW(
            EX_STYLE, _CLASS_NAME, "Psycursis overlay", 0x80000000, 0, 0, 1, 1, None, None, instance, None
        )
        if not hwnd:
            raise OSError("Windows did not create the overlay window")
        user32.SetLayeredWindowAttributes(hwnd, 0, 255, 2)
        if affinity:
            user32.SetWindowDisplayAffinity(hwnd, affinity)
        return int(hwnd)

    def _create_context(self) -> None:
        user32, gdi32, opengl, dwmapi = lib("user32"), lib("gdi32"), lib("opengl32"), lib("dwmapi")
        user32.GetDC.argtypes, user32.GetDC.restype = [_VP], _VP
        gdi32.ChoosePixelFormat.argtypes = [_VP, _VP]
        gdi32.SetPixelFormat.argtypes = [_VP, _INT, _VP]
        gdi32.DescribePixelFormat.argtypes = [_VP, _INT, _UINT, _VP]
        gdi32.SwapBuffers.argtypes = [_VP]
        gdi32.CreateRectRgn.restype = _VP
        gdi32.DeleteObject.argtypes = [_VP]
        opengl.wglCreateContext.argtypes, opengl.wglCreateContext.restype = [_VP], _VP
        opengl.wglMakeCurrent.argtypes = [_VP, _VP]
        opengl.wglDeleteContext.argtypes = [_VP]
        self._dc = user32.GetDC(self.hwnd)
        wanted = _PIXELFORMAT()
        wanted.nSize, wanted.nVersion = ctypes.sizeof(_PIXELFORMAT), 1
        wanted.dwFlags = 0x04 | 0x20 | 0x01 | 0x8000  # window, OpenGL, double buffer, composited
        wanted.cColorBits, wanted.cAlphaBits = 32, 8
        chosen = gdi32.ChoosePixelFormat(self._dc, ctypes.byref(wanted))
        if not chosen or not gdi32.SetPixelFormat(self._dc, chosen, ctypes.byref(wanted)):
            raise OSError("This display has no usable OpenGL pixel format")
        gdi32.DescribePixelFormat(self._dc, chosen, ctypes.sizeof(wanted), ctypes.byref(wanted))
        if wanted.cAlphaBits < 8 or wanted.dwFlags & 0x40:  # no alpha, or software drawing only
            raise OSError("This display cannot draw a transparent OpenGL window")
        first = opengl.wglCreateContext(self._dc)
        opengl.wglMakeCurrent(self._dc, first)
        opengl.wglGetProcAddress.argtypes, opengl.wglGetProcAddress.restype = [ctypes.c_char_p], _VP
        address = opengl.wglGetProcAddress(b"wglCreateContextAttribsARB")
        if address:
            create = _ct.WINFUNCTYPE(_VP, _VP, _VP, _VP)(address)
            attributes = (_INT * 7)(0x2091, 3, 0x2092, 3, 0x9126, 1, 0)  # version 3.3, core profile
            self._context = create(self._dc, None, attributes)
        if self._context:
            opengl.wglMakeCurrent(self._dc, self._context)
        opengl.wglDeleteContext(first)
        if not self._context:
            raise OSError("OpenGL 3.3 is not available")
        interval = opengl.wglGetProcAddress(b"wglSwapIntervalEXT")
        if interval:
            _ct.WINFUNCTYPE(_INT, _INT)(interval)(0)  # present() paces the frames
        # An empty blur region tells Windows to use the alpha this window draws.
        region = gdi32.CreateRectRgn(0, 0, -1, -1)
        blur = _BLURBEHIND(1 | 2, 1, region, 0)
        dwmapi.DwmEnableBlurBehindWindow.argtypes = [_VP, _VP]
        dwmapi.DwmEnableBlurBehindWindow(self.hwnd, ctypes.byref(blur))
        gdi32.DeleteObject(region)

    def place(self, left: int, top: int, width: int, height: int) -> None:
        self.left, self.top, self.width, self.height = left, top, width, height
        fn = lib("user32").SetWindowPos
        fn.argtypes = [_VP, _VP, _INT, _INT, _INT, _INT, _UINT]
        fn(self.hwnd, _VP(-1), left, top, width, height, 0x0010)  # topmost, not activated
        self.glViewport(0, 0, width, height)

    def set_shown(self, shown: bool) -> None:
        fn = lib("user32").ShowWindow
        fn.argtypes = [_VP, _INT]
        fn(self.hwnd, 4 if shown else 0)

    def present(self) -> None:
        """Show the finished frame, then wait for the screen, so frames are never made faster than seen."""
        lib("gdi32").SwapBuffers(self._dc)
        lib("dwmapi").DwmFlush()

    def close(self) -> None:
        opengl, user32 = lib("opengl32"), lib("user32")
        if self._context:
            opengl.wglMakeCurrent(None, None)
            opengl.wglDeleteContext(self._context)
            self._context = None
        if self.hwnd:
            user32.DestroyWindow.argtypes = [_VP]
            user32.DestroyWindow(self.hwnd)
            self.hwnd = 0

    # -- OpenGL helpers -----------------------------------------------------------------------

    def new_id(self, kind: str) -> int:
        out = _UINT()
        getattr(self, f"glGen{kind}")(1, ctypes.byref(out))
        return out.value

    def program(self, filename: str, vertex: str, fragment: str) -> int:
        program = int(self.glCreateProgram())
        for kind, name in ((0x8B31, vertex), (0x8B30, fragment)):
            shader = self.glCreateShader(kind)
            text = ctypes.c_char_p(shader_source(filename, name).encode())
            self.glShaderSource(shader, 1, ctypes.byref(text), None)
            self.glCompileShader(shader)
            ok = _INT()
            self.glGetShaderiv(shader, 0x8B81, ctypes.byref(ok))
            if not ok.value:
                log = ctypes.create_string_buffer(2048)
                self.glGetShaderInfoLog(shader, 2048, None, log)
                raise RuntimeError(f"{name} did not compile: {log.value.decode(errors='replace')}")
            self.glAttachShader(program, shader)
            self.glDeleteShader(shader)
        self.glLinkProgram(program)
        linked = _INT()
        self.glGetProgramiv(program, 0x8B82, ctypes.byref(linked))
        if not linked.value:
            raise RuntimeError(f"{vertex} and {fragment} did not link")
        return program

    def texture(self, width: int, height: int, pixels: bytes | None = None, *, smooth: bool = False) -> int:
        """Make a texture. `smooth` keeps fractions of a shade, so that a dim gradient has no steps."""
        texture = self.new_id("Textures")
        self.glBindTexture(_TEXTURE_2D, texture)
        for key, value in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):  # linear, clamped
            self.glTexParameteri(_TEXTURE_2D, key, value)
        self.glTexImage2D(_TEXTURE_2D, 0, 0x881A if smooth else 0x8058, width, height, 0, _RGBA, _UNSIGNED_BYTE, pixels)
        return texture

    def patch_texture(self, texture: int, x: int, y: int, width: int, height: int, rgba: bytes) -> None:
        self.glBindTexture(_TEXTURE_2D, texture)
        self.glTexSubImage2D(_TEXTURE_2D, 0, x, y, width, height, _RGBA, _UNSIGNED_BYTE, rgba)

    def target(self, texture: int) -> int:
        """A framebuffer that draws into a texture."""
        framebuffer = self.new_id("Framebuffers")
        self.glBindFramebuffer(_FRAMEBUFFER, framebuffer)
        self.glFramebufferTexture2D(_FRAMEBUFFER, 0x8CE0, _TEXTURE_2D, texture, 0)
        complete = self.glCheckFramebufferStatus(_FRAMEBUFFER) == 0x8CD5
        self.glBindFramebuffer(_FRAMEBUFFER, 0)
        if not complete:
            raise RuntimeError("This display cannot draw into a texture")
        return framebuffer


class Batch:
    """Draws many copies of one quad in a single call. `layout` lists the floats of each attribute."""

    def __init__(self, gl: GlWindow, program: int, layout: tuple[int, ...] = ()) -> None:
        self._gl, self.program = gl, program
        self._uniforms: dict[str, int] = {}
        self._stride = sum(layout)
        self._vao = gl.new_id("VertexArrays")
        gl.glBindVertexArray(self._vao)
        quad = array("f", (-1, -1, 1, -1, -1, 1, 1, 1))
        gl.glBindBuffer(_ARRAY_BUFFER, gl.new_id("Buffers"))
        gl.glBufferData(_ARRAY_BUFFER, len(quad) * 4, quad.tobytes(), _STATIC_DRAW)
        gl.glEnableVertexAttribArray(0)
        gl.glVertexAttribPointer(0, 2, _FLOAT, 0, 0, None)
        self._instances = gl.new_id("Buffers")
        gl.glBindBuffer(_ARRAY_BUFFER, self._instances)
        at = 0
        for slot, size in enumerate(layout, start=1):
            gl.glEnableVertexAttribArray(slot)
            gl.glVertexAttribPointer(slot, size, _FLOAT, 0, self._stride * 4, _VP(at * 4))
            gl.glVertexAttribDivisor(slot, 1)
            at += size

    def uniform(self, name: str) -> int:
        if name not in self._uniforms:
            location = self._gl.glGetUniformLocation(self.program, name.encode())
            self._uniforms[name] = ctypes.c_int(location).value
        return self._uniforms[name]

    def draw(self, instances: array[float] | None = None, **uniforms: object) -> None:
        """Draw once, or once per instance. A uniform is an int, a float, or a tuple or array of floats."""
        gl = self._gl
        if instances is not None and not instances:
            return
        gl.glUseProgram(self.program)
        for name, value in uniforms.items():
            if isinstance(value, array):
                raw = value.tobytes()
                gl.glUniform4fv(self.uniform(f"{name}[0]"), len(value) // 4, raw)
            elif isinstance(value, tuple):
                (gl.glUniform2f if len(value) == 2 else gl.glUniform4f)(self.uniform(name), *value)
            else:
                (gl.glUniform1i if isinstance(value, int) else gl.glUniform1f)(self.uniform(name), value)
        gl.glBindVertexArray(self._vao)
        if instances is None:
            gl.glDrawArrays(_TRIANGLE_STRIP, 0, 4)
            return
        gl.glBindBuffer(_ARRAY_BUFFER, self._instances)
        gl.glBufferData(_ARRAY_BUFFER, len(instances) * 4, instances.tobytes(), _STREAM_DRAW)
        gl.glDrawArraysInstanced(_TRIANGLE_STRIP, 0, 4, len(instances) // self._stride)
