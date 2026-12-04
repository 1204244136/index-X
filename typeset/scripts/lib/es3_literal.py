"""Serialize Photoshop plan and text-patch data for ExtendScript."""
from __future__ import annotations

import re
from typing import Any

_ES3_RESERVED_WORDS = frozenset({
    "abstract", "boolean", "break", "byte", "case", "catch", "char", "class",
    "const", "continue", "debugger", "default", "delete", "do", "double",
    "else", "enum", "export", "extends", "false", "final", "finally", "float",
    "for", "function", "goto", "if", "implements", "import", "in",
    "instanceof", "int", "interface", "let", "long", "native", "new", "null",
    "package", "private", "protected", "public", "return", "short", "static",
    "super", "switch", "synchronized", "this", "throw", "throws", "transient",
    "true", "try", "typeof", "var", "void", "volatile", "while", "with",
    "yield",
})


def _es3_string(text: str) -> str:
    text = text.replace("\r\n", "\r").replace("\n", "\r")
    out = ['"']
    escapes = {'"': '\\"', "\\": "\\\\", "\r": "\\r", "\t": "\\t"}
    for char in text:
        code = ord(char)
        if char in escapes:
            out.append(escapes[char])
        elif code < 0x20 or char in "\u2028\u2029" or 0xD800 <= code <= 0xDFFF:
            out.append(f"\\u{code:04x}")
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def to_es3_literal(obj: Any, indent: int = 0) -> str:
    """Render JSON data, normalizing text line endings to Photoshop paragraph returns."""
    pad = "    " * indent
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, (int, float)):
        return repr(obj)
    if isinstance(obj, str):
        return _es3_string(obj)
    if isinstance(obj, list):
        if not obj:
            return "[]"
        if len(obj) <= 6 and all(isinstance(item, (int, float, str)) for item in obj):
            return "[" + ", ".join(to_es3_literal(item) for item in obj) + "]"
        items = [f"{pad}    {to_es3_literal(item, indent + 1)}" for item in obj]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = []
        for key, value in obj.items():
            key = str(key)
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or key in _ES3_RESERVED_WORDS:
                key = _es3_string(key)
            items.append(f"{pad}    {key}: {to_es3_literal(value, indent + 1)}")
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    raise TypeError(f"Unsupported type for ES3 literal: {type(obj)}")
