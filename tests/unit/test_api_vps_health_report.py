import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check_api_vps_health.sh"
PASSED = "[api-vps][ssh:summary] status=passed critical_failures=0 warnings=1"


def _executable(path, content):
    path.write_text("#!/usr/bin/env bash\nset -eu\n" + content, encoding="utf-8")
    path.chmod(0o755)


def _environment(tmp_path):
    return {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "SKIP_PUBLIC_CHECKS": "true",
        "API_SSH_HOST": "fixture.invalid",
        "API_SSH_USER": "fixture",
        "API_PROJECT_DIR": str(tmp_path),
        "API_COMPOSE_FILE": "fixture.yml",
        "API_COMPOSE_SERVICE_CHECKS": "app db",
        "CHECK_BACKUPS": "false",
        "API_LOCAL_HEALTH_URL": "http://127.0.0.1:18080/api/health",
        "API_SSH_KEY_PATH": "",
    }


def _run(tmp_path, *, output="", status=0, public_only=False):
    script_args = ["--public-only"] if public_only else []
    # The runner checks for curl even when public probes are disabled.
    _executable(tmp_path / "curl", "exit 97\n")
    _executable(
        tmp_path / "ssh",
        'cat >/dev/null\nprintf "%s\\n" "$FAKE_OUTPUT"\nexit "$FAKE_STATUS"\n',
    )
    return subprocess.run(
        ["bash", str(SCRIPT), *script_args],
        env={**_environment(tmp_path), "FAKE_OUTPUT": output, "FAKE_STATUS": str(status)},
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )


def test_truncated_ssh_report_cannot_turn_green(tmp_path):
    result = _run(tmp_path, output="[api-vps][ssh:fail] disk usage critical")
    assert result.returncode == 1
    assert "did not return a consistent passing remote summary" in result.stdout
    assert "[api-vps][summary] status=failed" in result.stdout


def test_empty_failed_duplicate_or_contradictory_summary_fails(tmp_path):
    for output, status in (
        ("", 0),
        ("[api-vps][ssh:summary] status=failed critical_failures=1 warnings=0", 0),
        (f"{PASSED}\n{PASSED}", 0),
        (f"[api-vps][ssh:fail] localhost app health failed\n{PASSED}", 0),
        (PASSED, 255),
    ):
        result = _run(tmp_path, output=output, status=status)
        assert result.returncode == 1
        assert "[api-vps][summary] status=failed" in result.stdout


def test_complete_report_and_public_only_have_expected_status(tmp_path):
    good = _run(tmp_path, output=PASSED)
    assert good.returncode == 0
    assert "[api-vps][summary] status=passed" in good.stdout
    public = _run(tmp_path, status=255, public_only=True)
    assert public.returncode == 0
    assert "skipped (--public-only)" in public.stdout


def test_compose_probes_cannot_consume_the_remote_program(tmp_path):
    (tmp_path / "fixture.yml").touch()
    (tmp_path / ".active-api-slot").write_text("blue\n")
    _executable(tmp_path / "ssh", 'while [ "$1" != bash ]; do shift; done\nexec "$@"\n')
    _executable(
        tmp_path / "docker",
        '''
cat > /dev/null
case " $* " in
  *" ps --services "*) printf 'app-blue\ndb\n' ;;
  *" exec -T app-blue "*) printf 'fixture object storage check passed\n' ;;
esac
''',
    )
    _executable(tmp_path / "df", "printf 'header\\nfixture 100 10 90 10%% /\\n'\n")
    _executable(
        tmp_path / "curl",
        '''[[ "${!#}" = "http://127.0.0.1:18080/api/health" ]]
printf '{"status":"ok","database":"online"}\\n'
''',
    )
    _executable(tmp_path / "openssl", "exit 1\n")
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=_environment(tmp_path),
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "container running: app-blue" in result.stdout
    assert "localhost app health passed" in result.stdout
    assert "[api-vps][ssh:summary] status=passed" in result.stdout


def test_patroni_probes_stable_proxy_for_either_primary_and_reports_target():
    workflow = (ROOT / ".github/workflows/check-api-vps-health.yml").read_text()
    patroni_branch = workflow.split('if [ "${API_DB_HA_MODE}" = "patroni" ]; then', 1)[1]
    patroni_branch = patroni_branch.split('elif [ "${API_DB_HA_MODE}" != "physical" ]', 1)[0]
    assert "18000" not in patroni_branch
    assert patroni_branch.rsplit('fi', maxsplit=1)[1].strip().endswith(
        'API_LOCAL_HEALTH_URL="http://127.0.0.1:18080/api/health"'
    )
    assert 'api_local_health_url=%s\\n' in workflow
    assert 'steps.health_check.outputs.api_local_health_url' in workflow
