"""Hermetic Starlark-Core VM for ADR-0007 S0 reflex execution.

Zero external runtime dependencies, zero `Any`, and NO Python `eval`/`exec`/`compile`.
Implements a custom lexer, recursive-descent parser, static recursion checker, fuel/heap/host
budgets, lazy RGBA frame caching, and governed taint/policy/receipt enforcement.
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from .native_reflex_ext import (
    WASM_MAX_BINARY_BYTES,
    WASM_MAX_FUEL,
    WASM_MAX_MEMORY_PAGES,
    WASM_MAX_STACK_DEPTH,
    wasm_run_i64,
    wasm_validate_bytes,
)
from .policy import SecurityPolicy, redact_sensitive_text
from .reflex_core import FrameToken, Rect
from .taint_firewall import (
    TaintedValue,
    TaintFirewall,
    join_taint,
    tag_visual_taint,
)

HARD_MAX_INSTRUCTIONS = 2_000_000
_CANON_NAN = float("nan")

_FORBIDDEN_KEYWORDS: frozenset[str] = frozenset(
    {
        "while",
        "import",
        "from",
        "lambda",
        "class",
        "try",
        "except",
        "finally",
        "with",
        "global",
        "nonlocal",
        "yield",
        "async",
        "await",
        "del",
        "raise",
        "assert",
    }
)
_FORBIDDEN_BUILTINS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "input",
        "__import__",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "breakpoint",
        "time",
        "clock",
        "random",
        "os",
        "sys",
    }
)
_TAINTED_HOST_SINKS: dict[str, str] = {
    "desktop.key": "credentials",
    "desktop.navigate": "outbound_send",
    "desktop.script": "shell",
}


ExecutionMode = Literal["fast", "governed"]


class ReflexVmError(Exception):
    """Typed error raised by the Starlark-Core VM with machine-readable code."""

    def __init__(self, code: str, message: str, line: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = line


@dataclass(frozen=True)
class FuelBudget:
    """Resource caps enforced throughout Starlark-Core VM execution."""

    max_instructions: int = 250_000
    max_heap_bytes: int = 8 * 1024 * 1024
    max_host_calls: int = 512
    max_wall_ms: int = 10_000
    max_source_bytes: int = 65_536

    def effective_instructions(self) -> int:
        return max(1, min(HARD_MAX_INSTRUCTIONS, int(self.max_instructions)))


@dataclass(frozen=True)
class VmRunResult:
    """Deterministic result and metering telemetry from executing a Starlark-Core program."""

    value: object
    instructions_used: int
    host_calls: int
    heap_bytes: int
    frame_captures: int
    elapsed_ms: float
    execution_mode: ExecutionMode
    receipts: list[dict[str, object]] = field(default_factory=list)
    taint_violations: list[str] = field(default_factory=list)


class StarlarkHost(Protocol):
    """Host capability interface exposed to Starlark-Core scripts."""

    def capture_frame(self) -> tuple[FrameToken, bytes]: ...

    def vision_pixel(self, rgba: bytes, token: FrameToken, x: int, y: int) -> tuple[int, int, int, int]: ...

    def vision_ssim(self, rgba: bytes, token: FrameToken, rect: Rect) -> float: ...

    def vision_diff_rects(self, rgba: bytes, token: FrameToken) -> list[dict[str, float]]: ...

    def vision_crop_dhash(self, rgba: bytes, token: FrameToken, rect: Rect) -> int: ...

    def spatial_find(self, query: str, role: str | None = None) -> dict[str, object] | None: ...

    def spatial_hit_test(self, x: float, y: float) -> dict[str, object] | None: ...

    def desktop_click(self, x: float, y: float, button: str = "left") -> dict[str, object]: ...

    def desktop_path(self, points: Sequence[tuple[float, float]], style: str = "min_jerk") -> dict[str, object]: ...

    def desktop_type(self, text: str) -> dict[str, object]: ...

    def desktop_key(self, chord: str) -> dict[str, object]: ...

    def desktop_settle(self, quiet_ms: float = 120.0) -> dict[str, object]: ...

    def swarm_cursor(self, cursor_id: str) -> dict[str, object]: ...

    def swarm_relay_push(self, channel: str, val: object) -> bool: ...

    def swarm_relay_pull(self, channel: str) -> object: ...

    def ground_box(self, rgba: bytes, token: FrameToken, query: str) -> dict[str, object] | None: ...

    def ground_boxes(self, rgba: bytes, token: FrameToken, queries: Sequence[str]) -> list[dict[str, object] | None]: ...

    def ground_verify(self, rgba: bytes, token: FrameToken, predicate: str) -> dict[str, object]: ...


class InMemoryStarlarkHost:
    """Deterministic in-memory host adapter for testing Starlark-Core scripts offline."""

    def __init__(
        self,
        *,
        width: int = 64,
        height: int = 64,
        rgba: bytes | None = None,
        boxes: Mapping[str, dict[str, object]] | None = None,
        verify_map: Mapping[str, bool] | None = None,
        spatial_nodes: Sequence[dict[str, object]] = (),
        read_texts: Mapping[str, str] | None = None,
    ) -> None:
        self.width = width
        self.height = height
        self._rgba = rgba if rgba is not None else (b"\x20\x40\x60\xff" * (width * height))
        self._seq = 0
        self.capture_count = 0
        self.actions: list[dict[str, object]] = []
        self._boxes = dict(boxes or {})
        self._verify_map = dict(verify_map or {})
        self._spatial_nodes = list(spatial_nodes)
        self._read_texts = dict(read_texts or {})
        self._relay: dict[str, list[object]] = {}

    def capture_frame(self) -> tuple[FrameToken, bytes]:
        self._seq += 1
        self.capture_count += 1
        return FrameToken(f"tok_{self._seq}", self._seq, self.width, self.height, 60.0), self._rgba

    def vision_pixel(self, rgba: bytes, token: FrameToken, x: int, y: int) -> tuple[int, int, int, int]:
        cx = max(0, min(token.width - 1, int(x)))
        cy = max(0, min(token.height - 1, int(y)))
        idx = (cy * token.width + cx) * 4
        if idx + 4 <= len(rgba):
            return (rgba[idx], rgba[idx + 1], rgba[idx + 2], rgba[idx + 3])
        return (0, 0, 0, 255)

    def vision_ssim(self, rgba: bytes, token: FrameToken, rect: Rect) -> float:
        return 1.0

    def vision_diff_rects(self, rgba: bytes, token: FrameToken) -> list[dict[str, float]]:
        return []

    def vision_crop_dhash(self, rgba: bytes, token: FrameToken, rect: Rect) -> int:
        return int(rect.x + rect.y + rect.w + rect.h) & 0xFFFF_FFFF_FFFF_FFFF

    def spatial_find(self, query: str, role: str | None = None) -> dict[str, object] | None:
        q = query.lower()
        for node in self._spatial_nodes:
            name = str(node.get("name", "")).lower()
            nrole = str(node.get("role", "")).lower()
            if q in name and (role is None or role.lower() == nrole):
                return dict(node)
        return None

    def spatial_hit_test(self, x: float, y: float) -> dict[str, object] | None:
        for node in self._spatial_nodes:
            nx = float(str(node.get("x", 0.0)))
            ny = float(str(node.get("y", 0.0)))
            nw = float(str(node.get("w", 0.0)))
            nh = float(str(node.get("h", 0.0)))
            if nx <= x <= nx + nw and ny <= y <= ny + nh:
                return dict(node)
        return None

    def desktop_click(self, x: float, y: float, button: str = "left") -> dict[str, object]:
        ev: dict[str, object] = {"op": "click", "x": x, "y": y, "button": button}
        self.actions.append(ev)
        return {"ok": True, **ev}

    def desktop_path(self, points: Sequence[tuple[float, float]], style: str = "min_jerk") -> dict[str, object]:
        ev: dict[str, object] = {"op": "path", "points": list(points), "style": style}
        self.actions.append(ev)
        return {"ok": True, **ev}

    def desktop_type(self, text: str) -> dict[str, object]:
        ev: dict[str, object] = {"op": "type", "text": text}
        self.actions.append(ev)
        return {"ok": True, **ev}

    def desktop_key(self, chord: str) -> dict[str, object]:
        ev: dict[str, object] = {"op": "key", "chord": chord}
        self.actions.append(ev)
        return {"ok": True, **ev}

    def desktop_settle(self, quiet_ms: float = 120.0) -> dict[str, object]:
        ev: dict[str, object] = {"op": "settle", "quiet_ms": quiet_ms}
        self.actions.append(ev)
        return {"ok": True, "quiet_ms": quiet_ms}

    def swarm_cursor(self, cursor_id: str) -> dict[str, object]:
        return {"id": cursor_id, "x": 0.0, "y": 0.0}

    def swarm_relay_push(self, channel: str, val: object) -> bool:
        self._relay.setdefault(channel, []).append(val)
        return True

    def swarm_relay_pull(self, channel: str) -> object:
        q = self._relay.get(channel)
        if q:
            return q.pop(0)
        return None

    def ground_box(self, rgba: bytes, token: FrameToken, query: str) -> dict[str, object] | None:
        hit = self._boxes.get(query)
        return dict(hit) if hit is not None else None

    def ground_boxes(self, rgba: bytes, token: FrameToken, queries: Sequence[str]) -> list[dict[str, object] | None]:
        return [self.ground_box(rgba, token, q) for q in queries]

    def ground_verify(self, rgba: bytes, token: FrameToken, predicate: str) -> dict[str, object]:
        ok = self._verify_map.get(predicate, False)
        ev_text = self._read_texts.get(predicate, "verified" if ok else "not_matched")
        return {"passed": ok, "score": 0.95 if ok else 0.1, "evidence": ev_text}


# ---- Canonical numeric/value helpers ----


def _canon_float(value: float) -> float:
    return _CANON_NAN if math.isnan(value) else float(value)


def _sorted_dict(pairs: Sequence[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in sorted(pairs, key=lambda kv: kv[0]):
        out[k] = v
    return out


def _estimate_size(value: object) -> int:
    if value is None or isinstance(value, bool):
        return 8
    if isinstance(value, (int, float)):
        return 16
    if isinstance(value, str):
        return 32 + len(value.encode("utf-8", errors="ignore"))
    if isinstance(value, (list, tuple)):
        return 32 + sum(_estimate_size(v) for v in value)
    if isinstance(value, dict):
        return 48 + sum(len(str(k)) + 16 + _estimate_size(v) for k, v in value.items())
    return 32


# ---- Lexer ----


@dataclass(frozen=True)
class _Tok:
    kind: str
    value: str
    line: int


_TWO_CHAR_OPS = frozenset({"==", "!=", "<=", ">=", "//", "**", "+=", "-=", "*=", "/="})
_SINGLE_CHAR_TOK = frozenset({"+", "-", "*", "/", "%", "=", "<", ">", "(", ")", "[", "]", "{", "}", ",", ":", "."})
_KEYWORDS = frozenset({"def", "return", "if", "elif", "else", "for", "in", "break", "continue", "and", "or", "not", "True", "False", "None", "pass"})


def _tokenize(source: str) -> list[_Tok]:
    tokens: list[_Tok] = []
    indent_stack = [0]
    lines = source.splitlines()
    paren_depth = 0
    for line_no, raw_line in enumerate(lines, start=1):
        # Skip blank and pure comment lines
        stripped = raw_line.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        if "\t" in raw_line[: len(raw_line) - len(stripped)]:
            raise ReflexVmError("syntax_error", "Tabs are not permitted for indentation", line_no)
        if paren_depth == 0:
            indent = len(raw_line) - len(stripped)
            if indent > indent_stack[-1]:
                indent_stack.append(indent)
                tokens.append(_Tok("INDENT", "", line_no))
            while indent < indent_stack[-1]:
                indent_stack.pop()
                tokens.append(_Tok("DEDENT", "", line_no))
            if indent != indent_stack[-1]:
                raise ReflexVmError("syntax_error", "Inconsistent indentation", line_no)

        i = len(raw_line) - len(stripped)
        n = len(raw_line)
        while i < n:
            ch = raw_line[i]
            if ch in {" ", "\t", "\r"}:
                i += 1
                continue
            if ch == "#":
                break
            if ch in {'"', "'"}:
                quote = ch
                i += 1
                buf: list[str] = []
                closed = False
                while i < n:
                    c = raw_line[i]
                    if c == "\\" and i + 1 < n:
                        nxt = raw_line[i + 1]
                        esc = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}.get(nxt, nxt)
                        buf.append(esc)
                        i += 2
                        continue
                    if c == quote:
                        i += 1
                        closed = True
                        break
                    buf.append(c)
                    i += 1
                if not closed:
                    raise ReflexVmError("syntax_error", "Unterminated string literal", line_no)
                tokens.append(_Tok("STR", "".join(buf), line_no))
                continue
            if ch.isdigit():
                start = i
                is_float = False
                while i < n and raw_line[i].isdigit():
                    i += 1
                if i < n and raw_line[i] == "." and i + 1 < n and raw_line[i + 1].isdigit():
                    is_float = True
                    i += 1
                    while i < n and raw_line[i].isdigit():
                        i += 1
                tokens.append(_Tok("FLOAT" if is_float else "INT", raw_line[start:i], line_no))
                continue
            if ch.isalpha() or ch == "_":
                start = i
                while i < n and (raw_line[i].isalnum() or raw_line[i] == "_"):
                    i += 1
                word = raw_line[start:i]
                if word in _FORBIDDEN_KEYWORDS:
                    raise ReflexVmError("security_error", f"Forbidden keyword {word!r}", line_no)
                if word in _KEYWORDS:
                    tokens.append(_Tok("KW", word, line_no))
                else:
                    tokens.append(_Tok("NAME", word, line_no))
                continue
            if i + 1 < n and raw_line[i : i + 2] in _TWO_CHAR_OPS:
                tokens.append(_Tok("OP", raw_line[i : i + 2], line_no))
                i += 2
                continue
            if ch in _SINGLE_CHAR_TOK:
                if ch in {"(", "[", "{"}:
                    paren_depth += 1
                elif ch in {")", "]", "}"}:
                    paren_depth = max(0, paren_depth - 1)
                tokens.append(_Tok("OP", ch, line_no))
                i += 1
                continue
            raise ReflexVmError("syntax_error", f"Unexpected character {ch!r}", line_no)
        if paren_depth == 0:
            tokens.append(_Tok("NEWLINE", "", line_no))
    while len(indent_stack) > 1:
        indent_stack.pop()
        tokens.append(_Tok("DEDENT", "", len(lines) + 1))
    tokens.append(_Tok("EOF", "", len(lines) + 1))
    return tokens


# ---- Minimal typed AST ----


@dataclass(frozen=True)
class _Expr:
    line: int


@dataclass(frozen=True)
class _Lit(_Expr):
    value: None | bool | int | float | str


@dataclass(frozen=True)
class _Name(_Expr):
    ident: str


@dataclass(frozen=True)
class _ListExpr(_Expr):
    items: tuple[_Expr, ...]


@dataclass(frozen=True)
class _TupleExpr(_Expr):
    items: tuple[_Expr, ...]


@dataclass(frozen=True)
class _DictExpr(_Expr):
    entries: tuple[tuple[_Expr, _Expr], ...]


@dataclass(frozen=True)
class _Attr(_Expr):
    obj: _Expr
    name: str


@dataclass(frozen=True)
class _Subscript(_Expr):
    obj: _Expr
    index: _Expr


@dataclass(frozen=True)
class _Call(_Expr):
    func: _Expr
    args: tuple[_Expr, ...]
    kwargs: tuple[tuple[str, _Expr], ...]


@dataclass(frozen=True)
class _Unary(_Expr):
    op: str
    operand: _Expr


@dataclass(frozen=True)
class _Binary(_Expr):
    op: str
    left: _Expr
    right: _Expr


@dataclass(frozen=True)
class _Stmt:
    line: int


@dataclass(frozen=True)
class _ExprStmt(_Stmt):
    expr: _Expr


@dataclass(frozen=True)
class _Assign(_Stmt):
    target: _Expr
    op: str
    value: _Expr


@dataclass(frozen=True)
class _If(_Stmt):
    branches: tuple[tuple[_Expr, tuple[_Stmt, ...]], ...]
    else_body: tuple[_Stmt, ...]


@dataclass(frozen=True)
class _For(_Stmt):
    var: str
    iterable: _Expr
    body: tuple[_Stmt, ...]


@dataclass(frozen=True)
class _Def(_Stmt):
    name: str
    params: tuple[str, ...]
    body: tuple[_Stmt, ...]


@dataclass(frozen=True)
class _Return(_Stmt):
    value: _Expr | None


@dataclass(frozen=True)
class _Break(_Stmt):
    pass


@dataclass(frozen=True)
class _Continue(_Stmt):
    pass


@dataclass(frozen=True)
class _Pass(_Stmt):
    pass


# ---- Recursive-descent parser ----


class _Parser:
    def __init__(self, tokens: list[_Tok]) -> None:
        self._toks = tokens
        self._pos = 0

    def _peek(self, offset: int = 0) -> _Tok:
        idx = self._pos + offset
        if idx >= len(self._toks):
            return self._toks[-1]
        return self._toks[idx]

    def _advance(self) -> _Tok:
        tok = self._peek()
        if self._pos < len(self._toks) - 1:
            self._pos += 1
        return tok

    def _match(self, kind: str, value: str | None = None) -> bool:
        tok = self._peek()
        if tok.kind == kind and (value is None or tok.value == value):
            self._advance()
            return True
        return False

    def _expect(self, kind: str, value: str | None = None) -> _Tok:
        tok = self._peek()
        if tok.kind != kind or (value is not None and tok.value != value):
            want = value if value is not None else kind
            raise ReflexVmError("syntax_error", f"Expected {want!r}, got {tok.kind}:{tok.value!r}", tok.line)
        return self._advance()

    def parse_program(self) -> tuple[_Stmt, ...]:
        stmts: list[_Stmt] = []
        while self._peek().kind != "EOF":
            while self._match("NEWLINE"):
                pass
            if self._peek().kind == "EOF":
                break
            stmts.append(self._parse_stmt())
        return tuple(stmts)

    def _parse_block(self) -> tuple[_Stmt, ...]:
        self._expect("NEWLINE")
        self._expect("INDENT")
        stmts: list[_Stmt] = []
        while self._peek().kind not in {"DEDENT", "EOF"}:
            while self._match("NEWLINE"):
                pass
            if self._peek().kind in {"DEDENT", "EOF"}:
                break
            stmts.append(self._parse_stmt())
        self._expect("DEDENT")
        return tuple(stmts)

    def _parse_stmt(self) -> _Stmt:
        tok = self._peek()
        if tok.kind == "KW":
            if tok.value == "if":
                return self._parse_if()
            if tok.value == "for":
                return self._parse_for()
            if tok.value == "def":
                return self._parse_def()
            if tok.value == "return":
                self._advance()
                val: _Expr | None = None
                if self._peek().kind not in {"NEWLINE", "EOF"}:
                    val = self._parse_expr()
                self._consume_line_end()
                return _Return(tok.line, val)
            if tok.value == "break":
                self._advance()
                self._consume_line_end()
                return _Break(tok.line)
            if tok.value == "continue":
                self._advance()
                self._consume_line_end()
                return _Continue(tok.line)
            if tok.value == "pass":
                self._advance()
                self._consume_line_end()
                return _Pass(tok.line)

        expr = self._parse_expr()
        if self._peek().kind == "OP" and self._peek().value in {"=", "+=", "-=", "*=", "/="}:
            op = self._advance().value
            val_expr = self._parse_expr()
            self._consume_line_end()
            return _Assign(tok.line, expr, op, val_expr)
        self._consume_line_end()
        return _ExprStmt(tok.line, expr)

    def _consume_line_end(self) -> None:
        if self._peek().kind == "NEWLINE":
            self._advance()
        elif self._peek().kind != "EOF":
            tok = self._peek()
            raise ReflexVmError("syntax_error", f"Unexpected token {tok.value!r} at end of statement", tok.line)

    def _parse_if(self) -> _If:
        start = self._expect("KW", "if")
        cond = self._parse_expr()
        self._expect("OP", ":")
        body = self._parse_block()
        branches: list[tuple[_Expr, tuple[_Stmt, ...]]] = [(cond, body)]
        while self._match("KW", "elif"):
            econd = self._parse_expr()
            self._expect("OP", ":")
            ebody = self._parse_block()
            branches.append((econd, ebody))
        else_body: tuple[_Stmt, ...] = ()
        if self._match("KW", "else"):
            self._expect("OP", ":")
            else_body = self._parse_block()
        return _If(start.line, tuple(branches), else_body)

    def _parse_for(self) -> _For:
        start = self._expect("KW", "for")
        var = self._expect("NAME").value
        self._expect("KW", "in")
        iterable = self._parse_expr()
        self._expect("OP", ":")
        body = self._parse_block()
        return _For(start.line, var, iterable, body)

    def _parse_def(self) -> _Def:
        start = self._expect("KW", "def")
        name = self._expect("NAME").value
        if name.startswith("__"):
            raise ReflexVmError("security_error", f"Dunder function name {name!r} is forbidden", start.line)
        self._expect("OP", "(")
        params: list[str] = []
        if not self._match("OP", ")"):
            while True:
                p = self._expect("NAME").value
                params.append(p)
                if not self._match("OP", ","):
                    break
                if self._peek().kind == "OP" and self._peek().value == ")":
                    break
            self._expect("OP", ")")
        self._expect("OP", ":")
        body = self._parse_block()
        return _Def(start.line, name, tuple(params), body)

    def _parse_expr(self) -> _Expr:
        return self._parse_or()

    def _parse_or(self) -> _Expr:
        left = self._parse_and()
        while self._match("KW", "or"):
            right = self._parse_and()
            left = _Binary(left.line, "or", left, right)
        return left

    def _parse_and(self) -> _Expr:
        left = self._parse_not()
        while self._match("KW", "and"):
            right = self._parse_not()
            left = _Binary(left.line, "and", left, right)
        return left

    def _parse_not(self) -> _Expr:
        if self._peek().kind == "KW" and self._peek().value == "not":
            tok = self._advance()
            return _Unary(tok.line, "not", self._parse_not())
        return self._parse_cmp()

    def _parse_cmp(self) -> _Expr:
        left = self._parse_add()
        while True:
            tok = self._peek()
            if tok.kind == "OP" and tok.value in {"==", "!=", "<", "<=", ">", ">="}:
                op = self._advance().value
                left = _Binary(left.line, op, left, self._parse_add())
            elif tok.kind == "KW" and tok.value == "in":
                self._advance()
                left = _Binary(left.line, "in", left, self._parse_add())
            elif tok.kind == "KW" and tok.value == "not" and self._peek(1).kind == "KW" and self._peek(1).value == "in":
                self._advance()
                self._advance()
                left = _Binary(left.line, "not in", left, self._parse_add())
            else:
                break
        return left

    def _parse_add(self) -> _Expr:
        left = self._parse_mul()
        while self._peek().kind == "OP" and self._peek().value in {"+", "-"}:
            op = self._advance().value
            left = _Binary(left.line, op, left, self._parse_mul())
        return left

    def _parse_mul(self) -> _Expr:
        left = self._parse_unary()
        while self._peek().kind == "OP" and self._peek().value in {"*", "/", "//", "%"}:
            op = self._advance().value
            left = _Binary(left.line, op, left, self._parse_unary())
        return left

    def _parse_unary(self) -> _Expr:
        if self._peek().kind == "OP" and self._peek().value in {"-", "+"}:
            tok = self._advance()
            return _Unary(tok.line, tok.value, self._parse_unary())
        return self._parse_power()

    def _parse_power(self) -> _Expr:
        left = self._parse_postfix()
        if self._match("OP", "**"):
            return _Binary(left.line, "**", left, self._parse_unary())
        return left

    def _parse_postfix(self) -> _Expr:
        expr = self._parse_primary()
        while True:
            if self._match("OP", "."):
                attr_tok = self._expect("NAME")
                if attr_tok.value.startswith("__"):
                    raise ReflexVmError(
                        "security_error",
                        f"Dunder attribute access {attr_tok.value!r} is forbidden",
                        attr_tok.line,
                    )
                expr = _Attr(attr_tok.line, expr, attr_tok.value)
            elif self._match("OP", "["):
                idx = self._parse_expr()
                self._expect("OP", "]")
                expr = _Subscript(expr.line, expr, idx)
            elif self._match("OP", "("):
                args: list[_Expr] = []
                kwargs: list[tuple[str, _Expr]] = []
                if not self._match("OP", ")"):
                    while True:
                        if self._peek().kind == "NAME" and self._peek(1).kind == "OP" and self._peek(1).value == "=":
                            k = self._advance().value
                            self._advance()
                            kwargs.append((k, self._parse_expr()))
                        else:
                            args.append(self._parse_expr())
                        if not self._match("OP", ","):
                            break
                        if self._peek().kind == "OP" and self._peek().value == ")":
                            break
                    self._expect("OP", ")")
                expr = _Call(expr.line, expr, tuple(args), tuple(kwargs))
            else:
                break
        return expr

    def _parse_primary(self) -> _Expr:
        tok = self._peek()
        if tok.kind == "INT":
            self._advance()
            return _Lit(tok.line, int(tok.value))
        if tok.kind == "FLOAT":
            self._advance()
            return _Lit(tok.line, _canon_float(float(tok.value)))
        if tok.kind == "STR":
            self._advance()
            return _Lit(tok.line, tok.value)
        if tok.kind == "KW" and tok.value in {"True", "False", "None"}:
            self._advance()
            val: None | bool = None if tok.value == "None" else (tok.value == "True")
            return _Lit(tok.line, val)
        if tok.kind == "NAME":
            self._advance()
            if tok.value.startswith("__"):
                raise ReflexVmError("security_error", f"Dunder name {tok.value!r} is forbidden", tok.line)
            if tok.value in _FORBIDDEN_BUILTINS:
                raise ReflexVmError("security_error", f"Forbidden builtin {tok.value!r}", tok.line)
            return _Name(tok.line, tok.value)
        if self._match("OP", "("):
            if self._match("OP", ")"):
                return _TupleExpr(tok.line, ())
            first = self._parse_expr()
            if self._match("OP", ","):
                items = [first]
                if not self._match("OP", ")"):
                    while True:
                        items.append(self._parse_expr())
                        if not self._match("OP", ","):
                            break
                        if self._peek().kind == "OP" and self._peek().value == ")":
                            break
                    self._expect("OP", ")")
                return _TupleExpr(tok.line, tuple(items))
            self._expect("OP", ")")
            return first
        if self._match("OP", "["):
            items = []
            if not self._match("OP", "]"):
                while True:
                    items.append(self._parse_expr())
                    if not self._match("OP", ","):
                        break
                    if self._peek().kind == "OP" and self._peek().value == "]":
                        break
                self._expect("OP", "]")
            return _ListExpr(tok.line, tuple(items))
        if self._match("OP", "{"):
            entries: list[tuple[_Expr, _Expr]] = []
            if not self._match("OP", "}"):
                while True:
                    k = self._parse_expr()
                    self._expect("OP", ":")
                    v = self._parse_expr()
                    entries.append((k, v))
                    if not self._match("OP", ","):
                        break
                    if self._peek().kind == "OP" and self._peek().value == "}":
                        break
                self._expect("OP", "}")
            return _DictExpr(tok.line, tuple(entries))
        raise ReflexVmError("syntax_error", f"Unexpected token {tok.kind}:{tok.value!r}", tok.line)


# ---- Static call-graph recursion rejection ----


def _collect_calls_in_expr(expr: _Expr, out: set[str]) -> None:
    if isinstance(expr, _Call):
        if isinstance(expr.func, _Name):
            out.add(expr.func.ident)
        _collect_calls_in_expr(expr.func, out)
        for a in expr.args:
            _collect_calls_in_expr(a, out)
        for _k, v in expr.kwargs:
            _collect_calls_in_expr(v, out)
    elif isinstance(expr, _Binary):
        _collect_calls_in_expr(expr.left, out)
        _collect_calls_in_expr(expr.right, out)
    elif isinstance(expr, _Unary):
        _collect_calls_in_expr(expr.operand, out)
    elif isinstance(expr, (_ListExpr, _TupleExpr)):
        for it in expr.items:
            _collect_calls_in_expr(it, out)
    elif isinstance(expr, _DictExpr):
        for k, v in expr.entries:
            _collect_calls_in_expr(k, out)
            _collect_calls_in_expr(v, out)
    elif isinstance(expr, _Attr):
        _collect_calls_in_expr(expr.obj, out)
    elif isinstance(expr, _Subscript):
        _collect_calls_in_expr(expr.obj, out)
        _collect_calls_in_expr(expr.index, out)


def _collect_calls_in_stmts(stmts: Sequence[_Stmt], out: set[str]) -> None:
    for st in stmts:
        if isinstance(st, _ExprStmt):
            _collect_calls_in_expr(st.expr, out)
        elif isinstance(st, _Assign):
            _collect_calls_in_expr(st.value, out)
            _collect_calls_in_expr(st.target, out)
        elif isinstance(st, _If):
            for cond, body in st.branches:
                _collect_calls_in_expr(cond, out)
                _collect_calls_in_stmts(body, out)
            _collect_calls_in_stmts(st.else_body, out)
        elif isinstance(st, _For):
            _collect_calls_in_expr(st.iterable, out)
            _collect_calls_in_stmts(st.body, out)
        elif isinstance(st, _Return) and st.value is not None:
            _collect_calls_in_expr(st.value, out)
        elif isinstance(st, _Def):
            _collect_calls_in_stmts(st.body, out)


def _check_no_recursion(stmts: Sequence[_Stmt]) -> None:
    defs: dict[str, _Def] = {}
    for st in stmts:
        if isinstance(st, _Def):
            defs[st.name] = st
    graph: dict[str, set[str]] = {}
    for name, fn in defs.items():
        called: set[str] = set()
        _collect_calls_in_stmts(fn.body, called)
        graph[name] = {c for c in called if c in defs}

    # 3-color DFS: 0=unvisited, 1=visiting, 2=done
    color: dict[str, int] = {}

    def _dfs(node: str) -> None:
        color[node] = 1
        for nxt in graph.get(node, ()):
            if color.get(nxt, 0) == 1:
                raise ReflexVmError(
                    "recursion_error",
                    f"Recursion is forbidden in Starlark-Core ({node} -> {nxt})",
                    defs[node].line,
                )
            if color.get(nxt, 0) == 0:
                _dfs(nxt)
        color[node] = 2

    for name in defs:
        if color.get(name, 0) == 0:
            _dfs(name)


# ---- Control flow signals ----


class _ReturnSig(Exception):
    def __init__(self, value: object, taints: tuple[TaintedValue, ...]) -> None:
        self.value = value
        self.taints = taints


class _BreakSig(Exception):
    pass


class _ContinueSig(Exception):
    pass


@dataclass(frozen=True)
class _Cell:
    value: object
    taints: tuple[TaintedValue, ...] = ()


def _merge_taints(*groups: tuple[TaintedValue, ...]) -> tuple[TaintedValue, ...]:
    merged: list[TaintedValue] = []
    seen: set[tuple[str, str]] = set()
    for grp in groups:
        for t in grp:
            key = (t.origin, t.value)
            if key not in seen:
                seen.add(key)
                merged.append(t)
    return tuple(merged)


# ---- Fuel-metered AST evaluator ----


class StarlarkVm:
    """Hermetic fuel-metered Starlark-Core virtual machine."""

    def __init__(
        self,
        host: StarlarkHost | None = None,
        *,
        firewall: TaintFirewall | None = None,
        policy: SecurityPolicy | None = None,
        actor_id: str = "reflex_vm",
        execution_mode: ExecutionMode = "governed",
    ) -> None:
        self.host: StarlarkHost = host if host is not None else InMemoryStarlarkHost()
        self.firewall: TaintFirewall = firewall if firewall is not None else TaintFirewall()
        self.policy: SecurityPolicy = policy if policy is not None else SecurityPolicy()
        self.actor_id = actor_id
        self.execution_mode: ExecutionMode = execution_mode

    def run(
        self,
        source: str,
        *,
        globals_in: Mapping[str, object] | None = None,
        budget: FuelBudget | None = None,
        execution_mode: ExecutionMode | None = None,
    ) -> VmRunResult:
        b = budget if budget is not None else FuelBudget()
        mode: ExecutionMode = execution_mode if execution_mode is not None else self.execution_mode
        src_bytes = len(source.encode("utf-8"))
        if src_bytes > b.max_source_bytes:
            raise ReflexVmError(
                "source_too_large",
                f"Source ({src_bytes} bytes) exceeds max_source_bytes ({b.max_source_bytes})",
            )

        t0 = time.monotonic()
        tokens = _tokenize(source)
        stmts = _Parser(tokens).parse_program()
        _check_no_recursion(stmts)

        max_insns = b.effective_instructions()
        insns = 0
        host_calls = 0
        heap_bytes = 0
        frame_captures = 0
        cached_frame: tuple[FrameToken, bytes] | None = None
        receipts: list[dict[str, object]] = []
        taint_violations: list[str] = []
        defs: dict[str, _Def] = {}
        env: dict[str, _Cell] = {}
        if globals_in:
            for k, v in globals_in.items():
                env[str(k)] = _Cell(v)
                heap_bytes += _estimate_size(v)

        def _tick(line: int) -> None:
            nonlocal insns
            insns += 1
            if insns > max_insns:
                raise ReflexVmError("fuel_exhausted", f"Instruction limit ({max_insns}) exceeded", line)
            if (time.monotonic() - t0) * 1000.0 > b.max_wall_ms:
                raise ReflexVmError("wall_timeout", f"Wall timeout ({b.max_wall_ms} ms) exceeded", line)

        def _charge_heap(val: object, line: int) -> None:
            nonlocal heap_bytes
            heap_bytes += _estimate_size(val)
            if heap_bytes > b.max_heap_bytes:
                raise ReflexVmError("heap_exhausted", f"Heap budget ({b.max_heap_bytes} bytes) exceeded", line)

        def _get_frame() -> tuple[FrameToken, bytes]:
            nonlocal cached_frame, frame_captures
            if cached_frame is None:
                cached_frame = self.host.capture_frame()
                frame_captures += 1
            return cached_frame

        def _invalidate_frame() -> None:
            nonlocal cached_frame
            cached_frame = None

        def _check_host_budget(line: int) -> None:
            nonlocal host_calls
            host_calls += 1
            if host_calls > b.max_host_calls:
                raise ReflexVmError("host_calls_exhausted", f"Host call limit ({b.max_host_calls}) exceeded", line)

        def _govern_desktop_call(
            op_name: str,
            arg_cells: Sequence[_Cell],
            line: int,
        ) -> None:
            all_taints = _merge_taints(*(c.taints for c in arg_cells))
            action_class = _TAINTED_HOST_SINKS.get(op_name, "ui_input")
            if all_taints and op_name in _TAINTED_HOST_SINKS:
                worst = join_taint(all_taints)
                msg = f"Tainted value ({worst.trust.value} from {worst.origin}) blocked at {op_name}"
                taint_violations.append(msg)
                receipts.append({"op": op_name, "allowed": False, "reason": "taint_blocked", "mode": mode})
                raise ReflexVmError("taint_blocked", msg, line)

            if self.policy.block_destructive and op_name == "desktop.key" and arg_cells:
                chord = str(arg_cells[0].value).lower()
                if chord in {"ctrl+alt+del", "alt+f4"}:
                    raise ReflexVmError("security_error", f"Destructive chord {chord!r} blocked", line)

            dec = self.firewall.evaluate(
                self.actor_id,
                action_class=action_class,
                tainted_inputs=all_taints,
            )
            if not dec.allowed:
                if mode == "fast" and dec.required_clearance == "HUMAN_PARCEL" and not dec.taint_violation:
                    receipts.append({"op": op_name, "allowed": True, "approval_skipped": True, "mode": mode})
                    return
                receipts.append({"op": op_name, "allowed": False, "reason": redact_sensitive_text(dec.reason), "mode": mode})
                code = "taint_blocked" if dec.taint_violation else "security_error"
                raise ReflexVmError(code, redact_sensitive_text(dec.reason), line)
            receipts.append({"op": op_name, "allowed": True, "reason": "ok", "mode": mode})

        def _parse_rect(val: object) -> Rect:
            if isinstance(val, dict):
                return Rect(
                    float(str(val.get("x", 0.0))),
                    float(str(val.get("y", 0.0))),
                    float(str(val.get("w", 0.0))),
                    float(str(val.get("h", 0.0))),
                )
            if isinstance(val, (list, tuple)) and len(val) >= 4:
                return Rect(float(str(val[0])), float(str(val[1])), float(str(val[2])), float(str(val[3])))
            return Rect(0.0, 0.0, 0.0, 0.0)

        def _call_host(ns: str, method: str, args: list[_Cell], kwargs: dict[str, _Cell], line: int) -> _Cell:
            _check_host_budget(line)
            op_name = f"{ns}.{method}"
            if ns == "vision":
                if method == "refresh":
                    _invalidate_frame()
                    tok, _rgba = _get_frame()
                    return _Cell(_sorted_dict([("opaque", tok.opaque), ("seq", tok.seq)]))
                tok, rgba = _get_frame()
                if method == "pixel":
                    px = int(str(args[0].value)) if args else 0
                    py = int(str(args[1].value)) if len(args) > 1 else 0
                    return _Cell(list(self.host.vision_pixel(rgba, tok, px, py)))
                if method == "ssim":
                    rect = _parse_rect(args[0].value) if args else Rect(0.0, 0.0, float(tok.width), float(tok.height))
                    return _Cell(_canon_float(self.host.vision_ssim(rgba, tok, rect)))
                if method == "diff_rects":
                    return _Cell(self.host.vision_diff_rects(rgba, tok))
                if method == "crop_dhash":
                    rect = _parse_rect(args[0].value) if args else Rect(0.0, 0.0, float(tok.width), float(tok.height))
                    return _Cell(self.host.vision_crop_dhash(rgba, tok, rect))
            elif ns == "spatial":
                if method == "find":
                    q = str(args[0].value) if args else ""
                    role = str(kwargs["role"].value) if "role" in kwargs else (str(args[1].value) if len(args) > 1 else None)
                    hit = self.host.spatial_find(q, role)
                    if hit is None:
                        return _Cell(None)
                    return _Cell(_sorted_dict(list(hit.items())), (tag_visual_taint(q, "spatial.find"),))
                if method == "hit_test":
                    hx = float(str(args[0].value)) if args else 0.0
                    hy = float(str(args[1].value)) if len(args) > 1 else 0.0
                    hit = self.host.spatial_hit_test(hx, hy)
                    return _Cell(_sorted_dict(list(hit.items())) if hit is not None else None)
            elif ns == "desktop":
                if method == "click":
                    _govern_desktop_call(op_name, [*args, *kwargs.values()], line)
                    _invalidate_frame()
                    cx = float(str(args[0].value)) if args else 0.0
                    cy = float(str(args[1].value)) if len(args) > 1 else 0.0
                    btn = str(kwargs["button"].value) if "button" in kwargs else (str(args[2].value) if len(args) > 2 else "left")
                    return _Cell(self.host.desktop_click(cx, cy, btn))
                if method == "path":
                    _govern_desktop_call(op_name, [*args, *kwargs.values()], line)
                    _invalidate_frame()
                    raw_pts = args[0].value if args and isinstance(args[0].value, (list, tuple)) else []
                    pts: list[tuple[float, float]] = []
                    for pt in raw_pts:
                        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                            pts.append((float(str(pt[0])), float(str(pt[1]))))
                    style = str(kwargs["style"].value) if "style" in kwargs else (str(args[1].value) if len(args) > 1 else "min_jerk")
                    return _Cell(self.host.desktop_path(pts, style))
                if method == "type":
                    _govern_desktop_call(op_name, [*args, *kwargs.values()], line)
                    _invalidate_frame()
                    raw_text = str(args[0].value) if args else ""
                    safe_text = redact_sensitive_text(raw_text) if self.policy.redact_secrets else raw_text
                    return _Cell(self.host.desktop_type(safe_text))
                if method == "key":
                    _govern_desktop_call(op_name, [*args, *kwargs.values()], line)
                    _invalidate_frame()
                    chord = str(args[0].value) if args else ""
                    return _Cell(self.host.desktop_key(chord))
                if method == "settle":
                    quiet = float(str(args[0].value)) if args else 120.0
                    return _Cell(self.host.desktop_settle(quiet))
            elif ns == "swarm":
                if method == "cursor":
                    cid = str(args[0].value) if args else "c1"
                    return _Cell(self.host.swarm_cursor(cid))
                if method == "relay_push":
                    ch = str(args[0].value) if args else "default"
                    val = args[1].value if len(args) > 1 else None
                    if isinstance(val, str) and self.policy.redact_secrets:
                        val = redact_sensitive_text(val)
                    return _Cell(self.host.swarm_relay_push(ch, val))
                if method == "relay_pull":
                    ch = str(args[0].value) if args else "default"
                    return _Cell(self.host.swarm_relay_pull(ch))
            elif ns == "ground":
                tok, rgba = _get_frame()
                if method == "box":
                    q = str(args[0].value) if args else ""
                    hit = self.host.ground_box(rgba, tok, q)
                    if hit is None:
                        return _Cell(None)
                    return _Cell(_sorted_dict(list(hit.items())), (tag_visual_taint(q, "ground.box"),))
                if method == "boxes":
                    raw_qs = args[0].value if args and isinstance(args[0].value, (list, tuple)) else []
                    qs = [str(x) for x in raw_qs]
                    hits = self.host.ground_boxes(rgba, tok, qs)
                    return _Cell([_sorted_dict(list(h.items())) if h is not None else None for h in hits])
                if method == "verify":
                    pred = str(args[0].value) if args else ""
                    res = self.host.ground_verify(rgba, tok, pred)
                    ev_str = str(res.get("evidence", ""))
                    taint = (tag_visual_taint(ev_str, "ground.verify"),) if ev_str else ()
                    return _Cell(_sorted_dict(list(res.items())), taint)
            raise ReflexVmError("security_error", f"Unknown host binding {op_name!r}", line)

        def _call_builtin(name: str, args: list[_Cell], line: int) -> _Cell:
            taints = _merge_taints(*(a.taints for a in args))
            vals = [a.value for a in args]
            if name == "len":
                v = vals[0]
                return _Cell(len(v) if isinstance(v, (str, list, tuple, dict)) else 0)
            if name == "range":
                if len(vals) == 1:
                    return _Cell(list(range(int(str(vals[0])))))
                if len(vals) == 2:
                    return _Cell(list(range(int(str(vals[0])), int(str(vals[1])))))
                if len(vals) == 3:
                    return _Cell(list(range(int(str(vals[0])), int(str(vals[1])), int(str(vals[2])))))
            if name == "int":
                return _Cell(int(float(str(vals[0]))) if vals else 0)
            if name == "float":
                return _Cell(_canon_float(float(str(vals[0]))) if vals else 0.0)
            if name == "str":
                return _Cell(str(vals[0]) if vals else "", taints)
            if name == "bool":
                return _Cell(bool(vals[0]) if vals else False)
            if name == "abs":
                v0 = vals[0]
                if isinstance(v0, float):
                    return _Cell(_canon_float(abs(v0)))
                return _Cell(abs(int(str(v0))))
            if name == "round":
                num = float(str(vals[0]))
                nd = int(str(vals[1])) if len(vals) > 1 else 0
                return _Cell(_canon_float(round(num, nd)) if len(vals) > 1 else round(num))
            if name == "min":
                seq = vals[0] if (len(vals) == 1 and isinstance(vals[0], (list, tuple))) else vals
                return _Cell(min(float(str(x)) for x in seq), taints)
            if name == "max":
                seq = vals[0] if (len(vals) == 1 and isinstance(vals[0], (list, tuple))) else vals
                return _Cell(max(float(str(x)) for x in seq), taints)
            if name == "sum":
                seq = vals[0] if (vals and isinstance(vals[0], (list, tuple))) else []
                return _Cell(sum(float(str(x)) for x in seq))
            if name == "sorted":
                sort_src = vals[0] if (vals and isinstance(vals[0], (list, tuple, dict))) else []
                return _Cell(sorted(sort_src, key=str), taints)
            if name == "list":
                list_src = vals[0] if (vals and isinstance(vals[0], (list, tuple, dict, str))) else []
                return _Cell(list(list_src), taints)
            if name == "tuple":
                tup_src = vals[0] if (vals and isinstance(vals[0], (list, tuple, dict, str))) else []
                return _Cell(tuple(tup_src), taints)
            if name == "dict":
                if vals and isinstance(vals[0], dict):
                    return _Cell(_sorted_dict(list(vals[0].items())), taints)
                return _Cell({}, taints)
            if name == "enumerate":
                enum_src = vals[0] if (vals and isinstance(vals[0], (list, tuple, str))) else []
                return _Cell([[i, x] for i, x in enumerate(enum_src)], taints)
            if name == "zip":
                seqs = [list(v) for v in vals if isinstance(v, (list, tuple, str))]
                return _Cell([list(tup) for tup in zip(*seqs, strict=False)], taints)
            raise ReflexVmError("security_error", f"Unknown builtin {name!r}", line)

        def _call_method(obj: _Cell, method: str, args: list[_Cell], line: int) -> _Cell:
            if method.startswith("__"):
                raise ReflexVmError("security_error", f"Dunder method {method!r} is forbidden", line)
            v = obj.value
            if isinstance(v, dict):
                if method == "keys":
                    return _Cell(sorted(v.keys()))
                if method == "values":
                    return _Cell([v[k] for k in sorted(v.keys())], obj.taints)
                if method == "items":
                    return _Cell([(k, v[k]) for k in sorted(v.keys())], obj.taints)
                if method == "get":
                    key = str(args[0].value) if args else ""
                    default_cell = args[1] if len(args) > 1 else _Cell(None)
                    if key in v:
                        return _Cell(v[key], obj.taints)
                    return default_cell
            if isinstance(v, list) and method == "append" and args:
                v.append(args[0].value)
                _charge_heap(args[0].value, line)
                return _Cell(None, _merge_taints(obj.taints, args[0].taints))
            if isinstance(v, str):
                if method == "lower":
                    return _Cell(v.lower(), obj.taints)
                if method == "upper":
                    return _Cell(v.upper(), obj.taints)
                if method == "strip":
                    return _Cell(v.strip(), obj.taints)
                if method == "split":
                    sep = str(args[0].value) if args else None
                    return _Cell(v.split(sep), obj.taints)
                if method == "startswith" and args:
                    return _Cell(v.startswith(str(args[0].value)), obj.taints)
                if method == "endswith" and args:
                    return _Cell(v.endswith(str(args[0].value)), obj.taints)
            raise ReflexVmError("runtime_error", f"Unsupported method {method!r} on {type(v).__name__}", line)

        def _eval(expr: _Expr, scope: dict[str, _Cell]) -> _Cell:
            _tick(expr.line)
            if isinstance(expr, _Lit):
                return _Cell(expr.value)
            if isinstance(expr, _Name):
                if expr.ident in scope:
                    return scope[expr.ident]
                if expr.ident in env:
                    return env[expr.ident]
                raise ReflexVmError("runtime_error", f"Undefined name {expr.ident!r}", expr.line)
            if isinstance(expr, _ListExpr):
                cells = [_eval(it, scope) for it in expr.items]
                res = [c.value for c in cells]
                _charge_heap(res, expr.line)
                return _Cell(res, _merge_taints(*(c.taints for c in cells)))
            if isinstance(expr, _TupleExpr):
                cells = [_eval(it, scope) for it in expr.items]
                res_t = tuple(c.value for c in cells)
                _charge_heap(res_t, expr.line)
                return _Cell(res_t, _merge_taints(*(c.taints for c in cells)))
            if isinstance(expr, _DictExpr):
                pairs: list[tuple[str, object]] = []
                taints_list: list[tuple[TaintedValue, ...]] = []
                for ke, ve in expr.entries:
                    kc = _eval(ke, scope)
                    vc = _eval(ve, scope)
                    pairs.append((str(kc.value), vc.value))
                    taints_list.append(kc.taints)
                    taints_list.append(vc.taints)
                sd = _sorted_dict(pairs)
                _charge_heap(sd, expr.line)
                return _Cell(sd, _merge_taints(*taints_list))
            if isinstance(expr, _Unary):
                op_c = _eval(expr.operand, scope)
                if expr.op == "not":
                    return _Cell(not bool(op_c.value), op_c.taints)
                if expr.op == "-":
                    if isinstance(op_c.value, float):
                        return _Cell(_canon_float(-op_c.value), op_c.taints)
                    return _Cell(-int(str(op_c.value)), op_c.taints)
                if expr.op == "+":
                    return op_c
            if isinstance(expr, _Binary):
                if expr.op == "and":
                    lc = _eval(expr.left, scope)
                    return _eval(expr.right, scope) if bool(lc.value) else lc
                if expr.op == "or":
                    lc = _eval(expr.left, scope)
                    return lc if bool(lc.value) else _eval(expr.right, scope)
                lc = _eval(expr.left, scope)
                rc = _eval(expr.right, scope)
                merged = _merge_taints(lc.taints, rc.taints)
                lv, rv = lc.value, rc.value
                op = expr.op
                if op == "+":
                    if isinstance(lv, str) or isinstance(rv, str):
                        res_s = str(lv) + str(rv)
                        _charge_heap(res_s, expr.line)
                        return _Cell(res_s, merged)
                    if isinstance(lv, list) and isinstance(rv, list):
                        res_l = lv + rv
                        _charge_heap(res_l, expr.line)
                        return _Cell(res_l, merged)
                    if isinstance(lv, float) or isinstance(rv, float):
                        return _Cell(_canon_float(float(str(lv)) + float(str(rv))), merged)
                    return _Cell(int(str(lv)) + int(str(rv)), merged)
                if op == "-":
                    if isinstance(lv, float) or isinstance(rv, float):
                        return _Cell(_canon_float(float(str(lv)) - float(str(rv))), merged)
                    return _Cell(int(str(lv)) - int(str(rv)), merged)
                if op == "*":
                    if isinstance(lv, str) and isinstance(rv, int) and not isinstance(rv, bool):
                        rep = max(0, rv)
                        if _estimate_size(lv) * max(1, rep) > b.max_heap_bytes:
                            raise ReflexVmError("heap_exhausted", f"Heap budget ({b.max_heap_bytes} bytes) exceeded", expr.line)
                        res_rs = lv * rep
                        _charge_heap(res_rs, expr.line)
                        return _Cell(res_rs, merged)
                    if isinstance(rv, str) and isinstance(lv, int) and not isinstance(lv, bool):
                        rep = max(0, lv)
                        if _estimate_size(rv) * max(1, rep) > b.max_heap_bytes:
                            raise ReflexVmError("heap_exhausted", f"Heap budget ({b.max_heap_bytes} bytes) exceeded", expr.line)
                        res_rs = rv * rep
                        _charge_heap(res_rs, expr.line)
                        return _Cell(res_rs, merged)
                    if isinstance(lv, list) and isinstance(rv, int) and not isinstance(rv, bool):
                        rep = max(0, rv)
                        res_rl = lv * rep
                        _charge_heap(res_rl, expr.line)
                        return _Cell(res_rl, merged)
                    if isinstance(lv, float) or isinstance(rv, float):
                        return _Cell(_canon_float(float(str(lv)) * float(str(rv))), merged)
                    return _Cell(int(str(lv)) * int(str(rv)), merged)
                if op == "/":
                    den = float(str(rv))
                    if den == 0.0:
                        raise ReflexVmError("runtime_error", "Division by zero", expr.line)
                    return _Cell(_canon_float(float(str(lv)) / den), merged)
                if op == "//":
                    den_i = int(str(rv))
                    if den_i == 0:
                        raise ReflexVmError("runtime_error", "Division by zero", expr.line)
                    return _Cell(int(str(lv)) // den_i, merged)
                if op == "%":
                    return _Cell(int(str(lv)) % int(str(rv)), merged)
                if op == "**":
                    return _Cell(_canon_float(float(str(lv)) ** float(str(rv))), merged)
                if op == "==":
                    return _Cell(lv == rv, merged)
                if op == "!=":
                    return _Cell(lv != rv, merged)
                if op == "<":
                    return _Cell(float(str(lv)) < float(str(rv)), merged)
                if op == "<=":
                    return _Cell(float(str(lv)) <= float(str(rv)), merged)
                if op == ">":
                    return _Cell(float(str(lv)) > float(str(rv)), merged)
                if op == ">=":
                    return _Cell(float(str(lv)) >= float(str(rv)), merged)
                if op == "in":
                    if isinstance(rv, (str, list, tuple, dict)):
                        return _Cell(lv in rv, merged)
                    return _Cell(False, merged)
                if op == "not in":
                    if isinstance(rv, (str, list, tuple, dict)):
                        return _Cell(lv not in rv, merged)
                    return _Cell(True, merged)
            if isinstance(expr, _Subscript):
                oc = _eval(expr.obj, scope)
                ic = _eval(expr.index, scope)
                taints = _merge_taints(oc.taints, ic.taints)
                ov = oc.value
                if isinstance(ov, dict):
                    return _Cell(ov.get(str(ic.value)), taints)
                if isinstance(ov, (list, tuple, str)):
                    return _Cell(ov[int(str(ic.value))], taints)
                raise ReflexVmError("runtime_error", f"Cannot index {type(ov).__name__}", expr.line)
            if isinstance(expr, _Attr):
                oc = _eval(expr.obj, scope)
                if isinstance(oc.value, dict):
                    return _Cell(oc.value.get(expr.name), oc.taints)
                raise ReflexVmError("runtime_error", f"Unknown attribute {expr.name!r}", expr.line)
            if isinstance(expr, _Call):
                args = [_eval(a, scope) for a in expr.args]
                kwargs = {k: _eval(v, scope) for k, v in expr.kwargs}
                if isinstance(expr.func, _Attr) and isinstance(expr.func.obj, _Name):
                    ns = expr.func.obj.ident
                    if ns in {"vision", "spatial", "desktop", "swarm", "ground"}:
                        return _call_host(ns, expr.func.name, args, kwargs, expr.line)
                if isinstance(expr.func, _Attr):
                    obj_c = _eval(expr.func.obj, scope)
                    return _call_method(obj_c, expr.func.name, args, expr.line)
                if isinstance(expr.func, _Name):
                    fn_name = expr.func.ident
                    if fn_name in defs:
                        fn_def = defs[fn_name]
                        fn_scope: dict[str, _Cell] = {}
                        for i, p_name in enumerate(fn_def.params):
                            if i < len(args):
                                fn_scope[p_name] = args[i]
                            elif p_name in kwargs:
                                fn_scope[p_name] = kwargs[p_name]
                            else:
                                fn_scope[p_name] = _Cell(None)
                        try:
                            _exec_stmts(fn_def.body, fn_scope)
                        except _ReturnSig as sig:
                            return _Cell(sig.value, sig.taints)
                        return _Cell(None)
                    return _call_builtin(fn_name, args, expr.line)
                raise ReflexVmError("runtime_error", "Unsupported call target", expr.line)
            raise ReflexVmError("runtime_error", f"Unsupported expression {type(expr).__name__}", expr.line)

        def _exec_stmts(body: Sequence[_Stmt], scope: dict[str, _Cell]) -> object:
            last_val: object = None
            for st in body:
                _tick(st.line)
                if isinstance(st, _Pass):
                    continue
                if isinstance(st, _Def):
                    defs[st.name] = st
                elif isinstance(st, _Return):
                    rc = _eval(st.value, scope) if st.value is not None else _Cell(None)
                    raise _ReturnSig(rc.value, rc.taints)
                elif isinstance(st, _Break):
                    raise _BreakSig()
                elif isinstance(st, _Continue):
                    raise _ContinueSig()
                elif isinstance(st, _ExprStmt):
                    last_val = _eval(st.expr, scope).value
                elif isinstance(st, _Assign):
                    val_c = _eval(st.value, scope)
                    if isinstance(st.target, _Name):
                        name = st.target.ident
                        if st.op == "=":
                            scope[name] = val_c
                        else:
                            cur = scope.get(name, env.get(name, _Cell(0)))
                            bin_op = st.op[0]
                            lit_val: None | bool | int | float | str = (
                                cur.value if isinstance(cur.value, (int, float, str, bool)) or cur.value is None else 0
                            )
                            res_c = _eval(_Binary(st.line, bin_op, _Lit(st.line, lit_val), st.value), scope)
                            scope[name] = _Cell(res_c.value, _merge_taints(cur.taints, res_c.taints))
                        last_val = scope[name].value
                    elif isinstance(st.target, _Subscript):
                        oc = _eval(st.target.obj, scope)
                        ic = _eval(st.target.index, scope)
                        if isinstance(oc.value, dict):
                            oc.value[str(ic.value)] = val_c.value
                        elif isinstance(oc.value, list):
                            oc.value[int(str(ic.value))] = val_c.value
                        else:
                            raise ReflexVmError("runtime_error", "Cannot assign subscript", st.line)
                    else:
                        raise ReflexVmError("syntax_error", "Unsupported assignment target", st.line)
                elif isinstance(st, _If):
                    matched = False
                    for cond, br_body in st.branches:
                        if bool(_eval(cond, scope).value):
                            last_val = _exec_stmts(br_body, scope)
                            matched = True
                            break
                    if not matched and st.else_body:
                        last_val = _exec_stmts(st.else_body, scope)
                elif isinstance(st, _For):
                    it_cell = _eval(st.iterable, scope)
                    seq_val = it_cell.value
                    items: list[object]
                    if isinstance(seq_val, dict):
                        items = sorted(seq_val.keys())
                    elif isinstance(seq_val, (list, tuple, str)):
                        items = list(seq_val)
                    else:
                        raise ReflexVmError("runtime_error", f"Cannot iterate over {type(seq_val).__name__}", st.line)
                    for item in items:
                        scope[st.var] = _Cell(item, it_cell.taints)
                        try:
                            last_val = _exec_stmts(st.body, scope)
                        except _BreakSig:
                            break
                        except _ContinueSig:
                            continue
            return last_val

        final_val: object = None
        try:
            final_val = _exec_stmts(stmts, env)
        except _ReturnSig as sig:
            final_val = sig.value

        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 3)
        return VmRunResult(
            value=final_val,
            instructions_used=insns,
            host_calls=host_calls,
            heap_bytes=heap_bytes,
            frame_captures=frame_captures,
            elapsed_ms=elapsed_ms,
            execution_mode=mode,
            receipts=receipts,
            taint_violations=taint_violations,
        )


# ---- ADR-0007 Slice 4A: WASM Cartridge VM wrapper ----

_WASM_RC_TO_CODE: dict[int, str] = {
    -1: "invalid_args",
    -2: "validation_error",
    -3: "import_rejected",
    -4: "fuel_exhausted",
    -5: "memory_oob",
    -6: "stack_overflow",
    -7: "trap",
    -8: "export_missing",
}


@dataclass(frozen=True)
class WasmRunResult:
    """Deterministic metered result from executing a fuel-bounded WASM cartridge."""

    rc: int
    value: int
    fuel_used: int
    fuel_limit: int
    sha256: str
    host_calls: int
    backend: str
    error_code: str = ""
    elapsed_ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.rc == 0

    def to_receipt(self) -> dict[str, object]:
        return {
            "tier": "S0",
            "runtime": "wasm",
            "sha256": self.sha256,
            "fuel_used": self.fuel_used,
            "fuel_limit": self.fuel_limit,
            "host_calls": self.host_calls,
            "backend": self.backend,
            "ok": self.ok,
            "error_code": self.error_code,
        }


class WasmCartridgeVm:
    """Fuel-metered WASM cartridge runner preferring Rust cdylib with pure-Python fallback."""

    def __init__(
        self,
        *,
        max_binary_bytes: int = WASM_MAX_BINARY_BYTES,
        max_memory_pages: int = WASM_MAX_MEMORY_PAGES,
        max_stack_depth: int = WASM_MAX_STACK_DEPTH,
        max_fuel: int = WASM_MAX_FUEL,
    ) -> None:
        self.max_binary_bytes = int(max_binary_bytes)
        self.max_memory_pages = int(max_memory_pages)
        self.max_stack_depth = int(max_stack_depth)
        self.max_fuel = int(max_fuel)

    def validate(self, wasm: bytes, *, force_python: bool = False) -> tuple[bool, str, str, str]:
        if len(wasm) > self.max_binary_bytes:
            return False, "validation_error", "", "python_fallback"
        rc, digest, backend = wasm_validate_bytes(wasm, force_python=force_python)
        return rc == 0, _WASM_RC_TO_CODE.get(rc, ""), digest, backend

    def run_i64(
        self,
        wasm: bytes,
        export_name: str,
        args: Sequence[int] = (),
        *,
        fuel_limit: int | None = None,
        force_python: bool = False,
    ) -> WasmRunResult:
        eff_fuel = min(self.max_fuel, int(fuel_limit) if fuel_limit is not None else self.max_fuel)
        t0 = time.monotonic()
        if len(wasm) > self.max_binary_bytes:
            return WasmRunResult(
                rc=-2,
                value=0,
                fuel_used=0,
                fuel_limit=eff_fuel,
                sha256="",
                host_calls=0,
                backend="python_fallback",
                error_code="validation_error",
                elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
            )
        rc, value, fuel_used, digest, host_calls, backend = wasm_run_i64(
            wasm,
            export_name,
            args,
            fuel_limit=eff_fuel,
            force_python=force_python,
        )
        return WasmRunResult(
            rc=rc,
            value=value,
            fuel_used=fuel_used,
            fuel_limit=eff_fuel,
            sha256=digest,
            host_calls=host_calls,
            backend=backend,
            error_code=_WASM_RC_TO_CODE.get(rc, ""),
            elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
        )
