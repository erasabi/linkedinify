"""Load config.yaml plus optional .env overrides."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]


def repo_root() -> Path:
    return REPO_ROOT


@dataclass
class AppConfig:
    raw: dict[str, Any]
    root: Path
    config_path: Path
    db_path: Path
    log_path: Path
    reports_dir: Path
    dry_run_default: bool = False

    def resolve_path(self, raw: str | Path) -> Path:
        """Resolve a config path relative to the config file, then the install root."""
        expanded = Path(os.path.expanduser(str(raw)))
        if expanded.is_absolute():
            return expanded
        from_config = self.config_path.parent / expanded
        if from_config.is_file():
            return from_config
        return _expand(raw, self.root)

    def section(self, name: str) -> dict[str, Any]:
        value = self.raw.get(name, {})
        return value if isinstance(value, dict) else {}


def _expand(path: str | Path, root: Path) -> Path:
    expanded = Path(os.path.expanduser(str(path)))
    if not expanded.is_absolute():
        expanded = root / expanded
    return expanded


def example_config_path() -> Path:
    return REPO_ROOT / "config.example.yaml"


def default_config_path() -> Path:
    """Home config for a real install. Tests and a fresh tree use the example."""
    env = os.environ.get("LINKEDINIFY_CONFIG") or os.environ.get("LINKEDIN_AGENT_CONFIG")
    if env:
        path = Path(env)
        return path if path.is_absolute() else REPO_ROOT / path
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        home = xdg_config_dir() / "config.yaml"
        if home.is_file():
            return home
    return example_config_path()


def load_config(config_path: str | Path | None = None) -> AppConfig:
    load_dotenv(REPO_ROOT / ".env")
    path = Path(config_path) if config_path else default_config_path()
    if not path.is_absolute():
        path = REPO_ROOT / path
    with path.open() as fh:
        raw: dict[str, Any] = yaml.safe_load(fh) or {}

    paths = raw.setdefault("paths", {})
    db = os.environ.get("LINKEDINIFY_DB") or os.environ.get(
        "LINKEDIN_AGENT_DB", paths.get("db", "data/linkedinify.db")
    )
    log = paths.get("log", "data/logs/agent.jsonl")
    reports = paths.get("reports_dir", "reports")

    mcp = raw.setdefault("mcp", {})
    if os.environ.get("MCP_COMMAND"):
        mcp["command"] = os.environ["MCP_COMMAND"]
    if os.environ.get("MCP_ARGS"):
        mcp["args"] = os.environ["MCP_ARGS"].split()

    dash = raw.setdefault("dashboard", {})
    if os.environ.get("DASHBOARD_HOST"):
        dash["host"] = os.environ["DASHBOARD_HOST"]
    if os.environ.get("DASHBOARD_PORT"):
        dash["port"] = int(os.environ["DASHBOARD_PORT"])

    dry_raw = os.environ.get("LINKEDINIFY_DRY_RUN") or os.environ.get("LINKEDIN_AGENT_DRY_RUN", "")
    dry = dry_raw.lower() in {"1", "true", "yes"}
    return AppConfig(
        raw=raw,
        root=REPO_ROOT,
        config_path=path.resolve(),
        db_path=_expand(db, REPO_ROOT),
        log_path=_expand(log, REPO_ROOT),
        reports_dir=_expand(reports, REPO_ROOT),
        dry_run_default=dry,
    )


def config_home(platform_name: str | None = None) -> Path:
    """Directory that holds the linkedinify config folder (not the folder itself)."""
    override = os.environ.get("XDG_CONFIG_HOME")
    if override:
        return Path(override)
    name = platform_name or sys.platform
    if name == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return Path.home() / ".config"


def data_home(platform_name: str | None = None) -> Path:
    """Directory that holds the linkedinify data folder (not the folder itself)."""
    override = os.environ.get("XDG_DATA_HOME")
    if override:
        return Path(override)
    name = platform_name or sys.platform
    if name == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return Path.home() / ".local" / "share"


def xdg_config_dir() -> Path:
    return config_home() / "linkedinify"


def xdg_data_dir() -> Path:
    return data_home() / "linkedinify"


def xdg_priorities_path() -> Path:
    return xdg_config_dir() / "queries" / "search_priorities.txt"


def home_metro(cfg: AppConfig) -> str:
    return str(cfg.section("profile").get("home_metro") or "").strip()


def priorities_file(cfg: AppConfig) -> Path:
    """Prefer the XDG live file so deploys cannot reset identity targeting."""
    xdg = xdg_priorities_path()
    if not os.environ.get("PYTEST_CURRENT_TEST") and xdg.is_file() and looks_like_live_priorities(xdg):
        return xdg
    disc = cfg.section("discovery")
    raw = disc.get("priorities_file", "queries/search_priorities.txt")
    return cfg.resolve_path(str(raw))


def looks_like_live_priorities(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    return bool(re.search(r"^recruiters\s*:", text, re.M | re.I) and re.search(r"^\d+\s", text, re.M))


def scoring_weights(cfg: AppConfig) -> dict[str, Any]:
    return cfg.section("scoring")


def limits(cfg: AppConfig) -> dict[str, Any]:
    return cfg.section("limits")


def targets(cfg: AppConfig) -> dict[str, Any]:
    section = dict(cfg.section("targets"))
    from linkedinify.tools.network_manager.query_builder import load_priorities, section_roles

    path = priorities_file(cfg)
    if path.is_file():
        priorities = load_priorities(path)
        file_recruiters = section_roles(priorities, "recruiters")
        file_others = section_roles(priorities, "others")
        if file_recruiters:
            merged = list(dict.fromkeys(file_recruiters + list(section.get("recruiter_title_tokens") or [])))
            section["recruiter_title_tokens"] = merged
        if file_others:
            section["others_title_tokens"] = file_others
    elif not section.get("others_title_tokens"):
        section["others_title_tokens"] = []
    return section
