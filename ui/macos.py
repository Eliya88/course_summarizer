"""The few macOS calls Qt doesn't offer, made through the Objective-C runtime with ctypes
(no PyObjC dependency): whether the app has a Dock icon, and bringing it to the front.

The app is a menu bar app on a Mac: it has a Dock icon only while its window is open."""
from __future__ import annotations

import ctypes
import ctypes.util
import sys

_objc = None
REGULAR, ACCESSORY = 0, 1  # NSApplicationActivationPolicy: with a Dock icon / menu bar only


def _runtime():
    global _objc
    if _objc is None and sys.platform == "darwin":
        lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        lib.objc_getClass.restype = ctypes.c_void_p
        lib.objc_getClass.argtypes = [ctypes.c_char_p]
        lib.sel_registerName.restype = ctypes.c_void_p
        lib.sel_registerName.argtypes = [ctypes.c_char_p]
        _objc = lib
    return _objc


def _send(obj, selector: bytes, *args, argtypes=(), restype=ctypes.c_void_p):
    """objc_msgSend, cast to the exact signature (arm64 needs it: no varargs)."""
    lib = _runtime()
    fn = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(("objc_msgSend", lib))
    return fn(obj, lib.sel_registerName(selector), *args)


def _app():
    lib = _runtime()
    return _send(lib.objc_getClass(b"NSApplication"), b"sharedApplication") if lib else None


def show_in_dock(visible: bool) -> None:
    """A Dock icon (and Cmd-Tab entry) while the window is open; none while it lives in the menu bar."""
    app = _app()
    if app:
        _send(app, b"setActivationPolicy:", REGULAR if visible else ACCESSORY,
              argtypes=(ctypes.c_long,), restype=ctypes.c_bool)


def bring_to_front() -> None:
    app = _app()
    if app:
        _send(app, b"activateIgnoringOtherApps:", True, argtypes=(ctypes.c_bool,), restype=None)
