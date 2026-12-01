"""Rich console helpers for CLI output."""

from __future__ import annotations

from typing import Any, Mapping

from rich.console import Console
from rich.prompt import Confirm, Prompt
from rich.table import Table

_console: Console | None = None


def console() -> Console:
    global _console
    if _console is None:
        _console = Console()
    return _console


def ask_text(label: str, *, default: str = "", required: bool = False) -> str:
    while True:
        kwargs: dict[str, Any] = {"default": default} if default else {"default": ""}
        if not default:
            kwargs["show_default"] = False
        value = Prompt.ask(label, **kwargs).strip()
        if value or not required:
            return value
        console().print("[yellow]This field is required.[/yellow]")


def ask_yes(label: str, *, default: bool) -> bool:
    return Confirm.ask(label, default=default)


def progress(message: str, *, dim: bool = False) -> None:
    """Stdout progress for long MCP/browser steps. No-op when not a TTY."""
    out = console()
    if not out.is_terminal:
        return
    style = "dim" if dim else None
    out.print(message, style=style, highlight=False)


def print_kv_table(title: str, rows: Mapping[str, Any]) -> None:
    table = Table(title=title, show_header=False, box=None, padding=(0, 2))
    table.add_column(style="dim")
    table.add_column()
    for key, value in rows.items():
        table.add_row(str(key), str(value))
    console().print(table)
