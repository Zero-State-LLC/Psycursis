"""Zero-dependency ctypes access to Windows COM: icon views and the UI Automation tree.

Importing this module is safe on every OS; nothing touches Windows until a function is called.
COM objects belong to the thread that made them, so callers go through `submit_com`. Lane 0 serves the
shell; each app window gets a lane of its own, so an app that hangs holds up nobody else.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, TypeVar, cast

from .icon_places import steps_to

logger = logging.getLogger(__name__)

T = TypeVar("T")
_ct: Any = cast(Any, ctypes)
_VP = ctypes.c_void_p
_INT = ctypes.c_int
_UINT = ctypes.c_uint

PER_MONITOR_AWARE_V2 = -4

_executors: dict[int, ThreadPoolExecutor] = {}
_executor_lock = threading.Lock()
_uia_start = threading.Lock()
_uia_ready: list[bool] = []
_libs: dict[str, object] = {}
_protos: dict[tuple[object, ...], Any] = {}


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("data1", ctypes.c_uint32),
        ("data2", ctypes.c_uint16),
        ("data3", ctypes.c_uint16),
        ("data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, text: str) -> GUID:
        import uuid

        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort * 3),
        ("value", ctypes.c_longlong),
        ("pad", ctypes.c_longlong),
    ]


class STRRET(ctypes.Structure):
    _fields_ = [("kind", _UINT), ("pad", _UINT), ("buf", ctypes.c_char * 264)]


class ComError(OSError):
    """A COM method returned a failure code."""

    def __init__(self, what: str, hresult: int) -> None:
        self.hresult = hresult & 0xFFFFFFFF
        super().__init__(f"{what} failed (HRESULT 0x{self.hresult:08x})")


def is_windows() -> bool:
    return sys.platform == "win32"


def lib(name: str) -> Any:
    """Load a system DLL once, privately, so argtypes set here never affect other code."""
    if name not in _libs:
        _libs[name] = _ct.WinDLL(name, use_last_error=True)
    return _libs[name]


def make_dpi_aware() -> None:
    """Make this thread read and write real pixels, whatever the display scaling."""
    fn = lib("user32").SetThreadDpiAwarenessContext
    fn.argtypes, fn.restype = [_VP], _VP
    fn(_VP(PER_MONITOR_AWARE_V2))


def _init_com_thread() -> None:
    make_dpi_aware()
    # Single-threaded apartment: Explorer rejects IOleWindow calls from a multithreaded one.
    lib("ole32").CoInitializeEx(None, 2)


def com_executor(lane: int = 0) -> ThreadPoolExecutor:
    with _executor_lock:
        if lane not in _executors:
            _executors[lane] = ThreadPoolExecutor(1, f"psycursis-com-{lane}", initializer=_init_com_thread)
        return _executors[lane]


def submit_com(fn: Callable[..., T], *args: object, lane: int = 0) -> Future[T]:
    """Run a function on one of the COM threads. Work on the same lane is done in order."""
    if not is_windows():
        raise RuntimeError("Windows desktop control needs Psycursis to run on Windows itself")
    return com_executor(lane).submit(fn, *args)


def run_on_com_thread(fn: Callable[..., T], *args: object, timeout_s: float = 30.0) -> T:
    return submit_com(fn, *args).result(timeout=timeout_s)


def com_call(ptr: object, index: int, argtypes: tuple[object, ...], *args: object, what: str = "") -> int:
    """Call method `index` of a COM object's vtable and raise on a failure HRESULT."""
    proto = _protos.get(argtypes)
    if proto is None:
        proto = _protos[argtypes] = _ct.WINFUNCTYPE(ctypes.c_long, _VP, *argtypes)
    table = ctypes.cast(cast(_VP, ptr), ctypes.POINTER(ctypes.POINTER(_VP))).contents
    result = int(proto(table[index])(ptr, *args))
    if result < 0:
        raise ComError(what or f"COM method {index}", result)
    return result


class ComScope:
    """Holds the interface pointers made during one task and releases them together."""

    def __init__(self) -> None:
        self._held: list[object] = []

    def __enter__(self) -> ComScope:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def fetch(self, ptr: object, index: int, argtypes: tuple[object, ...], *args: object, what: str = "") -> _VP:
        """Call a method whose last parameter returns an interface pointer."""
        out = _VP()
        com_call(ptr, index, (*argtypes, _VP), *args, ctypes.byref(out), what=what)
        if not out.value:
            raise ComError(what or f"COM method {index} returned nothing", 0)
        self._held.append(out)
        return out

    def query(self, ptr: object, iid: str) -> _VP:
        return self.fetch(ptr, 0, (_VP,), ctypes.byref(GUID.parse(iid)), what="QueryInterface")

    def create(self, clsid: str, iid: str, context: int) -> _VP:
        out = _VP()
        hr = lib("ole32").CoCreateInstance(
            ctypes.byref(GUID.parse(clsid)), None, context, ctypes.byref(GUID.parse(iid)), ctypes.byref(out)
        )
        if hr < 0 or not out.value:
            raise ComError("CoCreateInstance", hr)
        self._held.append(out)
        return out

    def close(self) -> None:
        held, self._held = self._held, []
        for ptr in reversed(held):
            com_call(ptr, 2, ())


def take_bstr(raw: int | None) -> str:
    """Copy a BSTR into a Python string and free it."""
    if not raw:
        return ""
    oleaut = lib("oleaut32")
    oleaut.SysStringLen.argtypes = [_VP]
    oleaut.SysFreeString.argtypes = [_VP]
    try:
        return ctypes.wstring_at(raw, oleaut.SysStringLen(raw))
    finally:
        oleaut.SysFreeString(raw)


def picture_of(path: str, size: int = 48) -> dict[str, object] | None:
    """The icon or thumbnail Explorer shows for a file, as straight RGBA, or None if it has none."""
    shell32, gdi32, user32 = lib("shell32"), lib("gdi32"), lib("user32")
    shell32.SHCreateItemFromParsingName.argtypes = [ctypes.c_wchar_p, _VP, _VP, _VP]
    user32.GetDC.argtypes, user32.GetDC.restype = [_VP], _VP
    user32.ReleaseDC.argtypes = [_VP, _VP]
    gdi32.GetDIBits.argtypes = [_VP, _VP, _UINT, _UINT, _VP, _VP, _UINT]
    gdi32.DeleteObject.argtypes = [_VP]
    factory = _VP()
    iid = GUID.parse("BCC18B79-BA16-442F-80C4-8A59C30C463B")  # IShellItemImageFactory
    if shell32.SHCreateItemFromParsingName(path, None, ctypes.byref(iid), ctypes.byref(factory)) != 0:
        return None
    bitmap = _VP()
    try:
        for flags in (0x08 | 0x10, 0x04):  # a thumbnail that is ready, else the icon: never make one here
            try:
                com_call(factory, 3, (POINT, _INT, _VP), POINT(size, size), flags, ctypes.byref(bitmap), what="GetImage")
                break
            except ComError as exc:
                logger.debug("IShellItemImageFactory::GetImage flags=%#x failed: %s", flags, exc)
                continue
    finally:
        com_call(factory, 2, ())
    if not bitmap.value:
        return None
    screen = user32.GetDC(None)
    try:
        header = (ctypes.c_int32 * 11)(40, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        gdi32.GetDIBits(screen, bitmap, 0, 0, None, header, 0)
        width, height = header[1], abs(header[2])
        if not 0 < width <= 256 or not 0 < height <= 256:
            return None
        pixels = (ctypes.c_ubyte * (width * height * 4))()
        header = (ctypes.c_int32 * 11)(40, width, -height, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)
        if gdi32.GetDIBits(screen, bitmap, 0, height, pixels, header, 0) != height:
            return None
    finally:
        user32.ReleaseDC(None, screen)
        gdi32.DeleteObject(bitmap)
    return {"id": path, "width": width, "height": height, "rgba": straight_rgba(bytes(pixels))}


def straight_rgba(bgra: bytes) -> bytes:
    """Turn premultiplied BGRA into straight RGBA. A picture without any alpha is taken as solid."""
    alpha = bgra[3::4]
    out = bytearray(len(bgra))
    out[0::4], out[1::4], out[2::4] = bgra[2::4], bgra[1::4], bgra[0::4]
    if not any(alpha):
        out[3::4] = b"\xff" * len(alpha)
        return bytes(out)
    out[3::4] = alpha
    for i, a in enumerate(alpha):
        if 0 < a < 255:
            for at in range(i * 4, i * 4 + 3):
                out[at] = min(255, out[at] * 255 // a)
    return bytes(out)


# ---------------------------------------------------------------------------
# Icon views: the desktop, or an Explorer window that shows a folder
# ---------------------------------------------------------------------------

_CLSID_SHELL_WINDOWS = "9BA05972-F6A8-11CF-A442-00A0C90A8F39"
_IID_SHELL_WINDOWS = "85CB6900-4D95-11CF-960C-0080C7F4EE85"
_IID_SERVICE_PROVIDER = "6D5140C1-7436-11CE-8034-00AA006009FA"
_SID_TOP_LEVEL_BROWSER = "4C96BE40-915C-11CF-99D3-00AA004AE837"
_IID_SHELL_BROWSER = "000214E2-0000-0000-C000-000000000046"
_IID_SHELL_FOLDER = "000214E6-0000-0000-C000-000000000046"
_IID_FOLDER_VIEW = "1AF3A467-214F-4298-908E-06B03E0B39F9"
_IID_PERSIST_FOLDER2 = "1AC3D9F0-175C-11D1-95BE-00609797EA4F"
_CLSCTX_LOCAL_SERVER = 4
_SWC_DESKTOP = 8
_SVGIO_ALLVIEW = 2
_SVSI_POSITIONITEM = 0x80
_FWF_AUTOARRANGE = 0x1
_FWF_SNAPTOGRID = 0x4
_SHGDN_FORPARSING = 0x8000
_SFGAO_FILESYSTEM = 0x40000000
_SFGAO_FOLDER = 0x20000000


class _IconView:
    """One open shell view, valid only inside the ComScope that opened it."""

    def __init__(self, scope: ComScope, dispatch: object) -> None:
        provider = scope.query(dispatch, _IID_SERVICE_PROVIDER)
        browser = scope.fetch(
            provider, 3, (_VP, _VP),
            ctypes.byref(GUID.parse(_SID_TOP_LEVEL_BROWSER)), ctypes.byref(GUID.parse(_IID_SHELL_BROWSER)),
        )
        shell_view = scope.fetch(browser, 15, (), what="QueryActiveShellView")
        self.view = scope.query(shell_view, _IID_FOLDER_VIEW)
        self.folder = scope.fetch(self.view, 5, (_VP,), ctypes.byref(GUID.parse(_IID_SHELL_FOLDER)))
        self._scope = scope
        hwnd = _VP()
        com_call(shell_view, 3, (_VP,), ctypes.byref(hwnd))
        self.hwnd = int(hwnd.value or 0)

    def folder_path(self) -> str:
        persist = self._scope.query(self.folder, _IID_PERSIST_FOLDER2)
        pidl = _VP()
        com_call(persist, 5, (_VP,), ctypes.byref(pidl), what="GetCurFolder")
        try:
            buf = ctypes.create_unicode_buffer(32768)
            get_path = lib("shell32").SHGetPathFromIDListEx
            get_path.argtypes = [_VP, ctypes.c_wchar_p, _UINT, _INT]
            return buf.value if get_path(pidl, buf, len(buf), 0) else ""
        finally:
            lib("ole32").CoTaskMemFree(pidl)

    def count(self) -> int:
        n = _INT()
        com_call(self.view, 7, (_UINT, _VP), _SVGIO_ALLVIEW, ctypes.byref(n), what="ItemCount")
        return n.value

    def item(self, index: int) -> _VP:
        pidl = _VP()
        com_call(self.view, 6, (_INT, _VP), index, ctypes.byref(pidl), what="Item")
        return pidl

    def name(self, pidl: _VP, flags: int = 0) -> str:
        ret = STRRET()
        com_call(self.folder, 11, (_VP, _UINT, _VP), pidl, flags, ctypes.byref(ret), what="GetDisplayNameOf")
        buf = ctypes.create_unicode_buffer(32768)
        to_buf = lib("shlwapi").StrRetToBufW
        to_buf.argtypes = [_VP, _VP, ctypes.c_wchar_p, _UINT]
        to_buf(ctypes.byref(ret), pidl, buf, len(buf))
        return buf.value

    def position(self, pidl: _VP) -> tuple[int, int]:
        pt = POINT()
        com_call(self.view, 11, (_VP, _VP), pidl, ctypes.byref(pt), what="GetItemPosition")
        return pt.x, pt.y

    def attributes(self, pidl: _VP) -> int:
        attrs = _UINT(_SFGAO_FILESYSTEM | _SFGAO_FOLDER)
        com_call(self.folder, 9, (_UINT, _VP, _VP), 1, ctypes.byref(pidl), ctypes.byref(attrs))
        return attrs.value

    def spacing(self) -> tuple[int, int]:
        pt = POINT()
        com_call(self.view, 12, (_VP,), ctypes.byref(pt), what="GetSpacing")
        return pt.x, pt.y

    def flags(self) -> int:
        flags = ctypes.c_uint32()
        com_call(self.view, 25, (_VP,), ctypes.byref(flags), what="GetCurrentFolderFlags")
        return flags.value

    def place(self, pidl: _VP, x: int, y: int) -> None:
        pt = POINT(x, y)
        com_call(
            self.view, 16, (_UINT, _VP, _VP, ctypes.c_uint32),
            1, ctypes.byref(pidl), ctypes.byref(pt), _SVSI_POSITIONITEM, what="SelectAndPositionItems",
        )


def _same_path(a: str, b: str) -> bool:
    import ntpath

    return ntpath.normcase(ntpath.normpath(a)) == ntpath.normcase(ntpath.normpath(b))


def _open_icon_view(scope: ComScope, folder: str | None) -> _IconView:
    """Open the desktop's view (`folder=None`) or the Explorer window showing `folder`."""
    windows = scope.create(_CLSID_SHELL_WINDOWS, _IID_SHELL_WINDOWS, _CLSCTX_LOCAL_SERVER)
    if folder is None:
        where, empty, hwnd = VARIANT(vt=3, value=0), VARIANT(), ctypes.c_long()
        return _IconView(scope, scope.fetch(
            windows, 15, (_VP, _VP, _INT, _VP, _INT),
            ctypes.byref(where), ctypes.byref(empty), _SWC_DESKTOP, ctypes.byref(hwnd), 1,
            what="FindWindowSW(desktop)",
        ))
    count = ctypes.c_long()
    com_call(windows, 7, (_VP,), ctypes.byref(count))
    for i in range(count.value):
        try:
            view = _IconView(scope, scope.fetch(windows, 8, (VARIANT,), VARIANT(vt=3, value=i)))
            if _same_path(view.folder_path(), folder):
                return view
        except ComError as exc:
            logger.debug("Skipping Explorer window index %s: %s", i, exc)
            continue  # a window that is closing, or one that is not a folder
    raise LookupError(f"No Explorer window is showing {folder!r}")


def _listed_places(hwnd: int) -> dict[str, dict[str, int]]:
    """Where a folder window shows each item. Explorer reports icon positions only for the desktop."""
    tree = UiTree(hwnd, limit=2000)
    try:
        seen: dict[str, list[dict[str, int]]] = {}
        for element in tree.elements:
            if element["role"] == "listitem":
                raw_screen = element["screen"]
                if not isinstance(raw_screen, (tuple, list)) or len(raw_screen) != 4:
                    continue
                left, top, width, height = (int(v) for v in raw_screen)
                place = {"screen_x": left + min(48, width // 2), "screen_y": top + min(40, height // 2)}
                if width > 4 * height:  # a row in a list, where the end is free and the start holds the name
                    place["row_end"] = left + width
                seen.setdefault(str(element["name"]), []).append(place)
    finally:
        tree.close()
    # With file extensions hidden, two items can look the same. Point at neither rather than guess.
    return {name: spots[0] for name, spots in seen.items() if len(spots) == 1}


def read_icons(folder: str | None = None) -> dict[str, object]:
    """List every icon in the view with its name, path and place on screen. Changes nothing.

    `x` and `y`, which `place_icons` accepts, exist only on the desktop. `screen_x` and `screen_y` are
    missing for items that are scrolled out of sight in a folder window. `placeable` says whether icons
    can be put on spots at all, and `on_grid` whether they snap to a grid.
    """
    user32 = lib("user32")
    user32.ClientToScreen.argtypes = [_VP, _VP]
    with ComScope() as scope:
        view = _open_icon_view(scope, folder)
        origin = POINT(0, 0)
        user32.ClientToScreen(view.hwnd, ctypes.byref(origin))
        step_x, step_y = view.spacing()
        places = _listed_places(view.hwnd) if folder is not None else {}
        icons = []
        for i in range(view.count()):
            try:
                pidl = view.item(i)
            except ComError:
                break  # the view shrank while it was being read
            try:
                attrs = view.attributes(pidl)
                icon: dict[str, object] = {
                    "label": view.name(pidl),
                    "path": view.name(pidl, _SHGDN_FORPARSING),
                    "virtual": not attrs & _SFGAO_FILESYSTEM,
                    "is_folder": bool(attrs & _SFGAO_FOLDER),
                }
                if folder is None:
                    x, y = view.position(pidl)
                    icon.update(x=x, y=y, screen_x=origin.x + x + step_x // 2, screen_y=origin.y + y + step_y // 3)
                elif icon["label"] in places:
                    icon.update(places[icon["label"]])
                icons.append(icon)
            finally:
                lib("ole32").CoTaskMemFree(pidl)
        flags = view.flags()
        placeable = folder is None and not flags & _FWF_AUTOARRANGE
        return {
            "icons": icons, "spacing": [step_x, step_y], "origin": [origin.x, origin.y], "hwnd": view.hwnd,
            "placeable": placeable, "on_grid": placeable and bool(flags & _FWF_SNAPTOGRID),
        }


def refresh_folder(folder: str) -> None:
    """Ask Explorer to show a folder's present contents now."""
    notify = lib("shell32").SHChangeNotify
    notify.argtypes, notify.restype = [ctypes.c_long, _UINT, ctypes.c_wchar_p, _VP], None
    notify(0x00001000, 0x0005 | 0x1000, folder, None)  # SHCNE_UPDATEDIR; a Unicode path, and wait for it


def place_icons(goal: dict[str, tuple[int, int]]) -> int:
    """Put desktop icons, given by full path, on their spots. Returns how many are there afterwards.

    Does nothing when Windows arranges the icons itself.
    """
    with ComScope() as scope:
        return _put_icons(_open_icon_view(scope, None), goal)


def _put_icons(view: _IconView, goal: dict[str, tuple[int, int]]) -> int:
    icons: dict[str, _VP] = {}
    size = RECT()
    lib("user32").GetClientRect(_VP(view.hwnd), ctypes.byref(size))
    if view.flags() & _FWF_AUTOARRANGE:
        return 0
    try:
        for i in range(view.count()):
            try:
                pidl = view.item(i)
            except ComError:
                break  # the view shrank while it was being read
            icons[view.name(pidl, _SHGDN_FORPARSING)] = pidl
        for _ in range(3):  # once is enough, unless something else moves icons at the same moment
            now = {path: view.position(pidl) for path, pidl in icons.items()}
            steps = steps_to(now, goal, view.spacing(), (size.right, size.bottom))
            if not steps:
                break
            for path, (x, y) in steps:
                view.place(icons[path], x, y)
        return sum(path in icons and view.position(icons[path]) == tuple(spot) for path, spot in goal.items())
    finally:
        for pidl in icons.values():
            lib("ole32").CoTaskMemFree(pidl)


# ---------------------------------------------------------------------------
# UI Automation: read a window's controls, then use them without the mouse
# ---------------------------------------------------------------------------

_CLSID_UI_AUTOMATION = "E22AD333-B25F-460C-83D0-0581107395C9"
_IID_UI_AUTOMATION = "34723AFF-0C9D-49D0-9896-7AB52DF8CD8A"  # version 2, the first with timeouts
_CONNECT_MS, _ANSWER_MS = 3000, 8000  # how long a hung app may hold its own lane
_UIA_TIMEOUT = 0x80131505
_CLSCTX_INPROC = 1
_SCOPE_DESCENDANTS = 4

_PROP_RECT, _PROP_TYPE, _PROP_NAME = 30001, 30003, 30005
_PROP_ENABLED, _PROP_AUTOMATION_ID = 30010, 30011
_PROP_PASSWORD, _PROP_HWND, _PROP_OFFSCREEN = 30019, 30020, 30022
_PROP_VALUE, _PROP_SELECTED, _PROP_TOGGLED = 30045, 30079, 30086
_CACHED_PROPS = (
    _PROP_RECT, _PROP_TYPE, _PROP_NAME, _PROP_ENABLED, _PROP_AUTOMATION_ID,
    _PROP_PASSWORD, _PROP_HWND, _PROP_OFFSCREEN, _PROP_VALUE, _PROP_SELECTED, _PROP_TOGGLED,
)

CONTROL_TYPES = {
    50000: "button", 50001: "calendar", 50002: "checkbox", 50003: "combobox", 50004: "edit",
    50005: "link", 50006: "image", 50007: "listitem", 50008: "list", 50009: "menu",
    50010: "menubar", 50011: "menuitem", 50012: "progressbar", 50013: "radio", 50014: "scrollbar",
    50015: "slider", 50016: "spinner", 50017: "statusbar", 50018: "tab", 50019: "tabitem",
    50020: "text", 50021: "toolbar", 50022: "tooltip", 50023: "tree", 50024: "treeitem",
    50025: "custom", 50026: "group", 50027: "thumb", 50028: "grid", 50029: "dataitem",
    50030: "document", 50031: "splitbutton", 50032: "window", 50033: "pane", 50034: "header",
    50035: "headeritem", 50036: "table", 50037: "titlebar", 50038: "separator",
}

# (name, pattern id, interface, method index, extra argument types, extra arguments)
_CLICK_PATTERNS: tuple[tuple[str, int, str, int, tuple[object, ...], tuple[object, ...]], ...] = (
    ("invoke", 10000, "FB377FBE-8EA6-46D5-9C73-6499642D3059", 3, (), ()),
    ("toggle", 10015, "94CF8058-9B8D-4AB9-8BFD-4CD0A33C8C70", 3, (), ()),
    ("select", 10010, "A8EFA66A-0FDA-421A-9194-38021F3578EA", 3, (), ()),
    ("expand", 10005, "619BE086-1F4E-4EE4-BAFA-210128738730", 3, (), ()),
    ("default_action", 10018, "828055AD-355B-4435-86D5-3B51C14A9B1B", 4, (), ()),
)
_VALUE_PATTERN = (10002, "A94CD8B1-0844-4CD6-9D2D-640537AB39E9")
_TEXT_PATTERN = (10014, "32EBA289-3583-42C9-9C59-3B6D9A1E9B6A")


class UiTree:
    """The controls of one window at one moment. Use only on the COM thread that made it."""

    def __init__(self, hwnd: int, limit: int = 300) -> None:
        self.hwnd = hwnd
        self.elements: list[dict[str, object]] = []
        self.truncated = False
        self._scope = ComScope()
        self._pointers: list[object] = []
        try:
            self._read(limit)
        except BaseException:
            self._scope.close()
            raise

    def _read(self, limit: int) -> None:
        scope = self._scope
        with _uia_start:  # its first use on several threads at once makes some of them fail
            uia = scope.create(_CLSID_UI_AUTOMATION, _IID_UI_AUTOMATION, _CLSCTX_INPROC)
            if not _uia_ready:
                scope.fetch(uia, 5, (), what="GetRootElement")
                _uia_ready.append(True)
        com_call(uia, 59, (_INT,), 0, what="AutoSetFocus")  # else pressing a button takes the person's focus
        com_call(uia, 61, (ctypes.c_uint32,), _CONNECT_MS, what="ConnectionTimeout")
        com_call(uia, 63, (ctypes.c_uint32,), _ANSWER_MS, what="TransactionTimeout")
        root = scope.fetch(uia, 6, (_VP,), _VP(self.hwnd), what="ElementFromHandle")
        controls = scope.fetch(uia, 18, (), what="ControlViewCondition")
        cache = scope.fetch(uia, 20, (), what="CreateCacheRequest")
        for prop in _CACHED_PROPS:
            com_call(cache, 3, (_INT,), prop, what="AddProperty")
        found = scope.fetch(root, 8, (_INT, _VP, _VP), _SCOPE_DESCENDANTS, controls, cache, what="FindAllBuildCache")
        total = _INT()
        com_call(found, 3, (_VP,), ctypes.byref(total))
        for i in range(total.value):
            element = scope.fetch(found, 4, (_INT,), i)
            info = self._describe(element)
            if info is None:
                continue
            if len(self.elements) >= limit:
                self.truncated = True
                break
            self.elements.append(info)
            self._pointers.append(element)

    @staticmethod
    def _cached_int(element: object, index: int) -> int:
        out = _INT()
        com_call(element, index, (_VP,), ctypes.byref(out))
        return out.value

    @staticmethod
    def _cached_text(element: object, index: int) -> str:
        out = _VP()
        com_call(element, index, (_VP,), ctypes.byref(out))
        return take_bstr(out.value)

    def _describe(self, element: object) -> dict[str, object] | None:
        rect = RECT()
        com_call(element, 75, (_VP,), ctypes.byref(rect), what="CachedBoundingRectangle")
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0 or self._cached_int(element, 70):
            return None  # nothing a person could see
        role = CONTROL_TYPES.get(self._cached_int(element, 53), "unknown")
        name = self._cached_text(element, 55).strip()
        automation_id = self._cached_text(element, 61)
        password = bool(self._cached_int(element, 67))
        value = "" if password else self._cached_value(element)
        if not name and not value and not automation_id and role in {"pane", "group", "custom", "image", "text"}:
            return None  # layout containers only add noise
        info: dict[str, object] = {
            "role": role,
            "name": name[:200],
            "enabled": bool(self._cached_int(element, 60)),
            "screen": [rect.left, rect.top, width, height],
        }
        if automation_id:
            info["automation_id"] = automation_id
        if password:
            info["password"] = True
        elif value and value != name:
            info["value"] = value[:500]
        toggled = self._cached_state(element, _PROP_TOGGLED)
        if toggled is not None:
            info["checked"] = toggled == 1
        elif self._cached_state(element, _PROP_SELECTED):
            info["selected"] = True
        hwnd = _VP()
        com_call(element, 68, (_VP,), ctypes.byref(hwnd))
        if hwnd.value:
            info["hwnd"] = int(hwnd.value)
        return info

    @staticmethod
    def _cached_state(element: object, prop: int) -> int | None:
        """A tick or selection state, or None when the control has no such state."""
        var = VARIANT()
        com_call(element, 13, (_INT, _INT, _VP), prop, 1, ctypes.byref(var))
        state = {3: var.value & 0xFFFFFFFF, 11: var.value & 0xFFFF}.get(var.vt)
        lib("oleaut32").VariantClear(ctypes.byref(var))
        return state

    @staticmethod
    def _cached_value(element: object) -> str:
        var = VARIANT()
        com_call(element, 12, (_INT, _VP), _PROP_VALUE, ctypes.byref(var))
        if var.vt == 8:
            return take_bstr(var.value)
        lib("oleaut32").VariantClear(ctypes.byref(var))
        return ""

    def _pattern(self, scope: ComScope, element: object, pattern_id: int, iid: str) -> _VP | None:
        try:
            unknown = scope.fetch(element, 16, (_INT,), pattern_id, what="GetCurrentPattern")
            return scope.query(unknown, iid)
        except ComError:
            return None

    def is_alive(self, index: int) -> bool:
        """True while the control is still on screen. Also refreshes where it is and whether it is enabled."""
        rect, enabled = RECT(), _INT()
        try:
            com_call(self._pointers[index], 43, (_VP,), ctypes.byref(rect), what="CurrentBoundingRectangle")
            com_call(self._pointers[index], 28, (_VP,), ctypes.byref(enabled), what="CurrentIsEnabled")
        except ComError:
            return False
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return False
        self.elements[index].update(screen=[rect.left, rect.top, width, height], enabled=bool(enabled.value))
        return True

    def activate(self, index: int) -> str | None:
        """Press, tick, select or open a control. Returns how, or None if it offers no way."""
        with ComScope() as scope:
            for name, pattern_id, iid, method, argtypes, args in _CLICK_PATTERNS:
                pattern = self._pattern(scope, self._pointers[index], pattern_id, iid)
                if pattern is None:
                    continue
                try:
                    com_call(pattern, method, argtypes, *args, what=name)
                    return name
                except ComError as exc:
                    if exc.hresult == _UIA_TIMEOUT:
                        return name  # it arrived, but the app is still busy with it: never press twice
        return None

    def set_text(self, index: int, text: str, append: bool) -> str | None:
        """Write a field's value directly. Returns the value it then holds, or None if it cannot."""
        with ComScope() as scope:
            pattern = self._pattern(scope, self._pointers[index], *_VALUE_PATTERN)
            if pattern is None:
                return None
            read_only = _INT()
            com_call(pattern, 5, (_VP,), ctypes.byref(read_only))
            if read_only.value:
                return None
            if append:
                text = self._cached_text(pattern, 4) + text
            oleaut = lib("oleaut32")
            oleaut.SysAllocStringLen.argtypes = [ctypes.c_wchar_p, _UINT]
            oleaut.SysAllocStringLen.restype = _VP
            oleaut.SysFreeString.argtypes = [_VP]
            raw = oleaut.SysAllocStringLen(text, len(text.encode("utf-16-le")) // 2)
            try:
                com_call(pattern, 3, (_VP,), raw, what="SetValue")
            except ComError:
                return None
            finally:
                oleaut.SysFreeString(raw)
            return self._cached_text(pattern, 4)

    def read_text(self, index: int, limit: int = 20_000) -> str:
        """The full text a control holds right now: its value, else its document text, else its name."""
        if self.elements[index].get("password"):
            raise PermissionError("That is a password field, so it is not read")
        element = self._pointers[index]
        with ComScope() as scope:
            value = self._pattern(scope, element, *_VALUE_PATTERN)
            if value is not None:
                held = self._cached_text(value, 4)
                if held:
                    return held[:limit]
            text = self._pattern(scope, element, *_TEXT_PATTERN)
            if text is not None:
                whole, raw = scope.fetch(text, 7, (), what="DocumentRange"), _VP()
                com_call(whole, 12, (_INT, _VP), limit, ctypes.byref(raw), what="GetText")
                return take_bstr(raw.value)
        return "" if value is not None else self._cached_text(element, 23)  # CurrentName

    def close(self) -> None:
        self._pointers.clear()
        self._scope.close()
