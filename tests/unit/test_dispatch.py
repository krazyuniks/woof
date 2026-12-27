"""Black-box tests for ``woof dispatch``.

Most tests use ``--dry-run`` so they do not actually spawn claude/codex subprocesses.
Token-parser helpers are exercised via fixtures of recorded harness output.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WOOF_BIN = REPO_ROOT / "bin" / "woof"
EXPECTED_TRUSTED_RUNTIME_POLICY = {
    "mode": "trusted-local",
    "woof_runtime_constraints": [],
    "cli_permission_mode": "interactive TUI harness profile flags",
    "safety_boundary": (
        "commit-safety checks, reviewer critique, human gates, transaction manifests, "
        "and commit decisions"
    ),
}


pytestmark = pytest.mark.host_only


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def woof_project(tmp_path: Path) -> Path:
    """Skeleton woof project with runtime settings and a default policy run profile."""
    project = tmp_path / "proj"
    woof_dir = project / ".woof"
    woof_dir.mkdir(parents=True)
    (woof_dir / "agents.toml").write_text("""\
[timeouts]
default_minutes = 15
""")
    _write_policy(project)
    return project


def _write_policy(
    project: Path,
    *,
    default_run_profile: str = "default",
    producer_harness: str = "codex",
    producer_model: str = "gpt-5.5",
    producer_effort: str = "xhigh",
    reviewer_harness: str = "claude",
    reviewer_model: str = "claude-opus-4-7",
    reviewer_effort: str = "max",
    extra_profiles: str = "",
) -> None:
    (project / ".woof" / "policy.toml").write_text(
        f"""\
schema_version = 1
default_run_profile = "{default_run_profile}"

[delivery]
profile = "B"
repo_root = "."
toolchain_root = "."
base_branch = "main"

[profiles.B]
commit = true
push = true

[verification]
command = "just check"
timeout_seconds = 600

[run_profiles.default.producer]
harness = "{producer_harness}"
model = "{producer_model}"
effort = "{producer_effort}"

[run_profiles.default.reviewer]
harness = "{reviewer_harness}"
model = "{reviewer_model}"
effort = "{reviewer_effort}"
{extra_profiles}

[checks]
floor = ["quality-gates"]

[cartography]
floor = "none"

[drain]
merge_after_ready_pr = true
rerun_after_merge = true
mark_unit_done_after_publish = true
commit_backlog_state = true
stop_when_no_eligible_units = true
"""
    )


def run_dispatch(
    project: Path,
    *args: str,
    stdin: str = "do the thing\n",
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(WOOF_BIN), "dispatch", *args],
        capture_output=True,
        text=True,
        input=stdin,
        cwd=project,
        env=env,
    )


def test_profile_a_run_metadata_records_worktree_derivation(tmp_path: Path) -> None:
    from woof.cli.dispatcher import ensure_run_metadata

    epic_dir = tmp_path / ".woof" / "epics" / "E7"
    epic_dir.mkdir(parents=True)
    (tmp_path / ".woof" / "policy.toml").write_text(
        """\
schema_version = 1
default_run_profile = "default"

[delivery]
profile = "A"
repo_root = "."
toolchain_root = "."
base_branch = "main"

[profiles.A]
github_repo = "example/project"
ready_label = "ready"
merge_path_groups = []

[profiles.A.worktree]
root = "worktrees"

[verification]
command = "just check"

[run_profiles.default.producer]
harness = "codex"
model = "gpt-5.5"
effort = "xhigh"

[run_profiles.default.reviewer]
harness = "claude"
model = "claude-opus-4-7"
effort = "max"

[checks]
floor = ["quality-gates"]

[cartography]
floor = "none"

[drain]
merge_after_ready_pr = true
rerun_after_merge = true
mark_unit_done_after_publish = true
commit_backlog_state = true
stop_when_no_eligible_units = true
"""
    )
    (epic_dir / "plan.json").write_text(
        json.dumps(
            {
                "epic_id": 7,
                "goal": "Record worktree metadata.",
                "work_units": [
                    {
                        "id": "S1",
                        "title": "One",
                        "summary": "One.",
                        "paths": ["a"],
                        "deps": [],
                        "tests": {},
                        "state": "pending",
                    },
                    {
                        "id": "S2",
                        "title": "Two",
                        "summary": "Two.",
                        "paths": ["b"],
                        "deps": ["S1"],
                        "tests": {},
                        "state": "pending",
                    },
                ],
            }
        )
        + "\n"
    )

    run_id = ensure_run_metadata(epic_dir, 7, datetime(2026, 7, 7, tzinfo=UTC))

    payload = json.loads((epic_dir / "run.json").read_text())
    assert payload["run_id"] == run_id
    assert payload["worktrees"] == {
        "derivation": "unit_id",
        "root": "worktrees",
        "unit_paths": {"S1": "worktrees/S1", "S2": "worktrees/S2"},
    }


# ---------------------------------------------------------------------------
# dry-run route resolution (execution retired with the tmux transport)
# ---------------------------------------------------------------------------


def test_dry_run_reviewer_records_route_without_launch_argv(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "reviewer",
        "--epic",
        "42",
        "--work-unit",
        "S3",
        "--dry-run",
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["argv"] == []
    assert payload["prompt_transport"] == "retired"
    assert payload["epic"] == 42
    assert payload["work_unit_id"] == "S3"
    assert payload["role"] == "reviewer"
    assert payload["adapter"] == "claude"
    assert payload["harness"] == "claude"
    assert payload["effort"] == "max"
    assert payload["mcp"] == []
    assert payload["timeout_min"] == 15
    assert payload["timeouts"] == {
        "default_minutes": 15,
        "idle_seconds": 600.0,
        "completion_grace_seconds": 60.0,
        "completion_tail_cap_seconds": 120.0,
    }
    assert payload["runtime_policy"] == EXPECTED_TRUSTED_RUNTIME_POLICY


def test_dry_run_primary_records_route_without_launch_argv(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "42",
        "--dry-run",
        stdin="critique this\n",
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["argv"] == []
    assert payload["prompt_transport"] == "retired"
    assert payload["work_unit_id"] is None
    assert payload["adapter"] == "codex"
    assert payload["harness"] == "codex"
    assert payload["effort"] == "xhigh"
    assert payload["timeouts"]["default_minutes"] == 15
    assert payload["runtime_policy"] == EXPECTED_TRUSTED_RUNTIME_POLICY


def test_dry_run_warm_producer_records_session_mode(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "42",
        "--work-unit",
        "S1",
        "--session-mode",
        "warm-producer",
        "--dry-run",
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["session_mode"] == "warm-producer"
    assert payload["role"] == "primary"
    assert payload["work_unit_id"] == "S1"


def test_warm_producer_requires_primary_work_unit(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "reviewer",
        "--epic",
        "42",
        "--work-unit",
        "S1",
        "--session-mode",
        "warm-producer",
        "--dry-run",
    )

    assert proc.returncode == 2
    assert "warm-producer requires --role primary and --work-unit" in proc.stderr


def test_model_profile_overrides_route_model_and_effort(woof_project: Path) -> None:
    _write_policy(
        woof_project,
        default_run_profile="default",
        producer_model="gpt-5.5-mini",
        producer_effort="low",
        reviewer_model="claude-sonnet-4-6",
        reviewer_effort="high",
    )

    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "42",
        "--dry-run",
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["model_profile"] == "default"
    assert payload["profile_role"] == "producer"
    assert payload["model"] == "gpt-5.5-mini"
    assert payload["effort"] == "low"
    assert payload["argv"] == []


def test_env_model_profile_selects_alternate_profile(woof_project: Path) -> None:
    _write_policy(
        woof_project,
        extra_profiles="""\

[run_profiles.cheap.producer]
harness = "codex"
model = "gpt-5.5-mini"
effort = "low"

[run_profiles.cheap.reviewer]
harness = "claude"
model = "claude-sonnet-4-6"
effort = "low"
""",
    )
    env = {**os.environ, "WOOF_MODEL_PROFILE": "cheap"}

    proc = run_dispatch(
        woof_project,
        "--role",
        "reviewer",
        "--epic",
        "42",
        "--dry-run",
        env=env,
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["model_profile"] == "cheap"
    assert payload["profile_role"] == "reviewer"
    assert payload["model"] == "claude-sonnet-4-6"
    assert payload["effort"] == "low"
    assert payload["argv"] == []


def test_env_model_profile_harness_change_without_model_or_effort_reports_none(
    woof_project: Path,
) -> None:
    _write_policy(
        woof_project,
        extra_profiles="""\

[run_profiles.claude_primary.producer]
harness = "claude"

[run_profiles.claude_primary.reviewer]
harness = "claude"
model = "claude-sonnet-4-6"
effort = "low"
""",
    )
    env = {**os.environ, "WOOF_MODEL_PROFILE": "claude_primary"}

    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "42",
        "--dry-run",
        env=env,
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["adapter"] == "claude"
    assert payload["model"] is None
    assert payload["effort"] is None
    assert payload["argv"] == []


# ---------------------------------------------------------------------------
# node route keys
# ---------------------------------------------------------------------------


def test_route_key_records_node_group_without_changing_policy_route(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--route-key",
        "execution",
        "--dry-run",
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["adapter"] == "codex"
    assert payload["route_key"] == "execution"
    assert payload["config_role"] == "producer"
    assert payload["argv"] == []


def test_dry_run_without_route_key_records_null(woof_project: Path) -> None:
    """Dispatching without --route-key leaves route_key null in the structured payload."""
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--dry-run",
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["route_key"] is None


def test_route_key_cli_rejects_unknown_group(woof_project: Path) -> None:
    """CLI rejects a --route-key value that is not a known node group."""
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--route-key",
        "executon",  # typo
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "executon" in proc.stderr


def test_dispatch_timeouts_reject_boolean_values() -> None:
    mod = _import_woof_module()

    with pytest.raises(mod.DispatchConfigError, match=r"timeouts\.default_minutes"):
        mod.dispatch_timeouts({"timeouts": {"default_minutes": True}})

    with pytest.raises(mod.DispatchConfigError, match=r"timeouts\.idle_seconds"):
        mod.dispatch_timeouts({"timeouts": {"idle_seconds": False}})


def test_prompt_file_overrides_stdin(woof_project: Path, tmp_path: Path) -> None:
    prompt_file = tmp_path / "p.txt"
    prompt_file.write_text("from file")
    proc = run_dispatch(
        woof_project,
        "--role",
        "reviewer",
        "--epic",
        "1",
        "--prompt-file",
        str(prompt_file),
        "--dry-run",
        stdin="ignored",
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["prompt_transport"] == "retired"
    assert "from file" not in payload["argv"]


def test_dry_run_records_repo_relative_artefacts(woof_project: Path) -> None:
    epic_dir = woof_project / ".woof" / "epics" / "E1"
    epic_dir.mkdir(parents=True)
    (epic_dir / "EPIC.md").write_text("contract\n")
    (epic_dir / "plan.json").write_text("{}\n")

    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--artefact",
        ".woof/epics/E1/EPIC.md",
        "--artefact-loaded",
        ".woof/epics/E1/plan.json",
        "--artefact",
        ".woof/epics/E1/EPIC.md",
        "--dry-run",
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["artefacts_loaded"] == [
        ".woof/epics/E1/EPIC.md",
        ".woof/epics/E1/plan.json",
    ]
    assert payload["prompt_bytes"] == len(b"do the thing\n")
    assert payload["artefact_bytes"] == len(b"contract\n") + len(b"{}\n")


@pytest.mark.parametrize(
    "artefact",
    ["/tmp/outside.md", "../outside.md", "~/.claude/projects/session.jsonl"],
)
def test_dispatch_rejects_non_repo_relative_artefacts(woof_project: Path, artefact: str) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--artefact",
        artefact,
        "--dry-run",
    )

    assert proc.returncode == 2
    assert "not repo-relative" in proc.stderr


def test_dispatch_rejects_missing_artefact(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--artefact",
        ".woof/epics/E1/missing.md",
        "--dry-run",
    )

    assert proc.returncode == 2
    assert "does not exist as a file" in proc.stderr


# ---------------------------------------------------------------------------
# error paths
# ---------------------------------------------------------------------------


def test_missing_woof_root(tmp_path: Path) -> None:
    proc = run_dispatch(
        tmp_path,
        "--role",
        "primary",
        "--epic",
        "1",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "no .woof/ directory" in proc.stderr


def test_missing_policy_toml(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    (project / ".woof").mkdir(parents=True)
    (project / ".woof" / "agents.toml").write_text("[timeouts]\ndefault_minutes = 15\n")
    proc = run_dispatch(
        project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "policy.toml" in proc.stderr


def test_unknown_role(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "ghost",
        "--epic",
        "1",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "dispatch role 'ghost'" in proc.stderr


def test_non_dispatch_role_rejected(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "gate-resolver",
        "--epic",
        "1",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "dispatch role 'gate-resolver'" in proc.stderr


def test_legacy_target_mismatch(woof_project: Path) -> None:
    """The deprecated positional target must agree with the resolved role adapter."""
    proc = run_dispatch(
        woof_project,
        "claude",
        "--role",
        "primary",
        "--epic",
        "1",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "resolves adapter='codex'" in proc.stderr


def test_invalid_work_unit_id(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--work-unit",
        "1-story",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "--work-unit" in proc.stderr


def test_empty_prompt(woof_project: Path) -> None:
    proc = run_dispatch(
        woof_project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--dry-run",
        stdin="   \n",
    )
    assert proc.returncode == 2
    assert "empty prompt" in proc.stderr


def test_schema_invalid_agents_toml(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    (project / ".woof").mkdir(parents=True)
    _write_policy(project)
    (project / ".woof" / "agents.toml").write_text("""\
[review_valve]
every_n_work_units = 0
""")
    proc = run_dispatch(
        project,
        "--role",
        "primary",
        "--epic",
        "1",
        "--dry-run",
    )
    assert proc.returncode == 2
    assert "schema invalid" in proc.stderr


# ---------------------------------------------------------------------------
# dispatcher helpers — exercised by importing the module
# ---------------------------------------------------------------------------


def _import_woof_module():
    """Import the CLI module that owns dispatch token parsing."""
    from woof.cli import dispatcher

    return dispatcher


def test_audit_file_stem_is_path_safe() -> None:
    mod = _import_woof_module()
    started_at = datetime(2026, 5, 19, 12, 0, 1, 123456, tzinfo=UTC)

    stem = mod.audit_file_stem(
        "codex",
        "primary/../../reviewer?x",
        started_at,
        process_id=99,
    )

    assert stem == "codex-primary-reviewer-x-20260519T120001123456Z-p99"
    assert "/" not in stem
    assert "." not in stem


def test_reserve_audit_base_avoids_existing_prompt_collision(tmp_path: Path) -> None:
    mod = _import_woof_module()
    started_at = datetime(2026, 5, 19, 12, 0, 1, 123456, tzinfo=UTC)
    audit_dir = tmp_path / "audit"
    audit_dir.mkdir()

    first = mod.reserve_audit_base(
        audit_dir,
        "codex",
        "primary",
        started_at,
        "first prompt",
        process_id=99,
    )
    second = mod.reserve_audit_base(
        audit_dir,
        "codex",
        "primary",
        started_at,
        "second prompt",
        process_id=99,
    )

    assert first.name == "codex-primary-20260519T120001123456Z-p99"
    assert second.name == "codex-primary-20260519T120001123456Z-p99-2"
    assert first.with_suffix(".prompt").read_text() == "first prompt"
    assert second.with_suffix(".prompt").read_text() == "second prompt"


def test_executor_result_ready_signals_readiness_not_validity(tmp_path: Path) -> None:
    mod = _import_woof_module()
    path = tmp_path / "executor_result.json"

    # Missing file is not ready: keep polling.
    assert mod._executor_result_ready(path, 7, "S1") is False

    # A present-but-malformed result is READY: the executor wrote its final artefact, so the
    # poll loop must stop. Validity (malformed JSON -> incomplete_stage_state gate ->
    # abandon_work_unit) is the Stage-5 verification node's job, not this poll predicate's;
    # returning False here would strand a malformed result at wallclock timeout instead of the
    # abandon gate (see test_malformed_stage_state_gate_can_abandon_work_unit).
    path.write_text('{"epic_id": 7, "work_unit_id"', encoding="utf-8")
    assert mod._executor_result_ready(path, 7, "S1") is True

    # A complete result for a different unit is not this unit's result: keep polling.
    path.write_text(json.dumps({"epic_id": 7, "work_unit_id": "S2"}), encoding="utf-8")
    assert mod._executor_result_ready(path, 7, "S1") is False

    # A complete, matching result is ready.
    path.write_text(json.dumps({"epic_id": 7, "work_unit_id": "S1"}), encoding="utf-8")
    assert mod._executor_result_ready(path, 7, "S1") is True
