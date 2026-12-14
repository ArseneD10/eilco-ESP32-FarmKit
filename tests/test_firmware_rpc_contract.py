"""End-to-end RPC contract tests between the compiled C++ ESP32 firmware logic and FastAPI Brain."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.api import create_app
from src.brain.service import Brain
from src.config import TIMEZONE
from src.weather.features import HUM_COL, TEMP_COL
from src.weather.service import WeatherService
from src.weather.store import WeatherStore

REPO_ROOT = Path(__file__).resolve().parent.parent
FIRMWARE_DIR = REPO_ROOT / "firmware" / "smart_farm"
CPP_TEST_FILE = REPO_ROOT / "tests" / "firmware" / "test_farm_logic.cpp"


class FakeCamera:
    def __init__(self) -> None:
        self.alert: dict | None = None

    def latest_alert(self) -> dict | None:
        return self.alert


@pytest.fixture(scope="module")
def firmware_cli() -> Path:
    if shutil.which("g++") is None:
        pytest.skip("g++ is required to compile firmware C++ tests")

    build_dir = Path(tempfile.mkdtemp(prefix="eilco_fw_test_"))
    binary = build_dir / "test_farm_logic"
    cmd = [
        "g++",
        "-std=c++17",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-I{FIRMWARE_DIR}",
        str(FIRMWARE_DIR / "farm_logic.cpp"),
        str(FIRMWARE_DIR / "rpc_protocol.cpp"),
        str(CPP_TEST_FILE),
        "-o",
        str(binary),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Firmware C++ build failed:\n{proc.stderr}"
    return binary


def _app(tmp_path: Path, camera: FakeCamera | None = None) -> TestClient:
    weather = WeatherService(store=WeatherStore(tmp_path / "weather.db"))
    brain = Brain(weather=weather, camera=camera, db_path=tmp_path / "brain.db")
    app = create_app(weather=weather, brain=brain, live=brain.live, bootstrap_weather=False, load_vision=False)
    return TestClient(app)


def _emit_tick(binary: Path, *args: str) -> dict:
    proc = subprocess.run([str(binary), *args], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def _parse_response(binary: Path, response_body: dict) -> str:
    proc = subprocess.run(
        [str(binary), "--parse-response", json.dumps(response_body)],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def test_cpp_firmware_suite_t01_to_t12(firmware_cli: Path) -> None:
    proc = subprocess.run([str(firmware_cli)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_firmware_tick_roundtrip_with_brain_server(firmware_cli: Path, tmp_path: Path) -> None:
    camera = FakeCamera()
    with _app(tmp_path, camera=camera) as client:
        # 1. Tick normal + omission propre des mesures DHT11 en erreur
        r_ok = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick")).json()
        assert r_ok["status"] == "ok" and r_ok["function"] == "noop"
        assert "status_ok=1 type=0" in _parse_response(firmware_cli, r_ok)

        r_no_dht = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick-no-dht")).json()
        assert r_no_dht["status"] == "ok" and r_no_dht["function"] == "noop"

        # 2. Ordres enqueue -> set_output sur les 5 composants du firmware
        for comp in ("alarme", "pompe", "led", "ventilateur", "porte"):
            enq = client.post(
                "/rpc",
                json={"function": "enqueue", "kwargs": {"function": "set_output", "kwargs": {"name": comp, "on": True}}},
            ).json()
            assert enq["status"] == "ok"
            resp = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "0", "0", "0", "0")).json()
            assert resp == {"status": "ok", "function": "set_output", "kwargs": {"name": comp, "on": True}}
            parsed = _parse_response(firmware_cli, resp)
            assert f"status_ok=1 type=1 fn=set_output name={comp} has_on=1 on=1" in parsed

        # 3. Déduplication côté Brain lorsque le composant est déjà dans l'état demandé
        client.post(
            "/rpc",
            json={"function": "enqueue", "kwargs": {"function": "set_output", "kwargs": {"name": "pompe", "on": True}}},
        )
        skipped = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "1", "0", "0", "0")).json()
        assert skipped["status"] == "ok" and skipped["function"] == "noop"

        # 4. Alertes vision (renard -> on, passant -> off)
        camera.alert = {"function": "alert", "kwargs": {"on": True, "reason": "renard", "name": "alarme"}}
        alert_on = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "0", "0", "0", "0")).json()
        assert alert_on["function"] == "alert" and alert_on["kwargs"]["on"] is True
        assert "status_ok=1 type=2 fn=alert name=alarme has_on=1 on=1 reason=renard" in _parse_response(
            firmware_cli, alert_on
        )

        camera.alert = {"function": "alert", "kwargs": {"on": False, "reason": "passant", "name": "alarme"}}
        alert_off = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "1", "0", "0", "0", "0")).json()
        assert alert_off["function"] == "alert" and alert_off["kwargs"]["on"] is False
        assert "status_ok=1 type=2 fn=alert name=alarme has_on=1 on=0 reason=passant" in _parse_response(
            firmware_cli, alert_off
        )
        camera.alert = None

        # 5. Prévision météo nocturne dans noop parsée par le C++
        end = pd.Timestamp.now(tz=TIMEZONE).floor("h") + pd.Timedelta(hours=14)
        start = end - pd.Timedelta(days=50)
        index = pd.date_range(start, end, freq="h", tz=TIMEZONE)
        store = WeatherStore(tmp_path / "weather.csv")
        store.insert_openmeteo_batch(pd.DataFrame({TEMP_COL: 11.5, HUM_COL: 72.0}, index=index))

        forecast_noop = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick")).json()
        assert forecast_noop["status"] == "ok" and forecast_noop["function"] == "noop"
        assert "temperature_night_c" in forecast_noop["kwargs"]
        assert "has_forecast=1" in _parse_response(firmware_cli, forecast_noop)


def test_telegram_manual_auto_system_roundtrip_with_cpp_parser(firmware_cli: Path, tmp_path: Path) -> None:
    from src.telegram.handlers import rpc_enqueue_manual_set, rpc_enqueue_mode, rpc_enqueue_system

    with _app(tmp_path) as client:
        # Tick initial (pompe=1)
        init_resp = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "1", "0", "0", "0")).json()
        assert init_resp["function"] == "noop"

        # 1. Forçage manuel pompe ON même si pompe=1 -> transmis sans 'force' au firmware
        enq_manual = client.post("/rpc", json=rpc_enqueue_manual_set("pompe", True)).json()
        assert enq_manual["status"] == "ok"
        manual_resp = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "1", "0", "0", "0")).json()
        assert manual_resp == {"status": "ok", "function": "set_output", "kwargs": {"name": "pompe", "on": True}}
        parsed_manual = _parse_response(firmware_cli, manual_resp)
        assert "status_ok=1 type=1 fn=set_output name=pompe has_on=1 on=1" in parsed_manual

        # 2. Ordre set_mode name=all mode=auto -> parsé par C++
        enq_mode = client.post("/rpc", json=rpc_enqueue_mode("all", "auto")).json()
        assert enq_mode["status"] == "ok"
        mode_resp = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "1", "0", "0", "0")).json()
        assert mode_resp == {"status": "ok", "function": "set_mode", "kwargs": {"name": "all", "mode": "auto"}}
        parsed_mode = _parse_response(firmware_cli, mode_resp)
        assert "status_ok=1" in parsed_mode
        assert "fn=set_mode name=all" in parsed_mode
        assert "mode=auto" in parsed_mode

        # 3. Ordre system action=stop_all -> parsé par C++
        enq_sys = client.post("/rpc", json=rpc_enqueue_system("stop_all")).json()
        assert enq_sys["status"] == "ok"
        sys_resp = client.post("/rpc", json=_emit_tick(firmware_cli, "--emit-tick", "0", "0", "0", "0", "0")).json()
        assert sys_resp == {"status": "ok", "function": "system", "kwargs": {"action": "stop_all"}}
        parsed_sys = _parse_response(firmware_cli, sys_resp)
        assert "status_ok=1" in parsed_sys
        assert "fn=system" in parsed_sys
        assert "action=stop_all" in parsed_sys

