from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from linkedinify.config import AppConfig

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_profiles() -> list[dict]:
    return json.loads((FIXTURE_DIR / "profiles.json").read_text())


@pytest.fixture
def tmp_cfg(tmp_path: Path) -> AppConfig:
    repo = Path(__file__).resolve().parents[1]
    raw = yaml.safe_load((repo / "config.example.yaml").read_text())
    raw.setdefault("discovery", {})["priorities_file"] = str(
        Path(__file__).parent / "fixtures" / "search_priorities_sample.txt"
    )
    raw.setdefault("targets", {})["atlanta_keywords"] = ["atlanta", "georgia"]
    seed = tmp_path / "staffing.json"
    seed.write_text(
        json.dumps(
            {
                "companies": [
                    {
                        "name": "Example Staffing",
                        "type": "agency",
                        "search_template": "recruiter AND Example",
                    }
                ]
            }
        )
    )
    raw["discovery"]["seed_files"] = [str(seed)]
    cfg = AppConfig(
        raw=raw,
        root=repo,
        config_path=repo / "config.example.yaml",
        db_path=tmp_path / "linkedinify.db",
        log_path=tmp_path / "agent.jsonl",
        reports_dir=tmp_path / "reports",
        dry_run_default=True,
    )
    return cfg
