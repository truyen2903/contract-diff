"""Run: python -m pytest -q -p no:cacheprovider .orchestration/test_supervisor.py

Uses fake agents, so no quota is spent.
"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import supervisor  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "a.py").write_text("x = 1\n")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init")
    (tmp_path / ".orchestration" / "prompts").mkdir(parents=True)
    (tmp_path / ".orchestration" / "prompts" / "T.md").write_text("do it", encoding="utf-8")
    return tmp_path


def fake(code, done=True):
    """An agent that runs `code`; by default it ends with the completion marker."""
    if done:
        code = code + "\nprint()\nprint('AEDD-DONE')"
    return lambda directory, last_message, write, prompt: ([sys.executable, "-c", code], prompt)


def board(repo, **task):
    base = {"state": "PENDING", "prompt": "prompts/T.md", "write": False, "agents": ["first", "second"],
            "reviewer": "claude", "allowed_files": [], "depends": []}
    (repo / ".orchestration" / "task-board.json").write_text(
        json.dumps({"tasks": {"T": {**base, **task}}}), encoding="utf-8")


def state(repo):
    return json.loads((repo / ".orchestration" / "task-board.json").read_text(encoding="utf-8"))["tasks"]["T"]


def review(repo, agent):
    return (repo / ".orchestration" / "reviews" / f"T-{agent}.md").read_text(encoding="utf-8")


def test_quota_hands_over_to_the_next_agent(repo):
    board(repo)
    agents = {"first": fake("import sys; sys.exit('429 rate limit exceeded')", done=False),
              "second": fake("print('report')")}
    assert supervisor.run(repo, "T", agents) == "REVIEW_REQUIRED"
    task = state(repo)
    assert [attempt["outcome"] for attempt in task["attempts"]] == ["QUOTA", "OK"]
    assert task["implemented_by"] == "second"


def test_empty_output_with_exit_zero_is_a_failure(repo):
    board(repo, agents=["first"])
    assert supervisor.run(repo, "T", {"first": fake("pass", done=False)}) == "BLOCKED"
    assert state(repo)["attempts"][0]["outcome"] == "EMPTY"


def test_all_agents_out_of_quota_stops(repo):
    board(repo)
    down = fake("import sys; sys.exit('No compatible account is available')", done=False)
    assert supervisor.run(repo, "T", {"first": down, "second": down}) == "QUOTA_EXCEEDED"
    assert len(state(repo)["attempts"]) == 2


def test_reviewer_never_implements(repo):
    board(repo, agents=["first", "second"], reviewer="first")
    assert supervisor.run(repo, "T", {"first": fake("print(1)"), "second": fake("print(2)")}) == "REVIEW_REQUIRED"
    assert state(repo)["implemented_by"] == "second"


def test_unfinished_dependency_blocks(repo):
    board(repo, depends=["missing"])
    with pytest.raises(SystemExit):
        supervisor.run(repo, "T", {"first": fake("print(1)")})


def test_write_outside_allowed_files_requests_changes(repo):
    board(repo, write=True, agents=["first"], allowed_files=["app/b.py"])
    agent = fake("open('app/a.py','w').write('x = 2'); print('done')")
    assert supervisor.run(repo, "T", {"first": agent}) == "CHANGES_REQUESTED"
    assert state(repo)["outside_allowed_files"] == ["app/a.py"]


def test_read_only_task_cannot_touch_the_real_tree(repo):
    board(repo, agents=["first"])
    agent = fake("open('app/a.py','w').write('x = 2'); print('done')")
    assert supervisor.run(repo, "T", {"first": agent}) == "REVIEW_REQUIRED"
    assert (repo / "app" / "a.py").read_text() == "x = 1\n"


def test_second_writer_is_refused(repo):
    board(repo, write=True, agents=["first"], allowed_files=["app/a.py"])
    (repo / ".orchestration" / "write.lock").write_text("other")
    with pytest.raises(SystemExit):
        supervisor.run(repo, "T", {"first": fake("print(1)")})


def test_concurrent_supervisors_do_not_lose_each_others_state(repo):
    names = [f"T{i}" for i in range(6)]
    task = {"state": "PENDING", "prompt": "prompts/T.md", "write": False, "agents": ["first"],
            "reviewer": "claude", "allowed_files": [], "depends": []}
    path = repo / ".orchestration" / "task-board.json"
    path.write_text(json.dumps({"tasks": {name: dict(task) for name in names}}), encoding="utf-8")
    agent = {"first": fake("print('report')")}
    threads = [threading.Thread(target=supervisor.run, args=(repo, name, agent)) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    tasks = json.loads(path.read_text(encoding="utf-8"))["tasks"]
    assert {name: tasks[name]["state"] for name in names} == dict.fromkeys(names, "REVIEW_REQUIRED")


# --- regressions from the first independent review (P0.5-R) ---

def test_absolute_path_write_by_a_read_only_agent_is_reported(repo):
    board(repo, agents=["first"])
    target = str(repo / "app" / "a.py")
    agent = fake(f"open({target!r},'w').write('x = 2'); print('done')")
    assert supervisor.run(repo, "T", {"first": agent}) == "CHANGES_REQUESTED"
    assert state(repo)["outside_allowed_files"] == ["app/a.py"]


def test_snapshot_only_contains_vetted_source(repo, tmp_path_factory):
    for name in (".env", "docs/customer-contract.txt", "app/b.py", "data/c.txt", "app/.env",
                 "app/customer-contract.txt"):
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text("x")
    target = tmp_path_factory.mktemp("snap")
    supervisor.snapshot(repo, target)
    copied = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    assert copied == {"app/a.py", "app/b.py", ".orchestration/prompts/T.md"}


def test_timeout_kills_the_whole_process_tree(repo, monkeypatch, tmp_path_factory):
    marker = tmp_path_factory.mktemp("m") / "alive"
    child = f"import time; time.sleep(4); open({str(marker)!r},'w').write('x')"
    parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]); time.sleep(60)"
    monkeypatch.setattr(supervisor, "TIMEOUT", 2)
    board(repo, agents=["first"])
    started = time.monotonic()
    assert supervisor.run(repo, "T", {"first": fake(parent)}) == "BLOCKED"
    assert time.monotonic() - started < 20
    time.sleep(5)
    assert not marker.exists(), "descendant survived the timeout"


@pytest.mark.parametrize("code,stdout,stderr,expected", [
    (0, "approved\nAEDD-DONE", "", "OK"),
    (0, "The handler correctly returns 429 on rate limit.\nAEDD-DONE", "", "OK"),
    (0, "429 rate limit exceeded", "", "QUOTA"),
    (0, "starting", "401 Unauthorized", "AUTH"),
    (0, "Starting agent. " * 25, "401 Unauthorized", "AUTH"),
    (0, "Starting agent.", "", "INCOMPLETE"),
    (0, "", "", "EMPTY"),
    (0, "starting", "401 Unauthorized\n" + "cleanup\n" * 6, "AUTH"),
    (1, "approved\nAEDD-DONE", "", "ERROR"),
    (1, "", "403 Unauthorized: quota endpoint access denied", "AUTH"),
    (1, "", 'File "rate_limit.py", line 17\nNameError: x', "ERROR"),
    (1, "", "401 Unauthorized\n" + "cleanup\n" * 150, "AUTH"),
    (1, "", "503 Service Unavailable", "ERROR"),
    (1, "", "503 No compatible account is available for this model", "QUOTA"),
])
def test_classification(code, stdout, stderr, expected):
    assert supervisor.classify(code, stdout, stderr) == expected


def test_a_task_already_running_cannot_be_claimed_again(repo):
    board(repo, state="IN_PROGRESS")
    with pytest.raises(SystemExit):
        supervisor.run(repo, "T", {"first": fake("print(1)")})


def test_a_commit_by_an_agent_is_reported(repo):
    board(repo, write=True, agents=["first"], allowed_files=["app/a.py"])
    agent = fake("import subprocess; subprocess.run(['git','-c','user.name=a','-c','user.email=a@a',"
                 "'commit','--allow-empty','-m','x'], check=True, capture_output=True); print('done')")
    assert supervisor.run(repo, "T", {"first": agent}) == "CHANGES_REQUESTED"
    assert "<git HEAD>" in state(repo)["outside_allowed_files"]


def test_editing_the_supervisor_is_reported(repo):
    (repo / ".orchestration" / "supervisor.py").write_text("x")
    board(repo, write=True, agents=["first"], allowed_files=[])
    agent = fake("open('.orchestration/supervisor.py','w').write('y'); print('done')")
    assert supervisor.run(repo, "T", {"first": agent}) == "CHANGES_REQUESTED"


def test_too_long_command_line_is_reported_not_launched(repo):
    board(repo, agents=["first"])
    long = lambda directory, last_message, write, prompt: ([sys.executable, "-c", "print(1)", "x" * 40000], "")
    assert supervisor.run(repo, "T", {"first": long}) == "BLOCKED"
    assert state(repo)["attempts"][0]["outcome"] == "ERROR"


def test_partial_output_reaches_the_next_agent(repo):
    board(repo)
    first = fake("import sys; print('PARTIAL-NOTE'); sys.exit('429 rate limit exceeded')", done=False)
    second = fake("import sys; print(sys.stdin.read())")
    assert supervisor.run(repo, "T", {"first": first, "second": second}) == "REVIEW_REQUIRED"
    assert "PARTIAL-NOTE" in review(repo, "second")


# --- regressions from the second review (P0.5-V) ---

def test_child_left_behind_by_a_normal_exit_is_killed_before_failover(repo, tmp_path_factory):
    marker = tmp_path_factory.mktemp("m") / "alive"
    child = f"import time; time.sleep(3); open({str(marker)!r},'w').write('x')"
    parent = ("import subprocess,sys,time; time.sleep(0.5); "
              f"subprocess.Popen([sys.executable,'-c',{child!r}]); sys.exit('429 rate limit exceeded')")
    board(repo, write=True, agents=["first", "second"], allowed_files=[])
    agents = {"first": fake(parent, done=False), "second": fake("print('ok')")}
    assert supervisor.run(repo, "T", agents) == "REVIEW_REQUIRED"
    time.sleep(5)
    assert not marker.exists()


def test_staging_by_a_writer_is_reported(repo):
    (repo / "app" / "a.py").write_text("x = 3\n")
    board(repo, write=True, agents=["first"], allowed_files=["app/a.py"])
    agent = fake("import subprocess; subprocess.run(['git','add','app/a.py'], check=True); print('done')")
    assert supervisor.run(repo, "T", {"first": agent}) == "CHANGES_REQUESTED"
    assert state(repo)["outside_allowed_files"] == ["<git index>"]


def test_command_length_counts_utf16_units():
    code, _, error = supervisor.execute([sys.executable, "-c", "pass", "\U0001F600" * 17000], "", ".")
    assert code == -1 and "command line exceeds" in error


@pytest.mark.parametrize("write", [False, True])
def test_reader_and_writer_never_overlap(repo, write):
    board(repo, write=write, agents=["first"])
    path = repo / ".orchestration" / "task-board.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["tasks"]["OTHER"] = {"state": "IN_PROGRESS", "write": not write}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit):
        supervisor.run(repo, "T", {"first": fake("print(1)")})
    assert not (repo / ".orchestration" / "write.lock").exists()


def test_failed_claim_does_not_leak_the_writer_lock(repo, monkeypatch):
    def busy(*args):
        raise PermissionError("busy")

    board(repo, write=True, agents=["first"])
    monkeypatch.setattr(supervisor, "write_board", busy)
    with pytest.raises(PermissionError):
        supervisor.run(repo, "T", {"first": fake("print(1)")})
    assert not (repo / ".orchestration" / "write.lock").exists()


def test_next_reader_keeps_drafts_and_sees_stderr(repo):
    board(repo)
    first = fake("import sys; open('draft.md','w').write('DRAFT'); sys.exit('ERR-DETAIL 429 rate limit exceeded')",
                 done=False)
    second = fake("import sys; print(open('draft.md').read()); print(sys.stdin.read())")
    assert supervisor.run(repo, "T", {"first": first, "second": second}) == "REVIEW_REQUIRED"
    assert "DRAFT" in review(repo, "second") and "ERR-DETAIL" in review(repo, "second")


def recording_agents(started):
    """Two agents that record that they were launched, to prove there is no failover."""
    def agent(name):
        def build(directory, last_message, write, prompt):
            started.append(name)
            return fake("print(1)")(directory, last_message, write, prompt)
        return build
    return {"first": agent("first"), "second": agent("second")}


@pytest.mark.parametrize("write", [False, True])
def test_unverified_cleanup_keeps_the_writer_lock(repo, monkeypatch, write):
    def survive(self):
        raise OSError("agent processes survived termination")

    monkeypatch.setattr(supervisor.ProcessTree, "close", survive)
    board(repo, write=write, agents=["first", "second"])
    started = []
    with pytest.raises(supervisor.Uncontained):
        supervisor.run(repo, "T", recording_agents(started))
    assert started == ["first"]
    assert (repo / ".orchestration" / "write.lock").exists()
    assert state(repo)["state"] == "BLOCKED"


@pytest.mark.parametrize("method,error", [("__init__", OSError("no job")), ("__init__", AttributeError("x")),
                                          ("close", KeyboardInterrupt())])
@pytest.mark.parametrize("write", [False, True])
def test_any_containment_failure_stops_everything(repo, monkeypatch, method, error, write):
    def fail(self, *args):
        raise error

    original = getattr(supervisor.ProcessTree, method)
    monkeypatch.setattr(supervisor.ProcessTree, method, fail)
    board(repo, write=write, agents=["first", "second"])
    started = []
    with pytest.raises(supervisor.Uncontained):
        supervisor.run(repo, "T", recording_agents(started))
    assert started == ["first"]
    task = state(repo)
    assert task["state"] == "BLOCKED" and task.get("attempts", []) == []
    monkeypatch.setattr(supervisor.ProcessTree, method, original)
    for next_writes in (False, True):
        board(repo, write=next_writes)
        with pytest.raises(SystemExit):
            supervisor.run(repo, "T", {"first": fake("print(1)")})


@pytest.mark.parametrize("error", [OSError("access denied"), RuntimeError("x"), KeyboardInterrupt()])
@pytest.mark.parametrize("write", [False, True])
def test_a_failing_kill_cannot_hide_a_containment_failure(repo, monkeypatch, write, error):
    def fail(self, *args):
        raise error

    monkeypatch.setattr(supervisor.ProcessTree, "close", fail)
    monkeypatch.setattr(subprocess.Popen, "kill", fail)
    board(repo, write=write, agents=["first"])
    with pytest.raises(supervisor.Uncontained):
        supervisor.run(repo, "T", {"first": fake("print(1)")})
    assert (repo / ".orchestration" / "write.lock").exists()
