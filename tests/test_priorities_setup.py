from pathlib import Path

import yaml

from linkedinify.config import load_config, priorities_file, xdg_priorities_path
from linkedinify.tools.network_manager.priorities_setup import (
    PriorityAnswers,
    compose_priorities_text,
    init_instance_priorities,
)


def test_priorities_resolve_under_config_dir(tmp_path):
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    priorities = cfg_dir / "queries" / "search_priorities.txt"
    priorities.parent.mkdir(parents=True)
    priorities.write_text(
        "recruiters: recruiter\n\n1 Atlanta\n",
        encoding="utf-8",
    )
    config_path = cfg_dir / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "paths": {"db": str(tmp_path / "db.sqlite")},
                "discovery": {"priorities_file": str(priorities)},
            }
        ),
        encoding="utf-8",
    )
    cfg = load_config(config_path)
    assert priorities_file(cfg) == priorities.resolve()


def test_compose_has_no_invented_city():
    text = compose_priorities_text(
        PriorityAnswers(
            metro="Austin",
            remote=True,
            job_family="nursing",
            recruiter_titles="recruiter, talent acquisition",
            others_titles=None,
        )
    )
    assert "Austin" in text
    assert "nursing" in text
    assert "Atlanta" not in text
    assert "software" not in text.lower()
    assert "1 located or hiring for jobs in Austin or remote" in text
    assert "2 those who hire for nursing roles" in text


def test_compose_numbers_extras_per_group():
    text = compose_priorities_text(
        PriorityAnswers(
            metro="Austin",
            remote=False,
            job_family="nursing",
            recruiter_titles="recruiter",
            others_titles="hiring manager",
            recruiter_extra_traits=["government jobs"],
            others_extra_traits=["not startups"],
        )
    )
    assert "3 government jobs" in text
    assert "others: hiring manager" in text
    assert "2 not startups" in text


def test_strip_leading_number():
    from linkedinify.tools.network_manager.priorities_setup import strip_leading_number

    assert strip_leading_number("3 senior roles") == "senior roles"
    assert strip_leading_number("plain English") == "plain English"


def test_init_writes_xdg_from_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    config_path = cfg_dir / "config.yaml"
    config_path.write_text(
        yaml.safe_dump({"paths": {"db": str(tmp_path / "db.sqlite")}}),
        encoding="utf-8",
    )
    cfg = load_config(config_path)
    dest = init_instance_priorities(
        cfg,
        answers=PriorityAnswers(
            metro="Denver",
            remote=False,
            job_family="product design",
            recruiter_titles="recruiter",
            others_titles=None,
        ),
        force=True,
    )
    assert dest == xdg_priorities_path()
    assert "Denver" in dest.read_text()
    assert dest.is_file()
