import importlib.util
import io
from pathlib import Path
from unittest.mock import MagicMock, patch
import zipfile

from fastapi.testclient import TestClient
import pytest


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


def test_wp_runner_shared_releases_and_preserves_customer_plugins(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("WP_RUNNER_API_TOKEN", "runner_secret_test_token")
    monkeypatch.setenv("WP_RELEASES_BASE_DIR", str(tmp_path / "releases"))
    monkeypatch.setenv("WP_SITES_BASE_DIR", str(tmp_path / "sites"))
    runner_mod = _load_wp_runner_module()
    client = TestClient(runner_mod.app)
    headers = {"Authorization": "Bearer runner_secret_test_token"}

    # Injection in version or plugin slug rejected (422)
    assert (
        client.post(
            "/wp/releases/core/stage",
            headers=headers,
            json={"version": "6.7.2; whoami"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/wp/releases/plugins/stage",
            headers=headers,
            json={"slug": "../evil", "version": "1.0.0"},
        ).status_code
        == 422
    )

    # Prepare mock core + plugin release files on disk
    core_dir = tmp_path / "releases" / "core" / "6.8.0"
    core_dir.mkdir(parents=True)
    (core_dir / "wp-load.php").write_text("<?php // core", encoding="utf-8")
    (core_dir / "wp-admin").mkdir()

    plugin_dir = tmp_path / "releases" / "plugins" / "litespeed-cache" / "6.5.2"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "litespeed-cache.php").write_text("<?php // plugin", encoding="utf-8")

    # Pre-existing customer-installed plugin inside tenant's writable wp-content/plugins/
    customer_plugin_dir = (
        tmp_path / "sites" / "negocio.gon.pe" / "public_html" / "wp-content" / "plugins" / "mi-plugin-propio"
    )
    customer_plugin_dir.mkdir(parents=True)
    (customer_plugin_dir / "plugin.php").write_text("<?php // customer", encoding="utf-8")

    # Promote core & plugin to stable (mocking symlink/atomic ops if OS disallows symlinks)
    mock_proc = MagicMock(returncode=0, stdout="Success", stderr="")
    linked_targets: list[tuple[Path, Path]] = []

    def fake_atomic_symlink(target: Path, link_path: Path) -> None:
        linked_targets.append((target, link_path))
        link_path.parent.mkdir(parents=True, exist_ok=True)
        if not link_path.exists():
            link_path.mkdir(parents=True, exist_ok=True)

    with (
        patch.object(runner_mod, "_atomic_symlink", side_effect=fake_atomic_symlink),
        patch.object(runner_mod.subprocess, "run", return_value=mock_proc) as mock_run,
    ):
        p_core = client.post(
            "/wp/releases/core/promote",
            headers=headers,
            json={"version": "6.8.0", "channel": "stable"},
        )
        assert p_core.status_code == 200, p_core.text

        p_plug = client.post(
            "/wp/releases/plugins/promote",
            headers=headers,
            json={"slug": "litespeed-cache", "version": "6.5.2", "channel": "stable"},
        )
        assert p_plug.status_code == 200, p_plug.text
        manifest = (tmp_path / "releases" / "managed-plugins.json").read_text(encoding="utf-8")
        assert "litespeed-cache" in manifest

        sync_resp = client.post(
            "/wp/tenants/sync",
            headers=headers,
            json={
                "domain_name": "negocio.gon.pe",
                "system_user": "gp_test01",
                "channel": "stable",
                "base_plugins": ["litespeed-cache"],
                "activate_plugins": ["litespeed-cache"],
                "run_db_upgrade": True,
            },
        )
        assert sync_resp.status_code == 200, sync_resp.text
        assert sync_resp.json()["linked_base_plugins"] == ["litespeed-cache"]
        # Customer's own plugin remains intact!
        assert (customer_plugin_dir / "plugin.php").exists()
        assert mock_run.call_count == 2
        for call in mock_run.call_args_list:
            assert call.kwargs.get("shell") is False
            assert "--allow-root" not in call.args[0]


def _zip_bytes(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("files", "expected_status"),
    [
        ({"litespeed-cache/litespeed-cache.php": "<?php", "litespeed-cache/src/a.php": "<?php"}, 200),
        ({"litespeed-cache/../../evil.php": "<?php"}, 502),
        ({"otro-plugin/x.php": "<?php"}, 502),
    ],
)
def test_wp_runner_plugin_stage_fills_release_dir(
    monkeypatch, tmp_path, files: dict[str, str], expected_status: int
) -> None:
    monkeypatch.setenv("WP_RUNNER_API_TOKEN", "runner_secret_test_token")
    monkeypatch.setenv("WP_RELEASES_BASE_DIR", str(tmp_path / "releases"))
    runner_mod = _load_wp_runner_module()
    monkeypatch.setattr(runner_mod, "_download_plugin_zip", lambda _s, _v: _zip_bytes(files))

    resp = TestClient(runner_mod.app).post(
        "/wp/releases/plugins/stage",
        headers={"Authorization": "Bearer runner_secret_test_token"},
        json={"slug": "litespeed-cache", "version": "6.5.2"},
    )

    assert resp.status_code == expected_status, resp.text
    target = tmp_path / "releases" / "plugins" / "litespeed-cache" / "6.5.2"
    if expected_status == 200:
        assert (target / "litespeed-cache.php").is_file()
        assert (target / "src" / "a.php").is_file()
    else:
        assert not target.exists()
        assert not list(tmp_path.rglob("evil.php"))
