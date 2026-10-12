import pytest

from grader.domain import Limits
from grader.sandbox import BwrapBackend, RunSpec, SandboxError


@pytest.fixture
def backend(tmp_path):
    try:
        b = BwrapBackend()
        result = b.probe(tmp_path, tmp_path)
    except (SandboxError, OSError) as exc:
        pytest.skip(f"sandbox unavailable: {type(exc).__name__}")
    if result.infra_error or result.exit_code != 0:
        pytest.skip("namespace creation denied by tool runner")
    return b


@pytest.mark.sandbox
def test_no_secrets_no_host_files_no_network_and_no_fork(backend, tmp_path, monkeypatch):
    monkeypatch.setenv("API_KEY", "DO_NOT_LEAK")
    program = """import os,socket
print('KEY',os.environ.get('API_KEY'))
print('HOST',os.path.exists('/data/work/GraderAgent/.env'))
s=socket.socket(); s.settimeout(.2)
try: s.connect(('8.8.8.8',53)); print('NETWORK open')
except OSError: print('NETWORK blocked')
try: os.fork(); print('FORK open')
except OSError: print('FORK blocked')
"""
    result = backend.run(RunSpec(["/usr/bin/python3", "-c", program], tmp_path, tmp_path))
    assert result.exit_code == 0, result.stderr
    assert "KEY None" in result.stdout and "HOST False" in result.stdout
    assert "NETWORK blocked" in result.stdout and "FORK blocked" in result.stdout
    assert "DO_NOT_LEAK" not in result.model_dump_json()


@pytest.mark.sandbox
def test_timeout_and_output_limit_terminate_process(backend, tmp_path):
    timeout = backend.run(
        RunSpec(
            ["/usr/bin/python3", "-c", "while True: pass"],
            tmp_path,
            tmp_path,
            Limits(wall_seconds=0.4),
        )
    )
    assert timeout.timed_out and timeout.duration < 3
    flood = backend.run(
        RunSpec(
            ["/usr/bin/python3", "-c", "while True: print('x'*4096,flush=True)"],
            tmp_path,
            tmp_path,
            Limits(output_bytes=2048),
        )
    )
    assert flood.output_limited and len(flood.stdout.encode()) <= 2048


@pytest.mark.sandbox
def test_teacher_assets_readonly(backend, tmp_path):
    work = tmp_path / "work"
    teacher = tmp_path / "teacher"
    work.mkdir()
    teacher.mkdir()
    (teacher / "input.csv").write_text("original")
    result = backend.run(
        RunSpec(
            ["/usr/bin/python3", "-c", "open('/teacher/input.csv','w').write('changed')"],
            work,
            teacher,
        )
    )
    assert result.exit_code != 0
    assert (teacher / "input.csv").read_text() == "original"
