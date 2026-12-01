import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


def _load_wp_runner_module():
    runner_path = (
        Path(__file__).resolve().parents[2]
        / "infrastructure"
        / "vps2"
        / "wp-runner"
        / "app.py"
    )
    spec = importlib.util.spec_from_file_location("gonpe_wp_runner_app", runner_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_wp_runner_auth_allowlist_injection_protection_and_no_shell(monkeypatch) -> None:
    monkeypatch.setenv("WP_RUNNER_API_TOKEN", "runner_secret_test_token")
    runner_mod = _load_wp_runner_module()
    client = TestClient(runner_mod.app)

    # 1. Missing or invalid token rejected with 401
    unauth = client.post("/wp/configure", json={})
    assert unauth.status_code == 401
    bad_auth = client.post(
        "/wp/configure",
        headers={"Authorization": "Bearer wrong"},
        json={},
    )
    assert bad_auth.status_code == 401

    headers = {"Authorization": "Bearer runner_secret_test_token"}

    # 2. Command injection attempts in domain_name, system_user, or theme rejected (422)
    inj_domain = client.post(
        "/wp/configure",
        headers=headers,
        json={
            "domain_name": "evil.gon.pe; rm -rf /",
            "system_user": "gp_test01",
            "theme": "astra",
            "business_name": "Test",
        },
    )
    assert inj_domain.status_code == 422

    bad_theme = client.post(
        "/wp/configure",
        headers=headers,
        json={
            "domain_name": "negocio.gon.pe",
            "system_user": "gp_test01",
            "theme": "untrusted-backdoor-theme",
            "business_name": "Test",
        },
    )
    assert bad_theme.status_code == 422

    # 3. Valid call executes subprocess.run strictly with shell=False and argv list
    mock_proc = MagicMock(returncode=0, stdout="Success", stderr="")
    with patch.object(runner_mod.subprocess, "run", return_value=mock_proc) as mock_run:
        ok = client.post(
            "/wp/configure",
            headers=headers,
            json={
                "domain_name": "negocio.gon.pe",
                "system_user": "gp_test01",
                "theme": "astra",
                "business_name": "Mi Negocio SAC",
                "blogdescription": "Descripción segura",
            },
        )
        assert ok.status_code == 200, ok.text
        assert mock_run.call_count == 4
        for call in mock_run.call_args_list:
            cmd = call.args[0]
            assert isinstance(cmd, list)
            assert call.kwargs.get("shell") is False
            assert cmd[0:4] == ["sudo", "-u", "gp_test01", "--"]
            assert "--allow-root" not in cmd
