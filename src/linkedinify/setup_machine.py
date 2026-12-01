"""Write this machine's config and install the local services."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

from linkedinify.config import example_config_path, repo_root, xdg_config_dir, xdg_data_dir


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
        _use_windows_mcp(raw)
        cfg_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        notes.append(f"Wrote {cfg_path}")
    else:
        notes.append(f"Kept existing {cfg_path}")
        if _rewrite_windows_mcp(cfg_path):
            notes.append(f"Pointed MCP launcher at scripts/mcp-linkedin.py in {cfg_path}")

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


def windows_mcp_launch(command: str, platform_name: str, python: str, script: str) -> tuple[str, list[str]] | None:
    """Python executable and script args when this host should not use the shell launcher."""
    if platform_name != "win32":
        return None
    normalized = command.replace("\\", "/")
    if normalized and not normalized.endswith("scripts/mcp-linkedin.sh"):
        return None
    return python, [script]


def _use_windows_mcp(raw: dict) -> bool:
    """Point a new or default config at the Python MCP launcher. No-op off Windows."""
    mcp = raw.setdefault("mcp", {})
    launch = windows_mcp_launch(
        str(mcp.get("command") or ""),
        sys.platform,
        sys.executable,
        str((repo_root() / "scripts" / "mcp-linkedin.py").resolve()),
    )
    if launch is None:
        return False
    mcp["command"], mcp["args"] = launch
    return True


def _rewrite_windows_mcp(cfg_path: Path) -> bool:
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict) or not _use_windows_mcp(raw):
        return False
    cfg_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return True


def _venv_cli() -> Path:
    if sys.platform == "win32":
        candidate = repo_root() / ".venv" / "Scripts" / "linkedinify.exe"
    else:
        candidate = repo_root() / ".venv" / "bin" / "linkedinify"
    return candidate if candidate.is_file() else Path(sys.argv[0]).resolve()


def _install_wrapper(env_path: Path) -> Path:
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = _venv_cli()
    if sys.platform == "win32":
        wrapper = bin_dir / "linkedinify.cmd"
        wrapper.write_text(
            "@echo off\r\n"
            f'for /f "usebackq tokens=1,* delims==" %%A in ("{env_path}") do set "%%A=%%B"\r\n'
            f'"{target}" %*\r\n',
            encoding="utf-8",
        )
        return wrapper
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
    if system == "Windows":
        return _install_windows_tasks(binary)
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


def service_load_note(name: str, returncode: int, detail: str) -> str:
    if returncode == 0:
        return f"{name}: loaded"
    text = detail.strip() or "create failed"
    return f"{name}: written, not loaded ({text})"


def _xml(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def task_xml(command: Path, arguments: str, kind: str) -> str:
    """User Task Scheduler document. kind is logon, hourly, daily-1015, or daily-1830."""
    triggers = {
        "logon": """
    <LogonTrigger>
      <Enabled>true</Enabled>
    </LogonTrigger>""",
        "hourly": """
    <LogonTrigger>
      <Enabled>true</Enabled>
    </LogonTrigger>
    <TimeTrigger>
      <Repetition>
        <Interval>PT1H</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>""",
        "daily-1015": """
    <CalendarTrigger>
      <StartBoundary>2026-01-01T10:15:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>""",
        "daily-1830": """
    <CalendarTrigger>
      <StartBoundary>2026-01-01T18:30:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>""",
    }[kind]
    restart = ""
    limit = "PT0S" if kind == "logon" else "PT2H"
    if kind == "logon":
        restart = """
    <RestartOnFailure>
      <Interval>PT5S</Interval>
      <Count>999</Count>
    </RestartOnFailure>"""
    args = f"\n      <Arguments>{_xml(arguments)}</Arguments>" if arguments else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>{triggers}
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>{limit}</ExecutionTimeLimit>{restart}
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{_xml(str(command))}</Command>{args}
    </Exec>
  </Actions>
</Task>
"""


def _install_windows_tasks(binary: Path) -> list[str]:
    task_dir = xdg_data_dir() / "tasks"
    task_dir.mkdir(parents=True, exist_ok=True)
    discover = task_dir / "discover-daily.cmd"
    discover.write_text(
        "@echo off\r\n"
        f'"{binary}" discover search --limit 20\r\n'
        "if errorlevel 1 exit /b %errorlevel%\r\n"
        f'"{binary}" discover seeds --limit 10\r\n',
        encoding="utf-8",
    )
    specs = [
        ("linkedinify-dashboard", binary, "dashboard", "logon"),
        ("linkedinify-catchup", binary, "catch-up", "hourly"),
        ("linkedinify-discover", discover, "", "daily-1015"),
        ("linkedinify-reconcile", binary, "reconcile --force", "daily-1830"),
    ]
    notes: list[str] = []
    for name, command, arguments, kind in specs:
        xml_path = task_dir / f"{name}.xml"
        xml_path.write_text(task_xml(command, arguments, kind), encoding="utf-16")
        result = subprocess.run(
            ["schtasks", "/Create", "/TN", name, "/XML", str(xml_path), "/F"],
            check=False,
            capture_output=True,
            text=True,
        )
        detail = (result.stderr or result.stdout or "").strip()
        notes.append(service_load_note(name, result.returncode, detail))
    return notes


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
