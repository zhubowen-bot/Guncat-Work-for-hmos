# -*- coding: utf-8 -*-
"""xlsx_formula — A1 引用工具、Excel 公式解析/求值与公式审计（纯 Python，无第三方依赖）。

这个模块是 Guncat Office Studio v4 xlsx 引擎的“可验证公式”底座：

* parse_formula() 把 A1 风格公式解析成 AST（支持单元格/区域/跨表引用、常用运算符与函数调用）；
* evaluate_ast()/evaluate() 对常用函数做本地求值，用于给 write_formula/table 自动填充缓存值，
  以及在 QA 中交叉校验用户手填的缓存值；
* analyze_formula() 提取函数、引用与硬编码数字（魔法数/硬编码比例），供 QA 报告使用；
* shift_ast() 用于把条件格式里的相对引用公式平移到某个目标单元格上做近似验证/预览。

它不是完整的 Excel 计算引擎：未实现的函数/命名区域/数组公式会抛出 UnsupportedFormula，
调用方应如实报告“未验证”，绝不要把未验证说成已验证。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Sequence

MAX_ROW = 1048576
MAX_COL = 16384
ERROR_LITERALS = ("#DIV/0!", "#N/A", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!")


class FormulaError(Exception):
    """求值得到的 Excel 错误值（如 #DIV/0!、#VALUE!）。"""

    def __init__(self, code: str = "#VALUE!", message: str = ""):
        self.code = code if code in ERROR_LITERALS else "#VALUE!"
        self.message = message or self.code
        super().__init__(self.message)


class FormulaSyntaxError(Exception):
    """公式语法错误（括号不配对、非法字符、缺少操作数等）。"""


class UnsupportedFormula(Exception):
    """公式语法合法，但超出本地求值器支持范围（未知函数、命名区域、数组等）。"""


class CircularReferenceError(Exception):
    """公式依赖图里出现循环引用。"""

    def __init__(self, path: Sequence[str]):
        self.path = list(path)
        super().__init__("循环引用: " + " -> ".join(self.path))


# ---------------------------------------------------------------------------
# A1 引用工具（1-based 行列）
# ---------------------------------------------------------------------------
_A1_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")


def col_to_num(col: str | int) -> int:
    """列字母 ↔ 列号（1-based）。也接受已经是整数的列号。"""
    if isinstance(col, bool):
        raise ValueError("invalid column: bool")
    if isinstance(col, int):
        if not (1 <= col <= MAX_COL):
            raise ValueError(f"column out of range: {col}")
        return col
    s = str(col).strip().upper()
    if s.isdigit():
        n = int(s)
        if not (1 <= n <= MAX_COL):
            raise ValueError(f"column out of range: {col}")
        return n
    if not re.fullmatch(r"[A-Z]{1,3}", s):
        raise ValueError(f"invalid column: {col!r}")
    n = 0
    for ch in s:
        n = n * 26 + (ord(ch) - 64)
    if n > MAX_COL:
        raise ValueError(f"column out of range: {col!r}")
    return n


def num_to_col(n: int) -> str:
    n = int(n)
    if not (1 <= n <= MAX_COL):
        raise ValueError(f"column out of range: {n}")
    out = ""
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def cell_to_rc(ref: str) -> tuple[int, int]:
    """'B5' / '$B$5' -> (5, 2)（1-based）。"""
    m = _A1_RE.match(str(ref).strip())
    if not m:
        raise ValueError(f"invalid cell reference: {ref!r}")
    row = int(m.group(2))
    col = col_to_num(m.group(1))
    if not (1 <= row <= MAX_ROW):
        raise ValueError(f"row out of range: {ref!r}")
    return row, col


def rc_to_cell(row: int, col: int, abs_row: bool = False, abs_col: bool = False) -> str:
    return f"{'$' if abs_col else ''}{num_to_col(col)}{'$' if abs_row else ''}{int(row)}"


def split_sheet_ref(raw: str, default_sheet: Optional[str] = None) -> tuple[Optional[str], str]:
    """拆出 'Sheet!A1' / \"'My Sheet'!A1\" 的表名（去掉引号与转义）。"""
    raw = raw.strip()
    sheet = default_sheet
    if "!" in raw:
        sp, raw = raw.rsplit("!", 1)
        sp = sp.strip()
        if len(sp) >= 2 and sp[0] == "'" and sp[-1] == "'":
            sp = sp[1:-1].replace("''", "'")
        sheet = sp
    return sheet, raw.strip()


@dataclass(frozen=True)
class Ref:
    """单个单元格引用（1-based）。"""

    sheet: Optional[str]
    row: int
    col: int
    row_abs: bool = False
    col_abs: bool = False

    def a1(self) -> str:
        return rc_to_cell(self.row, self.col, self.row_abs, self.col_abs)

    def label(self) -> str:
        return (f"{self.sheet}!" if self.sheet else "") + self.a1()


@dataclass(frozen=True)
class RangeRef:
    """矩形区域引用（1-based，含端点）。whole_col=True 表示 A:C 之类的整列引用。"""

    sheet: Optional[str]
    r1: int
    c1: int
    r2: int
    c2: int
    whole_col: bool = False
    r1_abs: bool = False
    c1_abs: bool = False
    r2_abs: bool = False
    c2_abs: bool = False

    @property
    def n_rows(self) -> int:
        return self.r2 - self.r1 + 1

    @property
    def n_cols(self) -> int:
        return self.c2 - self.c1 + 1

    def contains(self, row: int, col: int) -> bool:
        return self.r1 <= row <= self.r2 and self.c1 <= col <= self.c2

    def label(self) -> str:
        a = rc_to_cell(self.r1, self.c1, self.r1_abs, self.c1_abs)
        b = rc_to_cell(self.r2, self.c2, self.r2_abs, self.c2_abs)
        return (f"{self.sheet}!" if self.sheet else "") + a + ":" + b


def parse_ref_text(raw: str, default_sheet: Optional[str] = None) -> Ref | RangeRef:
    """解析单元格/区域引用文本（可带工作表前缀），返回 Ref 或 RangeRef。"""
    sheet, body = split_sheet_ref(raw, default_sheet)
    if ":" in body:
        left, right = body.split(":", 1)
        left = left.strip()
        right = right.strip()
        # 整列引用 A:C
        m1 = re.fullmatch(r"(\$?)([A-Za-z]{1,3})", left)
        m2 = re.fullmatch(r"(\$?)([A-Za-z]{1,3})", right)
        if m1 and m2:
            c1 = col_to_num(m1.group(2))
            c2 = col_to_num(m2.group(2))
            lo, hi = min(c1, c2), max(c1, c2)
            return RangeRef(sheet, 1, lo, MAX_ROW, hi, whole_col=True,
                            c1_abs=bool(m1.group(1)), c2_abs=bool(m2.group(1)))
        r1 = re.fullmatch(r"(\$?[A-Za-z]{1,3}\$?\d+)", left)
        r2 = re.fullmatch(r"(\$?[A-Za-z]{1,3}\$?\d+)", right)
        if r1 and r2:
            lr, lc = _parse_a1_parts(left)
            rr, rc = _parse_a1_parts(right)
            return _mk_range(sheet, left, right)
        raise FormulaSyntaxError(f"无效的区域引用: {raw!r}")
    m = _A1_RE.match(body)
    if not m:
        raise FormulaSyntaxError(f"无效的单元格引用: {raw!r}")
    row = int(m.group(2))
    col = col_to_num(m.group(1))
    if not (1 <= row <= MAX_ROW):
        raise FormulaSyntaxError(f"行号超出范围: {raw!r}")
    raw_l = body.strip()
    row_abs = bool(re.search(r"\$\d+$", raw_l))
    col_abs = raw_l.startswith("$")
    return Ref(sheet, row, col, row_abs=row_abs, col_abs=col_abs)


def _parse_a1_parts(part: str) -> tuple[int, int]:
    m = _A1_RE.match(part.strip())
    if not m:
        raise FormulaSyntaxError(f"无效引用: {part!r}")
    row = int(m.group(2))
    col = col_to_num(m.group(1))
    if not (1 <= row <= MAX_ROW):
        raise FormulaSyntaxError(f"行号超出范围: {part!r}")
    return row, col


def _mk_range(sheet: Optional[str], left: str, right: str) -> RangeRef:
    lr, lc = _parse_a1_parts(left)
    rr, rc = _parse_a1_parts(right)
    def _abs_row(part: str) -> bool:
        m = re.match(r"^(\$?)([A-Za-z]{1,3})(\$?)(\d+)$", part.strip())
        return bool(m and m.group(3))
    def _abs_col(part: str) -> bool:
        m = re.match(r"^(\$?)([A-Za-z]{1,3})(\$?)(\d+)$", part.strip())
        return bool(m and m.group(1))
    la, lb = _abs_col(left), _abs_row(left)
    ra, rb = _abs_col(right), _abs_row(right)
    if lr <= rr:
        r1, r2, r1_abs, r2_abs = lr, rr, lb, rb
    else:
        r1, r2, r1_abs, r2_abs = rr, lr, rb, lb
    if lc <= rc:
        c1, c2, c1_abs, c2_abs = lc, rc, la, ra
    else:
        c1, c2, c1_abs, c2_abs = rc, lc, ra, la
    return RangeRef(sheet, r1, c1, r2, c2, whole_col=False,
                    r1_abs=r1_abs, c1_abs=c1_abs, r2_abs=r2_abs, c2_abs=c2_abs)


# ---------------------------------------------------------------------------
# 词法分析
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<string>"(?:[^"]|"")*")
  | (?P<error>\#(?:DIV/0!|N/A|VALUE!|REF!|NAME\?|NUM!|NULL!|SPILL!|CALC!))
  | (?P<qref>(?:'(?:[^']|'')+'|[A-Za-z_\u0080-\uffff][A-Za-z0-9_\.\u0080-\uffff]*)!\$?[A-Za-z]{1,3}(?:\$?\d+)?(?::\$?[A-Za-z]{1,3}(?:\$?\d+)?)?)
  | (?P<wcol>\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3})(?![A-Za-z0-9_(])
  | (?P<number>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)
  | (?P<ref>\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)
  | (?P<ident>[A-Za-z_\\][A-Za-z0-9_\.]*)
  | (?P<op><=|>=|<>|[<>=+\-*/^&%(),;!{}])
    """,
    re.X,
)


@dataclass
class _Tok:
    kind: str
    value: Any
    pos: int
    raw: str = ""


def tokenize(text: str) -> list[_Tok]:
    body = (text or "").strip()
    if body.startswith("="):
        body = body[1:]
    out: list[_Tok] = []
    i = 0
    n = len(body)
    while i < n:
        m = _TOKEN_RE.match(body, i)
        if not m:
            raise FormulaSyntaxError(f"无法识别的字符 {body[i]!r}（位置 {i + 1}）")
        kind = m.lastgroup or ""
        raw = m.group(0)
        if kind == "ws":
            i = m.end()
            continue
        if kind == "string":
            out.append(_Tok("STRING", raw[1:-1].replace('""', '"'), i, raw))
        elif kind == "error":
            out.append(_Tok("ERROR", raw.upper(), i, raw))
        elif kind in ("qref", "wcol", "ref"):
            # 形如 LOG10( / SUM1( 的写法按函数名处理
            j = m.end()
            while j < n and body[j].isspace():
                j += 1
            if j < n and body[j] == "(" and "$" not in raw:
                out.append(_Tok("IDENT", raw, i, raw))
            else:
                try:
                    if kind == "wcol":
                        parse_ref_text(raw, None)  # 校验列合法
                    elif kind == "ref" and ":" not in raw:
                        _A1_RE.match(raw)
                        parse_ref_text(raw, None)
                    elif kind == "qref":
                        _, b = split_sheet_ref(raw, None)
                        parse_ref_text(b, None)
                    out.append(_Tok(kind.upper(), raw, i, raw))
                except (ValueError, FormulaSyntaxError) as exc:
                    raise FormulaSyntaxError(str(exc)) from exc
        elif kind == "number":
            val: Any
            if any(c in raw for c in ".eE"):
                val = float(raw)
            else:
                val = int(raw)
            out.append(_Tok("NUMBER", val, i, raw))
        elif kind == "ident":
            up = raw.upper()
            if up == "TRUE":
                out.append(_Tok("BOOL", True, i, raw))
            elif up == "FALSE":
                out.append(_Tok("BOOL", False, i, raw))
            else:
                out.append(_Tok("IDENT", raw, i, raw))
        elif kind == "op":
            out.append(_Tok(raw, raw, i, raw))
        else:  # pragma: no cover
            raise FormulaSyntaxError(f"未知 token: {raw!r}")
        i = m.end()
    out.append(_Tok("EOF", None, n, ""))
    return out


# ---------------------------------------------------------------------------
# AST 节点
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Number:
    value: float | int


@dataclass(frozen=True)
class Text:
    value: str


@dataclass(frozen=True)
class Bool:
    value: bool


@dataclass(frozen=True)
class ErrLit:
    code: str


@dataclass(frozen=True)
class Cell:
    sheet: Optional[str]
    row: int
    col: int
    row_abs: bool = False
    col_abs: bool = False


@dataclass(frozen=True)
class Range:
    sheet: Optional[str]
    r1: int
    c1: int
    r2: int
    c2: int
    whole_col: bool = False
    r1_abs: bool = False
    c1_abs: bool = False
    r2_abs: bool = False
    c2_abs: bool = False


@dataclass(frozen=True)
class Name:
    name: str


@dataclass(frozen=True)
class Unary:
    op: str
    operand: Any


@dataclass(frozen=True)
class Percent:
    operand: Any


@dataclass(frozen=True)
class Binary:
    op: str
    left: Any
    right: Any


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple


class _Parser:
    def __init__(self, tokens: list[_Tok], current_sheet: Optional[str] = None):
        self.toks = tokens
        self.i = 0
        self.sheet = current_sheet

    def peek(self) -> _Tok:
        return self.toks[self.i]

    def take(self) -> _Tok:
        t = self.toks[self.i]
        if t.kind != "EOF":
            self.i += 1
        return t

    def expect(self, kind: str) -> _Tok:
        t = self.peek()
        if t.kind != kind:
            raise FormulaSyntaxError(f"期望 {kind!r}，实际 {t.raw or t.kind!r}（位置 {t.pos + 1}）")
        return self.take()

    def parse(self) -> Any:
        node = self.expr()
        t = self.peek()
        if t.kind != "EOF":
            raise FormulaSyntaxError(f"多余的内容 {t.raw or t.kind!r}（位置 {t.pos + 1}）")
        return node

    def expr(self) -> Any:
        return self.comparison()

    def comparison(self) -> Any:
        left = self.concat()
        while self.peek().kind in ("=", "<>", "<", ">", "<=", ">="):
            op = self.take().kind
            right = self.concat()
            left = Binary(op, left, right)
        return left

    def concat(self) -> Any:
        left = self.add()
        while self.peek().kind == "&":
            self.take()
            right = self.add()
            left = Binary("&", left, right)
        return left

    def add(self) -> Any:
        left = self.mul()
        while self.peek().kind in ("+", "-"):
            op = self.take().kind
            right = self.mul()
            left = Binary(op, left, right)
        return left

    def mul(self) -> Any:
        left = self.unary()
        while self.peek().kind in ("*", "/"):
            op = self.take().kind
            right = self.unary()
            left = Binary(op, left, right)
        return left

    def unary(self) -> Any:
        if self.peek().kind in ("+", "-"):
            op = self.take().kind
            return Unary(op, self.unary())
        return self.power()

    def power(self) -> Any:
        left = self.postfix()
        if self.peek().kind == "^":
            self.take()
            right = self.unary()
            return Binary("^", left, right)
        return left

    def postfix(self) -> Any:
        node = self.primary()
        while self.peek().kind == "%":
            self.take()
            node = Percent(node)
        return node

    def primary(self) -> Any:
        t = self.peek()
        if t.kind == "NUMBER":
            self.take()
            return Number(t.value)
        if t.kind == "STRING":
            self.take()
            return Text(t.value)
        if t.kind == "BOOL":
            self.take()
            return Bool(t.value)
        if t.kind == "ERROR":
            self.take()
            return ErrLit(t.value)
        if t.kind in ("REF", "QREF", "WCOL"):
            self.take()
            ref = parse_ref_text(t.raw, self.sheet)
            if isinstance(ref, Ref):
                return Cell(ref.sheet, ref.row, ref.col, ref.row_abs, ref.col_abs)
            return Range(ref.sheet, ref.r1, ref.c1, ref.r2, ref.c2, whole_col=ref.whole_col,
                         r1_abs=ref.r1_abs, c1_abs=ref.c1_abs, r2_abs=ref.r2_abs, c2_abs=ref.c2_abs)
        if t.kind == "IDENT":
            self.take()
            name = t.value.upper()
            if self.peek().kind == "(":
                self.take()
                args: list[Any] = []
                if self.peek().kind == ")":
                    self.take()
                else:
                    while True:
                        if self.peek().kind in (",", ")"):
                            args.append(None)  # 省略的参数
                        else:
                            args.append(self.expr())
                        if self.peek().kind == ",":
                            self.take()
                            continue
                        self.expect(")")
                        break
                return Call(name, tuple(args))
            return Name(t.value)
        if t.kind == "(":
            self.take()
            node = self.expr()
            self.expect(")")
            return node
        raise FormulaSyntaxError(f"意外的 {t.raw or t.kind!r}（位置 {t.pos + 1}）")


def parse_formula(formula: str, current_sheet: Optional[str] = None) -> Any:
    """把公式文本解析成 AST；语法错误抛 FormulaSyntaxError。"""
    text = (formula or "").strip()
    if not text:
        raise FormulaSyntaxError("空公式")
    if text.startswith("="):
        text = text[1:].strip()
    if not text:
        raise FormulaSyntaxError("空公式")
    return _Parser(tokenize(text), current_sheet).parse()


def normalize_formula(formula: str) -> str:
    """规范成以 '=' 开头的公式文本。"""
    s = str(formula).strip()
    if s.startswith("="):
        s = s[1:].strip()
    if not s:
        raise FormulaSyntaxError("空公式")
    return "=" + s


# ---------------------------------------------------------------------------
# 本地求值器
# ---------------------------------------------------------------------------
@dataclass
class EvalContext:
    """求值上下文。

    get_value(sheet, row, col)：row/col 为 1-based，返回单元格原始值
      （None/数字/字符串/布尔；公式单元格由调用方递归求值或回退缓存值）。
    """

    get_value: Callable[[str, int, int], Any]
    current_sheet: Optional[str] = None
    max_row_hint: int = 1000
    max_range_cells: int = 200000
    get_formula: Optional[Callable[[str, int, int], Optional[str]]] = None


def _range_nodes(node: Any) -> tuple[bool, Any]:
    return isinstance(node, Range), node


def _check_error(v: Any) -> Any:
    if isinstance(v, str) and v in ERROR_LITERALS:
        raise FormulaError(v)
    return v


def _require_arity(name: str, args: Sequence[Any], minimum: int, maximum: Optional[int] = None) -> None:
    n = len(args)
    if n < minimum:
        raise FormulaSyntaxError(f"{name} 至少需要 {minimum} 个参数")
    if maximum is not None and n > maximum:
        raise FormulaSyntaxError(f"{name} 最多接受 {maximum} 个参数")


def _cell_is_subtotal(ctx: EvalContext, sheet: Optional[str], row: int, col: int) -> bool:
    if not sheet or ctx.get_formula is None:
        return False
    try:
        formula = ctx.get_formula(sheet, row, col)
    except Exception:
        return False
    if not isinstance(formula, str) or not formula.strip():
        return False
    try:
        ast = parse_formula(formula, sheet)
    except Exception:
        return False
    return isinstance(ast, Call) and ast.name == "SUBTOTAL"


def _to_number(v: Any) -> float | int:
    v = _check_error(v)
    if isinstance(v, list):
        if len(v) == 1:
            return _to_number(v[0])
        raise UnsupportedFormula("区域不能直接参与标量算术（请使用聚合函数）")
    if v is None:
        return 0
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if s == "":
            return 0
        try:
            if s.endswith("%"):
                return float(s[:-1]) / 100.0
            return float(s) if any(c in s for c in ".eE") else int(s)
        except ValueError:
            raise FormulaError("#VALUE!", f"无法把文本 {v!r} 转成数字")
    raise FormulaError("#VALUE!")


def _to_text(v: Any) -> str:
    v = _check_error(v)
    if isinstance(v, list):
        if len(v) == 1:
            return _to_text(v[0])
        raise UnsupportedFormula("区域不能直接转文本")
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        if math.isfinite(v) and abs(v - round(v)) < 1e-12:
            return str(int(round(v)))
        return format(v, ".15g")
    return str(v)


def _to_bool(v: Any) -> bool:
    v = _check_error(v)
    if isinstance(v, list):
        if len(v) == 1:
            return _to_bool(v[0])
        raise UnsupportedFormula("区域不能直接作为条件")
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        up = v.strip().upper()
        if up == "TRUE":
            return True
        if up == "FALSE":
            return False
    raise FormulaError("#VALUE!", f"无法把 {v!r} 当作布尔值")


def _num_values(args: Sequence[Any]) -> list[float | int]:
    out: list[float | int] = []
    for a in args:
        vals = a if isinstance(a, list) else [a]
        for v in vals:
            _check_error(v)
            if v is None or isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                out.append(v)
            elif isinstance(v, str):
                s = v.strip()
                if s == "":
                    continue
                try:
                    out.append(float(s) if any(c in s for c in ".eE") else int(s))
                except ValueError:
                    continue
    return out


def _flat(args: Sequence[Any]) -> list[Any]:
    out: list[Any] = []
    for a in args:
        if isinstance(a, list):
            out.extend(a)
        else:
            out.append(a)
    return out


def _excel_round(x: float | int, digits: int, mode: str = "round") -> float | int:
    x = float(x)
    digits = int(digits)
    factor = 10.0 ** digits
    sign = -1.0 if x < 0 else 1.0
    ax = abs(x) * factor
    if mode == "round":
        n = math.floor(ax + 0.5 + 1e-12)
    elif mode == "up":
        n = math.ceil(ax - 1e-12)
    else:
        n = math.floor(ax + 1e-12)
    val = sign * n / factor
    return _norm_num(val)


def _norm_num(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if not math.isfinite(v):
            raise FormulaError("#NUM!", "数值溢出或非有限数")
        if abs(v - round(v)) < 1e-9:
            return int(round(v))
        return float(f"{v:.12g}")
    return v


def _wildcard_regex(pattern: str) -> str:
    # Excel 通配符：* 任意串，? 任意单字符，~ 转义
    out = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "~" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        if ch == "*":
            out.append(".*")
        elif ch == "?":
            out.append(".")
        else:
            out.append(re.escape(ch))
        i += 1
    return "^" + "".join(out) + "$"


def _criterion_matcher(criteria: Any) -> Callable[[Any], bool]:
    """COUNTIF/SUMIF 条件匹配。"""
    if isinstance(criteria, bool):
        return lambda v: isinstance(v, bool) and v == criteria
    if isinstance(criteria, (int, float)):
        return lambda v: (not isinstance(v, bool)) and isinstance(v, (int, float)) and abs(v - criteria) < 1e-9
    if criteria is None:
        return lambda v: v is None or v == ""
    text = str(criteria)
    m = re.match(r"^(>=|<=|<>|>|<|=)(.*)$", text)
    op = "="
    rest = text
    if m:
        op = m.group(1)
        rest = m.group(2)
    # 数字条件
    num: Optional[float] = None
    if rest.strip() != "":
        try:
            num = float(rest.replace(",", ""))
        except ValueError:
            num = None
    if num is not None:
        def cmp_num(v: Any) -> bool:
            if isinstance(v, bool) or v is None:
                return False
            if isinstance(v, (int, float)):
                x = float(v)
            elif isinstance(v, str):
                try:
                    x = float(v.strip().replace(",", ""))
                except ValueError:
                    return False
            else:
                return False
            if op == ">=":
                return x >= num
            if op == "<=":
                return x <= num
            if op == ">":
                return x > num
            if op == "<":
                return x < num
            if op == "<>":
                return abs(x - num) > 1e-9
            return abs(x - num) < 1e-9
        return cmp_num
    if op in ("=", "<>") and rest == "":
        return (lambda v: v is None or v == "") if op == "=" else (lambda v: not (v is None or v == ""))
    rx = re.compile(_wildcard_regex(rest), re.I)

    def cmp_text(v: Any) -> bool:
        if v is None:
            s = ""
        elif isinstance(v, bool):
            s = "TRUE" if v else "FALSE"
        elif isinstance(v, float) and abs(v - round(v)) < 1e-12:
            s = str(int(round(v)))
        else:
            s = str(v)
        hit = bool(rx.match(s))
        return hit if op in ("=", "<>") else hit

    if op == "<>":
        return lambda v: not cmp_text(v)
    return cmp_text


def _eval_node(node: Any, ctx: EvalContext) -> Any:
    if node is None:
        return None
    if isinstance(node, Number):
        return node.value
    if isinstance(node, Text):
        return node.value
    if isinstance(node, Bool):
        return node.value
    if isinstance(node, ErrLit):
        raise FormulaError(node.code)
    if isinstance(node, Name):
        raise UnsupportedFormula(f"不支持的命名区域/标识符: {node.name}")
    if isinstance(node, Cell):
        sheet = node.sheet if node.sheet is not None else ctx.current_sheet
        if not sheet:
            raise FormulaError("#REF!", "缺少工作表上下文")
        return _check_error(ctx.get_value(sheet, node.row, node.col))
    if isinstance(node, Range):
        sheet = node.sheet if node.sheet is not None else ctx.current_sheet
        if not sheet:
            raise FormulaError("#REF!", "缺少工作表上下文")
        r2 = node.r2
        if node.whole_col:
            r2 = min(MAX_ROW, max(1, int(ctx.max_row_hint or 1)))
        n = max(0, r2 - node.r1 + 1) * max(0, node.c2 - node.c1 + 1)
        if n > ctx.max_range_cells:
            raise UnsupportedFormula(f"区域过大（{n} 个单元格），超出本地求值上限")
        vals: list[Any] = []
        for r in range(node.r1, r2 + 1):
            for c in range(node.c1, node.c2 + 1):
                vals.append(ctx.get_value(sheet, r, c))
        return vals
    if isinstance(node, Unary):
        val = _to_number(_eval_node(node.operand, ctx))
        return -val if node.op == "-" else val
    if isinstance(node, Percent):
        return _to_number(_eval_node(node.operand, ctx)) / 100.0
    if isinstance(node, Binary):
        left = _eval_node(node.left, ctx)
        right = _eval_node(node.right, ctx)
        if node.op in ("+", "-", "*", "/", "^"):
            a = _to_number(left)
            b = _to_number(right)
            if node.op == "+":
                return _norm_num(a + b)
            if node.op == "-":
                return _norm_num(a - b)
            if node.op == "*":
                return _norm_num(a * b)
            if node.op == "/":
                if b == 0:
                    raise FormulaError("#DIV/0!")
                return _norm_num(a / b)
            try:
                res = float(a) ** float(b)
            except (OverflowError, ValueError):
                raise FormulaError("#NUM!")
            return _norm_num(res)
        if node.op == "&":
            return _to_text(left) + _to_text(right)
        return _compare(node.op, _scalar(left), _scalar(right))
    if isinstance(node, Call):
        return _eval_call(node, ctx)
    raise UnsupportedFormula(f"未知 AST 节点: {type(node).__name__}")


def _scalar(v: Any) -> Any:
    if isinstance(v, list):
        if len(v) == 1:
            return _scalar(v[0])
        raise UnsupportedFormula("区域不能直接参与标量运算")
    return v


def _compare(op: str, a: Any, b: Any) -> bool:
    a = _check_error(a)
    b = _check_error(b)
    if a is None and b is None:
        return op in ("=", "<=", ">=")
    if a is None:
        if isinstance(b, str):
            a = ""
        elif isinstance(b, bool):
            a = False
        else:
            a = 0
    if b is None:
        if isinstance(a, str):
            b = ""
        elif isinstance(a, bool):
            b = False
        else:
            b = 0
    # 类型排序：数字 < 文本 < 布尔
    def rank(v: Any) -> int:
        if isinstance(v, bool):
            return 2
        if isinstance(v, (int, float)):
            return 0
        return 1
    ra, rb = rank(a), rank(b)
    if ra != rb:
        key_a: Any = (ra, 0.0)
        key_b: Any = (rb, 0.0)
    elif ra == 0:
        key_a, key_b = float(a), float(b)
    elif ra == 1:
        key_a, key_b = str(a).lower(), str(b).lower()
    else:
        key_a, key_b = bool(a), bool(b)
    if op == "=":
        return key_a == key_b
    if op == "<>":
        return key_a != key_b
    if op == "<":
        return key_a < key_b
    if op == "<=":
        return key_a <= key_b
    if op == ">":
        return key_a > key_b
    if op == ">=":
        return key_a >= key_b
    raise FormulaSyntaxError(f"未知比较运算符: {op}")


def _eval_call(node: Call, ctx: EvalContext) -> Any:
    name = node.name
    args = node.args
    # ---- 惰性/短路函数 ----
    if name == "SUBTOTAL":
        if len(args) < 2:
            raise FormulaSyntaxError("SUBTOTAL 至少需要 2 个参数")
        code = int(_to_number(_scalar(_eval_node(args[0], ctx))))
        base = code - 100 if code > 100 else code
        mapping = {1: "AVERAGE", 2: "COUNT", 3: "COUNTA", 4: "MAX", 5: "MIN", 6: "PRODUCT",
                   7: "STDEV", 8: "STDEVP", 9: "SUM"}
        if base not in mapping:
            raise UnsupportedFormula(f"不支持的 SUBTOTAL 功能号 {code}")
        rest_vals: list[Any] = []
        for a in args[1:]:
            if a is None:
                rest_vals.append(None)
            elif isinstance(a, Range):
                sheet = a.sheet if a.sheet is not None else ctx.current_sheet
                if not sheet:
                    raise FormulaError("#REF!", "缺少工作表上下文")
                r2 = a.r2
                if a.whole_col:
                    r2 = min(MAX_ROW, max(1, int(ctx.max_row_hint or 1)))
                n = max(0, r2 - a.r1 + 1) * max(0, a.c2 - a.c1 + 1)
                if n > ctx.max_range_cells:
                    raise UnsupportedFormula(f"区域过大（{n} 个单元格），超出本地求值上限")
                vals: list[Any] = []
                for r in range(a.r1, r2 + 1):
                    for c in range(a.c1, a.c2 + 1):
                        if _cell_is_subtotal(ctx, sheet, r, c):
                            vals.append(None)
                        else:
                            vals.append(ctx.get_value(sheet, r, c))
                rest_vals.append(vals)
            elif isinstance(a, Cell):
                sheet = a.sheet if a.sheet is not None else ctx.current_sheet
                if not sheet:
                    raise FormulaError("#REF!", "缺少工作表上下文")
                if _cell_is_subtotal(ctx, sheet, a.row, a.col):
                    rest_vals.append(None)
                else:
                    rest_vals.append(_check_error(ctx.get_value(sheet, a.row, a.col)))
            else:
                rest_vals.append(_eval_node(a, ctx))
        return _apply_function(mapping[base], rest_vals)
    if name == "IF":
        if len(args) < 2:
            raise FormulaSyntaxError("IF 至少需要 2 个参数")
        cond = _to_bool(_eval_node(args[0], ctx))
        if cond:
            return 0 if args[1] is None else _eval_node(args[1], ctx)
        return (0 if len(args) < 3 or args[2] is None else _eval_node(args[2], ctx))
    if name == "IFERROR":
        if len(args) < 2:
            raise FormulaSyntaxError("IFERROR 需要 2 个参数")
        try:
            return _eval_node(args[0], ctx)
        except FormulaError:
            return 0 if args[1] is None else _eval_node(args[1], ctx)
    if name == "IFNA":
        if len(args) < 2:
            raise FormulaSyntaxError("IFNA 需要 2 个参数")
        try:
            return _eval_node(args[0], ctx)
        except FormulaError as exc:
            if exc.code == "#N/A":
                return 0 if args[1] is None else _eval_node(args[1], ctx)
            raise
    if name == "IFS":
        if len(args) < 2 or len(args) % 2:
            raise FormulaSyntaxError("IFS 需要成对的 条件,结果 参数")
        for i in range(0, len(args), 2):
            if _to_bool(_eval_node(args[i], ctx)):
                return 0 if args[i + 1] is None else _eval_node(args[i + 1], ctx)
        raise FormulaError("#N/A", "IFS 没有匹配条件")
    if name in ("AND", "OR", "XOR"):
        bools: list[bool] = []
        for a in args:
            v = _eval_node(a, ctx)
            vals = v if isinstance(v, list) else [v]
            for x in vals:
                if x is None or x == "":
                    continue
                bools.append(_to_bool(x))
        if not bools:
            raise FormulaError("#VALUE!", f"{name} 没有布尔参数")
        if name == "AND":
            return all(bools)
        if name == "OR":
            return any(bools)
        return sum(1 for b in bools if b) % 2 == 1
    if name == "NOT":
        if len(args) != 1:
            raise FormulaSyntaxError("NOT 需要 1 个参数")
        return not _to_bool(_scalar(_eval_node(args[0], ctx)))
    if name == "CHOOSE":
        if len(args) < 2:
            raise FormulaSyntaxError("CHOOSE 至少需要 2 个参数")
        idx = int(_to_number(_scalar(_eval_node(args[0], ctx))))
        if idx < 1 or idx >= len(args):
            raise FormulaError("#VALUE!", "CHOOSE 索引越界")
        return _eval_node(args[idx], ctx)
    if name == "ISBLANK":
        _require_arity(name, args, 1, 1)
        try:
            return _scalar(_eval_node(args[0], ctx)) is None
        except FormulaError:
            return False
    if name == "ISNUMBER":
        _require_arity(name, args, 1, 1)
        try:
            v = _scalar(_eval_node(args[0], ctx))
        except FormulaError:
            return False
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if name == "ISTEXT":
        _require_arity(name, args, 1, 1)
        try:
            v = _scalar(_eval_node(args[0], ctx))
        except FormulaError:
            return False
        return isinstance(v, str)
    if name == "ISLOGICAL":
        _require_arity(name, args, 1, 1)
        try:
            v = _scalar(_eval_node(args[0], ctx))
        except FormulaError:
            return False
        return isinstance(v, bool)
    if name == "ISERROR":
        _require_arity(name, args, 1, 1)
        try:
            _eval_node(args[0], ctx)
            return False
        except FormulaError:
            return True
    if name == "ISNA":
        _require_arity(name, args, 1, 1)
        try:
            _eval_node(args[0], ctx)
            return False
        except FormulaError as exc:
            return exc.code == "#N/A"
    if name == "ISERR":
        _require_arity(name, args, 1, 1)
        try:
            _eval_node(args[0], ctx)
            return False
        except FormulaError as exc:
            return exc.code != "#N/A"

    # ---- 普通函数：先求值所有参数 ----
    vals: list[Any] = []
    for a in args:
        if a is None:
            vals.append(None)
        else:
            vals.append(_eval_node(a, ctx))
    return _apply_function(name, vals)


def _apply_function(name: str, args: list[Any]) -> Any:
    if name == "SUM":
        return _norm_num(sum(_num_values(args)))
    if name == "PRODUCT":
        nums = _num_values(args)
        if not nums:
            return 0
        p: float | int = 1
        for x in nums:
            p *= x
        return _norm_num(p)
    if name in ("AVERAGE", "AVG"):
        nums = _num_values(args)
        if not nums:
            raise FormulaError("#DIV/0!")
        return _norm_num(sum(nums) / len(nums))
    if name == "COUNT":
        return sum(1 for a in args for v in (a if isinstance(a, list) else [a])
                   if isinstance(v, (int, float)) and not isinstance(v, bool))
    if name == "COUNTA":
        return sum(1 for v in _flat(args) if v is not None and v != "")
    if name == "COUNTBLANK":
        return sum(1 for v in _flat(args) if v is None or v == "")
    if name in ("MIN", "MAX"):
        nums = _num_values(args)
        if not nums:
            return 0
        return _norm_num(min(nums) if name == "MIN" else max(nums))
    if name == "MEDIAN":
        nums = sorted(_num_values(args))
        if not nums:
            raise FormulaError("#NUM!")
        n = len(nums)
        mid = nums[n // 2] if n % 2 else (nums[n // 2 - 1] + nums[n // 2]) / 2
        return _norm_num(mid)
    if name in ("STDEV", "STDEV.S"):
        nums = _num_values(args)
        if len(nums) < 2:
            raise FormulaError("#DIV/0!")
        m = sum(nums) / len(nums)
        return _norm_num(math.sqrt(sum((x - m) ** 2 for x in nums) / (len(nums) - 1)))
    if name in ("STDEVP", "STDEV.P"):
        nums = _num_values(args)
        if not nums:
            raise FormulaError("#DIV/0!")
        m = sum(nums) / len(nums)
        return _norm_num(math.sqrt(sum((x - m) ** 2 for x in nums) / len(nums)))
    if name in ("ROUND", "ROUNDUP", "ROUNDDOWN"):
        _require_arity(name, args, 1, 2)
        x = _to_number(_scalar(args[0]))
        digits = int(_to_number(_scalar(args[1]))) if len(args) > 1 and args[1] is not None else 0
        mode = {"ROUND": "round", "ROUNDUP": "up", "ROUNDDOWN": "down"}[name]
        return _excel_round(x, digits, mode)
    if name == "INT":
        _require_arity(name, args, 1, 1)
        return math.floor(_to_number(_scalar(args[0])))
    if name == "TRUNC":
        _require_arity(name, args, 1, 2)
        x = _to_number(_scalar(args[0]))
        digits = int(_to_number(_scalar(args[1]))) if len(args) > 1 and args[1] is not None else 0
        return _excel_round(x, digits, "down")
    if name == "ABS":
        _require_arity(name, args, 1, 1)
        return _norm_num(abs(_to_number(_scalar(args[0]))))
    if name == "SIGN":
        _require_arity(name, args, 1, 1)
        x = _to_number(_scalar(args[0]))
        return 1 if x > 0 else (-1 if x < 0 else 0)
    if name == "SQRT":
        _require_arity(name, args, 1, 1)
        x = _to_number(_scalar(args[0]))
        if x < 0:
            raise FormulaError("#NUM!")
        return _norm_num(math.sqrt(x))
    if name == "POWER":
        _require_arity(name, args, 2, 2)
        a = _to_number(_scalar(args[0]))
        b = _to_number(_scalar(args[1]))
        try:
            return _norm_num(float(a) ** float(b))
        except (OverflowError, ValueError):
            raise FormulaError("#NUM!")
    if name == "MOD":
        _require_arity(name, args, 2, 2)
        a = _to_number(_scalar(args[0]))
        b = _to_number(_scalar(args[1]))
        if b == 0:
            raise FormulaError("#DIV/0!")
        return _norm_num(a - b * math.floor(a / b))
    if name == "EXP":
        _require_arity(name, args, 1, 1)
        return _norm_num(math.exp(_to_number(_scalar(args[0]))))
    if name == "LN":
        _require_arity(name, args, 1, 1)
        x = _to_number(_scalar(args[0]))
        if x <= 0:
            raise FormulaError("#NUM!")
        return _norm_num(math.log(x))
    if name == "LOG10":
        _require_arity(name, args, 1, 1)
        x = _to_number(_scalar(args[0]))
        if x <= 0:
            raise FormulaError("#NUM!")
        return _norm_num(math.log10(x))
    if name == "LOG":
        _require_arity(name, args, 1, 2)
        x = _to_number(_scalar(args[0]))
        base = _to_number(_scalar(args[1])) if len(args) > 1 and args[1] is not None else 10
        if x <= 0 or base <= 0 or base == 1:
            raise FormulaError("#NUM!")
        return _norm_num(math.log(x, base))
    if name == "PI":
        _require_arity(name, args, 0, 0)
        return math.pi
    if name in ("CEILING", "FLOOR"):
        _require_arity(name, args, 1, 2)
        x = _to_number(_scalar(args[0]))
        sig = _to_number(_scalar(args[1])) if len(args) > 1 and args[1] is not None else 1
        if sig == 0:
            return 0
        if name == "FLOOR" and x < 0 and sig > 0:
            raise FormulaError("#NUM!")
        q = x / sig
        return _norm_num(math.ceil(q - 1e-12) * sig if name == "CEILING" else math.floor(q + 1e-12) * sig)

    # ---- 条件聚合 ----
    if name == "COUNTIF":
        if len(args) < 2:
            raise FormulaSyntaxError("COUNTIF 需要 2 个参数")
        rng = args[0] if isinstance(args[0], list) else [args[0]]
        match = _criterion_matcher(_scalar(args[1]))
        return sum(1 for v in rng if match(v))
    if name == "COUNTIFS":
        if len(args) < 2 or len(args) % 2:
            raise FormulaSyntaxError("COUNTIFS 需要成对的 区域,条件 参数")
        pairs = []
        for i in range(0, len(args), 2):
            rng = args[i] if isinstance(args[i], list) else [args[i]]
            pairs.append((rng, _criterion_matcher(_scalar(args[i + 1]))))
        n = min(len(r) for r, _ in pairs)
        return sum(1 for k in range(n) if all(m(r[k]) for r, m in pairs))
    if name in ("SUMIF", "AVERAGEIF"):
        if len(args) < 2:
            raise FormulaSyntaxError(f"{name} 至少需要 2 个参数")
        rng = args[0] if isinstance(args[0], list) else [args[0]]
        match = _criterion_matcher(_scalar(args[1]))
        sum_rng = args[2] if len(args) > 2 and args[2] is not None else rng
        sum_rng = sum_rng if isinstance(sum_rng, list) else [sum_rng]
        picked: list[float | int] = []
        for i, v in enumerate(rng):
            if match(v) and i < len(sum_rng):
                sv = sum_rng[i]
                _check_error(sv)
                if isinstance(sv, (int, float)) and not isinstance(sv, bool):
                    picked.append(sv)
        if name == "AVERAGEIF":
            if not picked:
                raise FormulaError("#DIV/0!")
            return _norm_num(sum(picked) / len(picked))
        return _norm_num(sum(picked))
    if name in ("SUMIFS", "AVERAGEIFS"):
        if len(args) < 3 or (len(args) - 1) % 2:
            raise FormulaSyntaxError(f"{name} 需要 汇总区域 加上成对的 区域,条件 参数")
        sum_rng = args[0] if isinstance(args[0], list) else [args[0]]
        pairs = []
        for i in range(1, len(args), 2):
            rng = args[i] if isinstance(args[i], list) else [args[i]]
            pairs.append((rng, _criterion_matcher(_scalar(args[i + 1]))))
        picked = []
        for i, sv in enumerate(sum_rng):
            if all(i < len(r) and m(r[i]) for r, m in pairs):
                _check_error(sv)
                if isinstance(sv, (int, float)) and not isinstance(sv, bool):
                    picked.append(sv)
        if name == "AVERAGEIFS":
            if not picked:
                raise FormulaError("#DIV/0!")
            return _norm_num(sum(picked) / len(picked))
        return _norm_num(sum(picked))
    if name == "SUMPRODUCT":
        arrays = []
        for a in args:
            arr = a if isinstance(a, list) else [a]
            arrays.append(arr)
        if not arrays:
            return 0
        n = len(arrays[0])
        if any(len(a) != n for a in arrays):
            raise FormulaError("#VALUE!", "SUMPRODUCT 各数组长度不一致")
        total: float | int = 0
        for i in range(n):
            p: float | int = 1
            for a in arrays:
                v = a[i]
                _check_error(v)
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    p = 0
                    break
                p *= v
            total += p
        return _norm_num(total)
    if name == "SUBTOTAL":
        if len(args) < 2:
            raise FormulaSyntaxError("SUBTOTAL 至少需要 2 个参数")
        code = int(_to_number(_scalar(args[0])))
        base = code - 100 if code > 100 else code
        rest = args[1:]
        mapping = {1: "AVERAGE", 2: "COUNT", 3: "COUNTA", 4: "MAX", 5: "MIN", 6: "PRODUCT",
                   7: "STDEV", 8: "STDEVP", 9: "SUM"}
        if base not in mapping:
            raise UnsupportedFormula(f"不支持的 SUBTOTAL 功能号 {code}")
        return _apply_function(mapping[base], rest)

    # ---- 文本函数 ----
    if name in ("CONCAT", "CONCATENATE"):
        return "".join(_to_text(v) for v in _flat(args))
    if name == "LEN":
        _require_arity(name, args, 1, 1)
        return len(_to_text(_scalar(args[0])))
    if name == "LEFT":
        _require_arity(name, args, 1, 2)
        s = _to_text(_scalar(args[0]))
        n = int(_to_number(_scalar(args[1]))) if len(args) > 1 and args[1] is not None else 1
        if n < 0:
            raise FormulaError("#VALUE!")
        return s[:n]
    if name == "RIGHT":
        _require_arity(name, args, 1, 2)
        s = _to_text(_scalar(args[0]))
        n = int(_to_number(_scalar(args[1]))) if len(args) > 1 and args[1] is not None else 1
        if n < 0:
            raise FormulaError("#VALUE!")
        return s[-n:] if n else ""
    if name == "MID":
        _require_arity(name, args, 3, 3)
        s = _to_text(_scalar(args[0]))
        start = int(_to_number(_scalar(args[1])))
        num = int(_to_number(_scalar(args[2])))
        if start < 1 or num < 0:
            raise FormulaError("#VALUE!")
        return s[start - 1:start - 1 + num]
    if name == "LOWER":
        _require_arity(name, args, 1, 1)
        return _to_text(_scalar(args[0])).lower()
    if name == "UPPER":
        _require_arity(name, args, 1, 1)
        return _to_text(_scalar(args[0])).upper()
    if name == "TRIM":
        _require_arity(name, args, 1, 1)
        return re.sub(r" +", " ", _to_text(_scalar(args[0])).strip())
    if name == "EXACT":
        _require_arity(name, args, 2, 2)
        return _to_text(_scalar(args[0])) == _to_text(_scalar(args[1]))
    if name == "SUBSTITUTE":
        _require_arity(name, args, 3, 4)
        s = _to_text(_scalar(args[0]))
        old = _to_text(_scalar(args[1]))
        new = _to_text(_scalar(args[2]))
        if old == "":
            return s
        if len(args) > 3 and args[3] is not None:
            inst = int(_to_number(_scalar(args[3])))
            pos = -1
            for _ in range(inst):
                pos = s.find(old, pos + 1)
                if pos < 0:
                    return s
            return s[:pos] + new + s[pos + len(old):]
        return s.replace(old, new)
    if name == "REPLACE":
        _require_arity(name, args, 4, 4)
        s = _to_text(_scalar(args[0]))
        start = int(_to_number(_scalar(args[1])))
        num = int(_to_number(_scalar(args[2])))
        new = _to_text(_scalar(args[3]))
        if start < 1 or num < 0:
            raise FormulaError("#VALUE!")
        return s[:start - 1] + new + s[start - 1 + num:]
    if name in ("FIND", "SEARCH"):
        _require_arity(name, args, 2, 3)
        needle = _to_text(_scalar(args[0]))
        hay = _to_text(_scalar(args[1]))
        start = int(_to_number(_scalar(args[2]))) if len(args) > 2 and args[2] is not None else 1
        if start < 1:
            raise FormulaError("#VALUE!")
        if name == "SEARCH":
            pos = hay.lower().find(needle.lower(), start - 1)
        else:
            pos = hay.find(needle, start - 1)
        if pos < 0:
            raise FormulaError("#VALUE!")
        return pos + 1
    if name == "VALUE":
        _require_arity(name, args, 1, 1)
        s = _to_text(_scalar(args[0])).strip().replace(",", "")
        if s.startswith("¥") or s.startswith("$"):
            s = s[1:]
        try:
            if s.endswith("%"):
                return float(s[:-1]) / 100.0
            return _norm_num(float(s))
        except ValueError:
            raise FormulaError("#VALUE!")
    if name in ("TRUE", "FALSE"):
        return name == "TRUE"

    raise UnsupportedFormula(f"本地求值器不支持函数 {name}()")


def evaluate_ast(node: Any, ctx: EvalContext) -> Any:
    """对 AST 求值；可能抛 FormulaError / UnsupportedFormula。"""
    try:
        result = _eval_node(node, ctx)
    except FormulaError:
        raise
    except UnsupportedFormula:
        raise
    except FormulaSyntaxError:
        raise
    except RecursionError:
        raise UnsupportedFormula("公式嵌套过深")
    except (OverflowError, ZeroDivisionError, ValueError) as exc:
        raise FormulaError("#NUM!", str(exc)) from exc
    if isinstance(result, list):
        if len(result) == 1:
            result = result[0]
        else:
            raise UnsupportedFormula("公式结果是一个区域（数组），本地求值器不支持")
    return _check_error(result)


def evaluate(formula: str, ctx: EvalContext) -> Any:
    """解析并求值一个公式；返回 Python 标量（int/float/str/bool/None）。"""
    ast = parse_formula(formula, ctx.current_sheet)
    return evaluate_ast(ast, ctx)


# ---------------------------------------------------------------------------
# 相对引用平移（条件格式公式的近似预览）
# ---------------------------------------------------------------------------
def shift_ast(node: Any, dr: int, dc: int) -> Any:
    """把 AST 中的相对引用平移 (dr, dc) 行/列（绝对引用 $ 保持不动）。"""
    if node is None:
        return None
    if isinstance(node, Cell):
        r = node.row if node.row_abs else node.row + dr
        c = node.col if node.col_abs else node.col + dc
        return Cell(node.sheet, r, c, node.row_abs, node.col_abs)
    if isinstance(node, Range):
        r1 = node.r1 if node.r1_abs else node.r1 + dr
        r2 = node.r2 if node.r2_abs else node.r2 + dr
        c1 = node.c1 if node.c1_abs else node.c1 + dc
        c2 = node.c2 if node.c2_abs else node.c2 + dc
        return Range(node.sheet, r1, c1, r2, c2, whole_col=node.whole_col,
                     r1_abs=node.r1_abs, c1_abs=node.c1_abs, r2_abs=node.r2_abs, c2_abs=node.c2_abs)
    if isinstance(node, Unary):
        return Unary(node.op, shift_ast(node.operand, dr, dc))
    if isinstance(node, Percent):
        return Percent(shift_ast(node.operand, dr, dc))
    if isinstance(node, Binary):
        return Binary(node.op, shift_ast(node.left, dr, dc), shift_ast(node.right, dr, dc))
    if isinstance(node, Call):
        return Call(node.name, tuple(shift_ast(a, dr, dc) for a in node.args))
    return node


# ---------------------------------------------------------------------------
# 公式审计
# ---------------------------------------------------------------------------
_MAGIC_SKIP_ARGS: dict[str, set[int]] = {
    "ROUND": {1}, "ROUNDUP": {1}, "ROUNDDOWN": {1}, "TRUNC": {1},
    "SUBTOTAL": {0}, "AGGREGATE": {0, 1}, "TEXT": {1},
    "VLOOKUP": {2}, "HLOOKUP": {2}, "FIXED": {1}, "DOLLAR": {1},
}


@dataclass
class FormulaInfo:
    """一条公式的静态审计结果。"""

    formula: str
    ast: Any = None
    syntax_error: Optional[str] = None
    functions: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    refs: list[Ref | RangeRef] = field(default_factory=list)
    magic_numbers: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.syntax_error is None


def _walk_info(node: Any, info: FormulaInfo, skip_magic: bool = False) -> None:
    if node is None:
        return
    if isinstance(node, Number):
        if not skip_magic:
            v = node.value
            if v in (0, 1) or isinstance(v, bool):
                return
            kind = "ratio" if 0 < abs(float(v)) < 1 else "number"
            info.magic_numbers.append({"value": v, "kind": kind})
        return
    if isinstance(node, (Text, Bool, ErrLit)):
        return
    if isinstance(node, Cell):
        info.refs.append(Ref(node.sheet, node.row, node.col, node.row_abs, node.col_abs))
        return
    if isinstance(node, Range):
        info.refs.append(RangeRef(node.sheet, node.r1, node.c1, node.r2, node.c2,
                                  whole_col=node.whole_col, r1_abs=node.r1_abs, c1_abs=node.c1_abs,
                                  r2_abs=node.r2_abs, c2_abs=node.c2_abs))
        return
    if isinstance(node, Name):
        info.names.append(node.name)
        return
    if isinstance(node, Unary):
        # -0.15 之类的负字面量：把符号带进魔法数报告
        if isinstance(node.operand, Number) and not skip_magic and node.op == "-":
            v = -node.operand.value
            if v not in (0, 1, -1):
                kind = "ratio" if 0 < abs(float(v)) < 1 else "number"
                info.magic_numbers.append({"value": _norm_num(float(v)), "kind": kind})
            return
        _walk_info(node.operand, info, skip_magic)
        return
    if isinstance(node, Percent):
        if isinstance(node.operand, Number) and not skip_magic:
            v = float(node.operand.value) / 100.0
            if v not in (0, 1):
                info.magic_numbers.append({"value": _norm_num(v), "kind": "ratio"})
            return
        _walk_info(node.operand, info, skip_magic)
        return
    if isinstance(node, Binary):
        _walk_info(node.left, info, skip_magic)
        _walk_info(node.right, info, skip_magic)
        return
    if isinstance(node, Call):
        info.functions.append(node.name)
        skips = _MAGIC_SKIP_ARGS.get(node.name, set())
        for idx, a in enumerate(node.args):
            _walk_info(a, info, skip_magic or idx in skips)
        return


def analyze_formula(formula: str, current_sheet: Optional[str] = None) -> FormulaInfo:
    """静态分析公式：函数、引用、硬编码数字；语法错误写入 syntax_error。"""
    info = FormulaInfo(formula=str(formula))
    try:
        ast = parse_formula(formula, current_sheet)
    except FormulaSyntaxError as exc:
        info.syntax_error = str(exc)
        return info
    except UnsupportedFormula as exc:  # pragma: no cover
        info.syntax_error = None
        info.names.append(str(exc))
        return info
    info.ast = ast
    _walk_info(ast, info)
    return info


__all__ = [
    "MAX_ROW", "MAX_COL", "ERROR_LITERALS", "FormulaError", "FormulaSyntaxError", "UnsupportedFormula",
    "CircularReferenceError", "Ref", "RangeRef", "col_to_num", "num_to_col", "cell_to_rc", "rc_to_cell",
    "split_sheet_ref", "parse_ref_text", "parse_formula", "normalize_formula", "EvalContext",
    "evaluate_ast", "evaluate", "shift_ast", "FormulaInfo", "analyze_formula",
]
