"""Write this machine's config and install the local services."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from linkedinify.config import example_config_path, repo_root, xdg_config_dir


def xdg_data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "linkedinify"


def seed_example_path() -> Path:
    return repo_root() / "seeds" / "staffing_companies.example.json"


def init_machine() -> list[str]:
    """Create the home config and install dashboard plus timers. Returns notes."""
    notes: list[str] = []
    conf = xdg_config_dir()
    data = xdg_data_dir()
    (conf / "queries").mkdir(parents=True, exist_ok=True)
    (conf / "seeds").mkdir(parents=True, exist_ok=True)
    (data / "logs").mkdir(parents=True, exist_ok=True)
    (data / "reports").mkdir(parents=True, exist_ok=True)

    cfg_path = conf / "config.yaml"
    if not cfg_path.is_file():
        raw = yaml.safe_load(example_config_path().read_text()) or {}
        raw["enabled_tools"] = ["network-manager"]
        paths = raw.setdefault("paths", {})
        paths["db"] = str(data / "linkedinify.db")
        paths["log"] = str(data / "logs" / "agent.jsonl")
        paths["reports_dir"] = str(data / "reports")
        disc = raw.setdefault("discovery", {})
        disc["priorities_file"] = str(conf / "queries" / "search_priorities.txt")
        disc["seed_files"] = [str(conf / "seeds" / "staffing_companies.json")]
        cfg_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        notes.append(f"Wrote {cfg_path}")
    else:
        notes.append(f"Kept existing {cfg_path}")

    seed_dest = conf / "seeds" / "staffing_companies.json"
    if not seed_dest.is_file():
        shutil.copy2(seed_example_path(), seed_dest)
        notes.append(f"Wrote {seed_dest}")

    priorities = conf / "queries" / "search_priorities.txt"
    template = repo_root() / "queries" / "search_priorities.template.txt"
    if not priorities.is_file() and template.is_file():
        shutil.copy2(template, priorities)
        notes.append(f"Wrote {priorities}")

    env_path = conf / "env"
    db_path = data / "linkedinify.db"
    env_path.write_text(f"LINKEDINIFY_CONFIG={cfg_path}\nLINKEDINIFY_DB={db_path}\n")

    binary = _install_wrapper(env_path)
    notes.append(f"Wrapper {binary}")
    notes.extend(_install_services(binary))
    return notes


def _install_wrapper(env_path: Path) -> Path:
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    venv_bin = repo_root() / ".venv" / "bin" / "linkedinify"
    target = venv_bin if venv_bin.is_file() else Path(sys.argv[0]).resolve()
    wrapper = bin_dir / "linkedinify"
    wrapper.write_text(
        "#!/bin/sh\n"
        "set -a\n"
        f'. "{env_path}"\n'
        "set +a\n"
        f'exec "{target}" "$@"\n'
    )
    wrapper.chmod(0o755)
    return wrapper


def _install_services(binary: Path) -> list[str]:
    system = platform.system()
    if system == "Darwin":
        return _install_launchd(binary)
    if system == "Linux":
        return _install_systemd(binary)
    return [f"No service install for {system}. Run `linkedinify dashboard` in a terminal."]


def _render_units(binary: Path) -> dict[str, str]:
    names = [
        "linkedinify-dashboard.service",
        "linkedinify-discover.service",
        "linkedinify-discover.timer",
        "linkedinify-reconcile.service",
        "linkedinify-reconcile.timer",
        "linkedinify-catchup.service",
        "linkedinify-catchup.timer",
    ]
    rendered: dict[str, str] = {}
    for name in names:
        text = (repo_root() / "systemd" / name).read_text()
        rendered[name] = text.replace("@BIN@", str(binary))
    return rendered


def _install_systemd(binary: Path) -> list[str]:
    unit_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    for name, text in _render_units(binary).items():
        (unit_dir / name).write_text(text)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    enabled = [
        "linkedinify-dashboard.service",
        "linkedinify-discover.timer",
        "linkedinify-reconcile.timer",
        "linkedinify-catchup.timer",
    ]
    for unit in enabled:
        subprocess.run(["systemctl", "--user", "enable", "--now", unit], check=False)
    return [f"Enabled user units in {unit_dir}: {', '.join(enabled)}"]


def _install_launchd(binary: Path) -> list[str]:
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    catchup = (repo_root() / "scripts" / "com.linkedinify.catchup.plist").read_text()
    catchup_path = agents / "com.linkedinify.catchup.plist"
    catchup_path.write_text(catchup.replace("@BIN@", str(binary)))
    dashboard_path = agents / "com.linkedinify.dashboard.plist"
    dashboard_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        "<plist version=\"1.0\"><dict>\n"
        "  <key>Label</key><string>com.linkedinify.dashboard</string>\n"
        "  <key>ProgramArguments</key>\n"
        "  <array>\n"
        f"    <string>{binary}</string>\n"
        "    <string>dashboard</string>\n"
        "  </array>\n"
        "  <key>RunAtLoad</key><true/>\n"
        "  <key>KeepAlive</key><true/>\n"
        "</dict></plist>\n"
    )
    uid = os.getuid()
    notes = []
    for label, path in (
        ("com.linkedinify.catchup", catchup_path),
        ("com.linkedinify.dashboard", dashboard_path),
    ):
        subprocess.run(
            ["launchctl", "bootout", f"gui/{uid}/{label}"],
            check=False,
            capture_output=True,
            text=True,
        )
        result = subprocess.run(
            ["launchctl", "bootstrap", f"gui/{uid}", str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            notes.append(f"{label}: loaded")
        else:
            detail = (result.stderr or result.stdout).strip() or "bootstrap failed"
            notes.append(f"{label}: written, not loaded ({detail})")
    return notes
