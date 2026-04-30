"""
py2app build script for Vibe Coding Rings.

Usage:
    pip install py2app
    python setup.py py2app
    # Output: dist/Vibe Coding Rings.app
"""
import os
from setuptools import setup

APP = ["menubar.py"]

DATA_FILES = [
    ("static", [
        "static/index.html",
        "static/rings.js",
        "static/style.css",
    ]),
]


def _detect_dylibs() -> list[str]:
    """
    Discover libffi/libssl/libcrypto dylibs in the current environment.

    py2app's auto-detection can miss these on some setups (notably what was
    historically miniconda-based). This finds them in any of the common
    locations and only includes paths that actually exist. Returns an empty
    list when nothing is found, in which case py2app's recipes handle bundling.
    """
    candidates = [
        # Apple Silicon Homebrew
        "/opt/homebrew/opt/libffi/lib/libffi.8.dylib",
        "/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
        "/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib",
        # Plain Homebrew lib/
        "/opt/homebrew/lib/libffi.8.dylib",
        "/opt/homebrew/lib/libssl.3.dylib",
        "/opt/homebrew/lib/libcrypto.3.dylib",
        # Intel Homebrew
        "/usr/local/opt/libffi/lib/libffi.8.dylib",
        "/usr/local/opt/openssl@3/lib/libssl.3.dylib",
        "/usr/local/opt/openssl@3/lib/libcrypto.3.dylib",
        # Legacy miniconda
        "/opt/homebrew/Caskroom/miniconda/base/lib/libffi.8.dylib",
        "/opt/homebrew/Caskroom/miniconda/base/lib/libssl.3.dylib",
        "/opt/homebrew/Caskroom/miniconda/base/lib/libcrypto.3.dylib",
    ]
    seen: set[str] = set()
    found: list[str] = []
    for path in candidates:
        if os.path.exists(path):
            real = os.path.realpath(path)
            if real not in seen:
                seen.add(real)
                found.append(path)
    return found


OPTIONS = {
    "argv_emulation": False,
    "packages": [
        "fastapi",
        "uvicorn",
        "starlette",
        "anyio",
        "h11",
        "pydantic",
        "rumps",
    ],
    "excludes": ["tkinter", "test", "unittest", "distutils", "zmq", "numpy", "pandas", "scipy", "matplotlib"],
    "frameworks": _detect_dylibs(),
    "plist": {
        "LSUIElement": True,                          # menubar-only, no Dock icon
        "CFBundleName": "Vibe Coding Rings",
        "CFBundleDisplayName": "Vibe Coding Rings",
        "CFBundleIdentifier": "com.zxw1992.vibe-coding-rings",
        "CFBundleVersion": "1.3.0",
        "CFBundleShortVersionString": "1.3.0",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "MIT",
    },
}

setup(
    name="Vibe Coding Rings",
    app=APP,
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
