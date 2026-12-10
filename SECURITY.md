# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 0.1.x   | :white_check_mark: |

## Reporting a Vulnerability

Please report security issues privately instead of opening a public GitHub issue.

1. Email `112492415+jian-hong@users.noreply.github.com` with a description, impact assessment, and reproduction steps.
2. Allow up to 5 business days for an initial response.
3. Do not disclose the issue publicly until maintainers confirm a fix or accepted risk.

## Threat Model Notes

`flowdag` intentionally runs user-defined plans with tools that read files, perform HTTP GET requests, and evaluate sandboxed expressions. Treat plan JSON and task strings as **trusted code** in production deployments unless you restrict tool registrations and workspace roots.

Default protections:

- File reads are confined under `ToolContext.workspace_root`.
- `http_get` blocks non-public addresses unless `allow_private_hosts=True`.
- `python_eval` uses an AST allowlist (no imports, no `exec`, no shell).

If you discover a sandbox escape, SSRF bypass, or path traversal, please report it with a minimal reproduction plan.