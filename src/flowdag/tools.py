"""Shell-safe tool registry, AST expression sandbox stub, and data transforms."""

from __future__ import annotations

import ast
import csv
import html
import io
import ipaddress
import json
import operator
import socket
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ToolError(RuntimeError):
    """Base error raised during tool or transform execution."""


class ToolSafetyError(ToolError):
    """Non-retryable error raised when a safety boundary is violated."""


class UnknownToolError(ToolError):
    """Non-retryable error raised when a requested tool or transform is unregistered."""


@dataclass(slots=True)
class ToolContext:
    workspace_root: Path
    artifacts_dir: Path
    step_id: str
    upstream_outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    allow_private_hosts: bool = False


ToolHandler = Callable[[dict[str, Any], ToolContext], dict[str, Any]]


def _resolve_confined_path(workspace_root: Path, raw_path: str) -> Path:
    if not raw_path or "\x00" in raw_path:
        raise ToolSafetyError("Invalid empty or null-containing file path.")
    root = workspace_root.resolve()
    candidate = (root / raw_path).resolve()
    if not candidate.is_relative_to(root):
        raise ToolSafetyError(f"Path {raw_path!r} escapes workspace root {str(root)!r}.")
    return candidate


def tool_file_read(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    raw_path = str(params.get("path", "")).strip()
    max_bytes = int(params.get("max_bytes", 1_000_000))
    target = _resolve_confined_path(ctx.workspace_root, raw_path)

    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: {raw_path}")

    size = target.stat().st_size
    if size > max_bytes:
        raise ToolSafetyError(
            f"File {raw_path!r} is {size} bytes, exceeding limit of {max_bytes} bytes."
        )

    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError(f"File {raw_path!r} is not valid UTF-8 text.") from exc
    return {
        "path": raw_path,
        "size_bytes": size,
        "line_count": len(content.splitlines()),
        "content": content,
    }


def validate_http_url_target(url: str, allow_private_hosts: bool) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ToolSafetyError(
            f"Disallowed URL {url!r}; only http and https URLs with a hostname are allowed."
        )

    if not allow_private_hosts:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise ToolError(f"DNS resolution failed for {parsed.hostname!r}: {exc}") from exc

        for info in infos:
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                raise ToolSafetyError(
                    f"Blocked request to non-public address {ip_str} for host {parsed.hostname!r}."
                )
    return parsed


class _NoHttpRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disallow automatic redirects so SSRF checks cannot be bypassed via 3xx hops."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise ToolSafetyError(
            f"HTTP redirect from {req.full_url!r} to {newurl!r} is not allowed."
        )


_HTTP_OPENER = urllib.request.build_opener(_NoHttpRedirectHandler)


def tool_http_get(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    url = str(params.get("url", "")).strip()
    max_bytes = int(params.get("max_bytes", 500_000))
    timeout_s = float(params.get("timeout_s", 5.0))
    validate_http_url_target(url, allow_private_hosts=ctx.allow_private_hosts)

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "flowdag/0.1 (+https://github.com/jian-hong/flowdag)"},
        method="GET",
    )
    with _HTTP_OPENER.open(req, timeout=timeout_s) as resp:
        raw_bytes = resp.read(max_bytes + 1)
        if len(raw_bytes) > max_bytes:
            raise ToolSafetyError(f"HTTP response from {url!r} exceeded {max_bytes} bytes.")
        content_type = resp.headers.get("Content-Type", "text/plain")
        charset = resp.headers.get_content_charset() or "utf-8"
        body = raw_bytes.decode(charset, errors="replace")
        return {
            "url": url,
            "status": int(resp.status),
            "content_type": content_type,
            "size_bytes": len(raw_bytes),
            "body": body,
        }


_SAFE_FUNCS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "float": float,
    "int": int,
    "len": len,
    "max": max,
    "min": min,
    "round": round,
    "sorted": sorted,
    "sum": sum,
}

_BINARY_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

_CMP_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def safe_eval_expr(expression: str, variables: dict[str, Any] | None = None) -> Any:
    """Evaluate a pure arithmetic/data expression via an AST allowlist without eval()."""
    if not expression or len(expression) > 2000:
        raise ToolSafetyError("Expression must be non-empty and at most 2000 characters.")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolSafetyError(f"Invalid expression syntax: {exc.msg}") from exc

    if sum(1 for _ in ast.walk(tree)) > 250:
        raise ToolSafetyError("Expression exceeds maximum AST complexity (250 nodes).")

    env = dict(variables or {})

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, int | float | str | bool) or node.value is None:
                return node.value
            raise ToolSafetyError(f"Disallowed literal type: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if node.id in env:
                return env[node.id]
            raise ToolSafetyError(f"Unknown or disallowed identifier: {node.id!r}")
        if isinstance(node, ast.List):
            return [_eval(elt) for elt in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(_eval(elt) for elt in node.elts)
        if isinstance(node, ast.Dict):
            return {
                _eval(k): _eval(v)
                for k, v in zip(node.keys, node.values, strict=True)
                if k is not None
            }
        if isinstance(node, ast.UnaryOp):
            op_fn = _UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise ToolSafetyError(f"Disallowed unary operator: {type(node.op).__name__}")
            return op_fn(_eval(node.operand))
        if isinstance(node, ast.BinOp):
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow):
                if not isinstance(right, int | float) or abs(right) > 100:
                    raise ToolSafetyError("Exponent magnitude capped at 100 in sandbox.")
                return left**right
            if (
                isinstance(node.op, ast.Mult)
                and isinstance(left, str | list | tuple)
                and isinstance(right, int)
                and right > 10_000
            ):
                raise ToolSafetyError("Sequence repetition capped at 10000 in sandbox.")
            bin_fn = _BINARY_OPS.get(type(node.op))
            if bin_fn is None:
                raise ToolSafetyError(f"Disallowed binary operator: {type(node.op).__name__}")
            return bin_fn(left, right)
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result: Any = True
                for val_node in node.values:
                    result = _eval(val_node)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for val_node in node.values:
                    result = _eval(val_node)
                    if result:
                        return result
                return result
            raise ToolSafetyError(f"Disallowed boolean operator: {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comparator in zip(node.ops, node.comparators, strict=True):
                cmp_fn = _CMP_OPS.get(type(op))
                if cmp_fn is None:
                    raise ToolSafetyError(f"Disallowed comparison: {type(op).__name__}")
                right = _eval(comparator)
                if not cmp_fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return _eval(node.body) if _eval(node.test) else _eval(node.orelse)
        if isinstance(node, ast.Subscript):
            target = _eval(node.value)
            key = _eval(node.slice)
            return target[key]
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                func_name = ast.unparse(node.func)
                raise ToolSafetyError(f"Disallowed function call in sandbox: {func_name!r}")
            if node.keywords:
                raise ToolSafetyError("Keyword arguments are not supported in sandbox calls.")
            args = [_eval(arg) for arg in node.args]
            return _SAFE_FUNCS[node.func.id](*args)
        raise ToolSafetyError(f"Disallowed AST construct in sandbox: {type(node).__name__}")

    value = _eval(tree)
    if isinstance(value, complex):
        raise ToolSafetyError("Complex numbers are not supported in sandbox results.")
    _json_safe_preview(value)
    return value


def _json_safe_preview(value: Any) -> None:
    try:
        json.dumps(value)
    except TypeError as exc:
        raise ToolSafetyError(
            f"Sandbox result type {type(value).__name__} is not JSON-serializable."
        ) from exc


def tool_python_eval(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    expression = str(params.get("expression", "")).strip()
    variables = dict(params.get("vars") or {})
    variables.setdefault("upstream", ctx.upstream_outputs)
    value = safe_eval_expr(expression, variables=variables)
    return {
        "expression": expression,
        "result": value,
    }


def _select_upstream(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    source_step = params.get("source_step")
    if source_step:
        if source_step not in ctx.upstream_outputs:
            raise ToolError(f"Missing upstream step output for {source_step!r}.")
        return ctx.upstream_outputs[source_step]
    if not ctx.upstream_outputs:
        raise ToolError(f"Step {ctx.step_id!r} requires at least one upstream output.")
    first_key = next(iter(ctx.upstream_outputs))
    return ctx.upstream_outputs[first_key]


def transform_csv_summary(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    upstream = _select_upstream(params, ctx)
    csv_text = str(upstream.get("content", ""))
    reader = csv.DictReader(io.StringIO(csv_text))
    columns = list(reader.fieldnames or [])
    if not columns:
        raise ToolError("CSV input contains no header columns.")

    raw_rows: list[dict[str, str]] = [dict(row) for row in reader]
    numeric_series: dict[str, list[float]] = {col: [] for col in columns}
    non_numeric_counts: dict[str, int] = {col: 0 for col in columns}

    for row in raw_rows:
        for col in columns:
            cell = (row.get(col) or "").strip()
            if cell == "":
                continue
            try:
                numeric_series[col].append(float(cell.replace(",", "")))
            except ValueError:
                non_numeric_counts[col] += 1

    numeric_columns: dict[str, dict[str, float | int]] = {}
    label_column: str | None = None
    for col in columns:
        vals = numeric_series[col]
        if vals and non_numeric_counts[col] == 0:
            total = sum(vals)
            numeric_columns[col] = {
                "count": len(vals),
                "sum": round(total, 4),
                "mean": round(total / len(vals), 4),
                "min": round(min(vals), 4),
                "max": round(max(vals), 4),
            }
        elif label_column is None:
            label_column = col

    if label_column is None:
        label_column = columns[0]

    return {
        "source_path": upstream.get("path"),
        "row_count": len(raw_rows),
        "column_count": len(columns),
        "columns": columns,
        "label_column": label_column,
        "numeric_columns": numeric_columns,
        "rows": raw_rows[:200],
    }


def _render_bar_chart_svg(
    title: str,
    label_col: str,
    value_col: str,
    points: list[tuple[str, float]],
) -> str:
    width = 680
    height = 380
    pad_left = 76
    pad_right = 32
    pad_top = 64
    pad_bottom = 68
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    max_val = max((max(v, 0.0) for _, v in points), default=1.0)
    if max_val <= 0:
        max_val = 1.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">',
        '  <rect width="100%" height="100%" rx="10" fill="#0f172a"/>',
        f'  <text x="{pad_left}" y="36" fill="#f8fafc" font-family="monospace" '
        f'font-size="16" font-weight="bold">{html.escape(title)}</text>',
        f'  <text x="{pad_left}" y="52" fill="#94a3b8" font-family="monospace" '
        f'font-size="11">{html.escape(value_col)} by {html.escape(label_col)}</text>',
    ]

    for tick_idx in range(5):
        frac = tick_idx / 4
        y = pad_top + plot_h - (frac * plot_h)
        tick_val = max_val * frac
        tick_str = f"{tick_val:,.0f}" if max_val >= 10 else f"{tick_val:.2f}"
        lines.append(
            f'  <line x1="{pad_left}" y1="{y:.1f}" x2="{width - pad_right}" y2="{y:.1f}" '
            'stroke="#1e293b" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="{pad_left - 10}" y="{y + 4:.1f}" text-anchor="end" '
            f'fill="#94a3b8" font-family="monospace" font-size="11">{tick_str}</text>'
        )

    n = max(len(points), 1)
    slot_w = plot_w / n
    bar_w = min(64.0, slot_w * 0.62)

    for idx, (label, val) in enumerate(points):
        clamped = max(val, 0.0)
        bar_h = (clamped / max_val) * plot_h
        x = pad_left + idx * slot_w + (slot_w - bar_w) / 2
        y = pad_top + plot_h - bar_h
        val_label = f"{val:g}"
        short_label = label if len(label) <= 12 else label[:11] + "."

        lines.append(
            f'  <rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
            'rx="4" fill="#38bdf8"/>'
        )
        lines.append(
            f'  <text x="{x + bar_w / 2:.1f}" y="{y - 8:.1f}" text-anchor="middle" '
            f'fill="#e2e8f0" font-family="monospace" font-size="11">{html.escape(val_label)}</text>'
        )
        lines.append(
            f'  <text x="{x + bar_w / 2:.1f}" y="{pad_top + plot_h + 22:.1f}" '
            'text-anchor="middle" fill="#cbd5e1" font-family="monospace" '
            f'font-size="11">{html.escape(short_label)}</text>'
        )

    lines.append(
        f'  <line x1="{pad_left}" y1="{pad_top + plot_h}" x2="{width - pad_right}" '
        f'y2="{pad_top + plot_h}" stroke="#475569" stroke-width="1.5"/>'
    )
    lines.append("</svg>\n")
    return "\n".join(lines)


def transform_svg_bar_chart(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    summary = _select_upstream(params, ctx)
    numeric_cols: dict[str, Any] = summary.get("numeric_columns") or {}
    if not numeric_cols:
        raise ToolError("Cannot plot chart: upstream CSV summary has no numeric columns.")

    requested_col = params.get("value_column")
    if requested_col:
        if requested_col not in numeric_cols:
            raise ToolError(f"Column {requested_col!r} is not a numeric CSV column.")
        value_col = str(requested_col)
    else:
        value_col = next(iter(numeric_cols))

    label_col = str(params.get("label_column") or summary.get("label_column") or "row")
    rows: list[dict[str, Any]] = summary.get("rows") or []

    points: list[tuple[str, float]] = []
    for idx, row in enumerate(rows):
        raw_val = str(row.get(value_col, "")).strip()
        if not raw_val:
            continue
        label = str(row.get(label_col, f"row_{idx + 1}")).strip() or f"row_{idx + 1}"
        points.append((label, float(raw_val.replace(",", ""))))

    if not points:
        raise ToolError(f"No plottable numeric rows found for column {value_col!r}.")

    title = str(params.get("title") or f"{value_col} by {label_col}")
    svg = _render_bar_chart_svg(title, label_col, value_col, points)

    ctx.artifacts_dir.mkdir(parents=True, exist_ok=True)
    svg_artifact_path = ctx.artifacts_dir / f"{ctx.step_id}.svg"
    svg_artifact_path.write_text(svg, encoding="utf-8")
    extra_files = [str(svg_artifact_path)]

    output_path_raw = params.get("output_path")
    if output_path_raw:
        out_target = _resolve_confined_path(ctx.workspace_root, str(output_path_raw))
        out_target.parent.mkdir(parents=True, exist_ok=True)
        out_target.write_text(svg, encoding="utf-8")
        extra_files.append(str(out_target))

    return {
        "chart_path": str(svg_artifact_path),
        "title": title,
        "label_column": label_col,
        "value_column": value_col,
        "point_count": len(points),
        "points": [{"label": lbl, "value": val} for lbl, val in points],
        "_extra_files": extra_files,
    }


def transform_text_stats(params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    upstream = _select_upstream(params, ctx)
    text = str(upstream.get("content") or upstream.get("body") or "")
    words = text.split()
    lines = text.splitlines()
    return {
        "char_count": len(text),
        "word_count": len(words),
        "line_count": len(lines),
        "preview": text[:240],
    }


class Registry:
    """Named registry for shell-safe tools or data transforms."""

    def __init__(self, kind_label: str) -> None:
        self._kind_label = kind_label
        self._handlers: dict[str, ToolHandler] = {}
        self._descriptions: dict[str, str] = {}

    def register(self, name: str, handler: ToolHandler, description: str = "") -> None:
        if not name or not name.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"Invalid {self._kind_label} name: {name!r}")
        self._handlers[name] = handler
        self._descriptions[name] = description

    def names(self) -> list[str]:
        return sorted(self._handlers)

    def has(self, name: str) -> bool:
        return name in self._handlers

    def invoke(self, name: str, params: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        handler = self._handlers.get(name)
        if handler is None:
            raise UnknownToolError(f"Unknown {self._kind_label}: {name!r}")
        return handler(params, ctx)


def default_tool_registry() -> Registry:
    reg = Registry("tool")
    reg.register(
        "file_read",
        tool_file_read,
        "Read UTF-8 text file confined within workspace_root.",
    )
    reg.register(
        "http_get",
        tool_http_get,
        "Perform shell-safe HTTP(S) GET with SSRF protection.",
    )
    reg.register(
        "python_eval",
        tool_python_eval,
        "Evaluate pure expressions in an AST-restricted sandbox stub.",
    )
    return reg


def default_transform_registry() -> Registry:
    reg = Registry("transform")
    reg.register(
        "csv_summary",
        transform_csv_summary,
        "Compute exact row count and numeric column statistics from CSV text.",
    )
    reg.register(
        "svg_bar_chart",
        transform_svg_bar_chart,
        "Render a self-contained SVG bar chart from csv_summary output.",
    )
    reg.register(
        "text_stats",
        transform_text_stats,
        "Compute character, word, and line counts on text inputs.",
    )
    return reg
