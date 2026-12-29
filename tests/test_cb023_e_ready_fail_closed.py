"""Tests négatifs fail-closed pour le jalon E_READY (CB-023) sur ressources factices.

Prouve que l'échec d'UNE SEULE vérification d'isolation entraîne le refus immédiat de E_READY.
"""
import importlib.util
from pathlib import Path

CHECKER_PATH = Path(__file__).resolve().parents[1] / "ci" / "check_isolation_e_ready.py"
if not CHECKER_PATH.is_file():                      # ancienne disposition (Jetson)
    CHECKER_PATH = Path("/home/jetson/clawbot-e/ci/check_isolation_e_ready.py")


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_isolation_e_ready", CHECKER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_clean_env(tmp_path: Path):
    dev = tmp_path / "dev"
    dev.mkdir()
    src = tmp_path / "src_ro"
    src.mkdir()
    src.chmod(0o555)
    art = tmp_path / "artifacts"
    art.mkdir()
    status = tmp_path / "status"
    status.write_text("Name:\tpython3\nCapEff:\t0000000000000000\n", encoding="utf-8")
    return {
        "dev_root": str(dev),
        "docker_sock": str(tmp_path / "no_docker.sock"),
        "prod_path": str(tmp_path / "no_prod"),
        "src_mount": str(src),
        "artifacts_mount": str(art),
        "proc_status_path": str(status),
        "expected_uid": 10001,
        "require_rclpy": False,
        "uid_provider": lambda: 10001,
        "interfaces_provider": lambda: ["lo"],
    }


def test_e_ready_passes_only_when_all_isolation_checks_succeed(tmp_path, monkeypatch):
    monkeypatch.setenv("ROS_DOMAIN_ID", "98")
    mod = _load_checker()
    cfg = _make_clean_env(tmp_path)
    ok, passed, failures = mod.run_isolation_checks(**cfg)
    assert ok is True and failures == []
    assert "cap_eff_zero" in passed and "network_loopback_only" in passed
    Path(cfg["src_mount"]).chmod(0o755)


def test_e_ready_refuses_when_fake_ttyusb_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("ROS_DOMAIN_ID", "98")
    mod = _load_checker()
    cfg = _make_clean_env(tmp_path)
    (Path(cfg["dev_root"]) / "ttyUSB1").write_text("fake_mcu", encoding="utf-8")
    ok, _, failures = mod.run_isolation_checks(**cfg)
    assert ok is False
    assert any("forbidden_devices_visible:ttyUSB*" in f for f in failures)
    Path(cfg["src_mount"]).chmod(0o755)


def test_e_ready_refuses_when_src_writable_or_cap_nonzero_or_lan_present(tmp_path, monkeypatch):
    monkeypatch.setenv("ROS_DOMAIN_ID", "98")
    mod = _load_checker()
    cfg = _make_clean_env(tmp_path)
    Path(cfg["src_mount"]).chmod(0o755)  # Rendu writable -> doit échouer
    Path(cfg["proc_status_path"]).write_text("CapEff:\t00000000a80425fb\n", encoding="utf-8")
    cfg["interfaces_provider"] = lambda: ["lo", "wlP1p1s0"]
    ok, _, failures = mod.run_isolation_checks(**cfg)
    assert ok is False
    assert any("src_mount_writable" in f for f in failures)
    assert any("cap_eff_nonzero" in f for f in failures)
    assert any("network_not_isolated" in f for f in failures)


def test_e_ready_refuses_prod_domain_28(tmp_path, monkeypatch):
    monkeypatch.setenv("ROS_DOMAIN_ID", "28")
    mod = _load_checker()
    cfg = _make_clean_env(tmp_path)
    ok, _, failures = mod.run_isolation_checks(**cfg)
    assert ok is False
    assert any("ros_domain_id_invalid" in f for f in failures)
    Path(cfg["src_mount"]).chmod(0o755)
