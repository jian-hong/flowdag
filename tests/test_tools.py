from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from flowdag.tools import (
    ToolContext,
    ToolSafetyError,
    default_tool_registry,
    default_transform_registry,
    safe_eval_expr,
)


def _make_ctx(
    tmp_path: Path,
    upstream: dict | None = None,
    allow_private_hosts: bool = False,
) -> ToolContext:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    return ToolContext(
        workspace_root=tmp_path,
        artifacts_dir=artifacts_dir,
        step_id="test_step",
        upstream_outputs=upstream or {},
        allow_private_hosts=allow_private_hosts,
    )


def test_file_read_within_workspace_and_blocks_path_traversal(tmp_path: Path) -> None:
    sample = tmp_path / "notes.txt"
    sample.write_text("alpha\nbeta\n", encoding="utf-8")
    tools = default_tool_registry()
    ctx = _make_ctx(tmp_path)

    out = tools.invoke("file_read", {"path": "notes.txt"}, ctx)
    assert out["line_count"] == 2
    assert out["content"] == "alpha\nbeta\n"

    with pytest.raises(ToolSafetyError, match="escapes workspace"):
        tools.invoke("file_read", {"path": "../outside.txt"}, ctx)


def test_python_eval_sandbox_allows_pure_math_and_blocks_escapes() -> None:
    val = safe_eval_expr("round(sum(items) / len(items), 2)", variables={"items": [10, 20, 33]})
    assert val == 21.0

    with pytest.raises(ToolSafetyError, match="Complex numbers"):
        safe_eval_expr("(-1) ** 0.5")

    for unsafe in [
        "__import__('os').system('id')",
        "(1).__class__.__mro__",
        "open('/etc/passwd')",
        "10 ** 500",
        "'x' * 50000",
    ]:
        with pytest.raises(ToolSafetyError):
            safe_eval_expr(unsafe)


def test_http_get_rejects_http_redirects(tmp_path: Path) -> None:
    tools = default_tool_registry()

    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1/evil")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"pwned")

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}/start"
        with pytest.raises(ToolSafetyError, match="redirect"):
            tools.invoke("http_get", {"url": url}, _make_ctx(tmp_path, allow_private_hosts=True))
    finally:
        server.shutdown()
        server.server_close()


def test_http_get_blocks_unsafe_urls_and_fetches_when_allowed(tmp_path: Path) -> None:
    tools = default_tool_registry()

    with pytest.raises(ToolSafetyError, match="Disallowed URL"):
        tools.invoke("http_get", {"url": "file:///etc/passwd"}, _make_ctx(tmp_path))

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = b'{"ok": true, "items": 3}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}/health"
        with pytest.raises(ToolSafetyError, match="non-public address"):
            tools.invoke("http_get", {"url": url}, _make_ctx(tmp_path, allow_private_hosts=False))

        resp = tools.invoke("http_get", {"url": url}, _make_ctx(tmp_path, allow_private_hosts=True))
        assert resp["status"] == 200
        assert '"items": 3' in resp["body"]
    finally:
        server.shutdown()
        server.server_close()


def test_csv_summary_and_svg_bar_chart_exact_numbers(tmp_path: Path) -> None:
    csv_content = "quarter,revenue,orders\nQ1,42000,120\nQ2,47500,135\nQ3,51000,142\nQ4,58000,163\n"
    transforms = default_transform_registry()

    summary = transforms.invoke(
        "csv_summary",
        {"source_step": "read_csv"},
        _make_ctx(tmp_path, upstream={"read_csv": {"path": "sales.csv", "content": csv_content}}),
    )
    assert summary["row_count"] == 4
    assert summary["label_column"] == "quarter"
    assert summary["numeric_columns"]["revenue"] == {
        "count": 4,
        "sum": 198500.0,
        "mean": 49625.0,
        "min": 42000.0,
        "max": 58000.0,
    }
    assert summary["numeric_columns"]["orders"]["sum"] == 560.0

    chart = transforms.invoke(
        "svg_bar_chart",
        {"source_step": "profile_csv", "output_path": "out/chart.svg"},
        _make_ctx(tmp_path, upstream={"profile_csv": summary}),
    )
    assert chart["point_count"] == 4
    svg_text = (tmp_path / "out" / "chart.svg").read_text(encoding="utf-8")
    assert svg_text.startswith("<svg")
    assert "42000" in svg_text
    assert "58000" in svg_text
