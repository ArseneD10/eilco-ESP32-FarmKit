from pathlib import Path

from fastapi.testclient import TestClient

from src.api import create_app
from src.brain.service import Brain
from src.weather.service import WeatherService
from src.weather.store import WeatherStore


def _client(tmp_path: Path) -> TestClient:
    weather = WeatherService(store=WeatherStore(tmp_path / "weather.db"))
    brain = Brain(weather=weather, camera=None, db_path=tmp_path / "brain.db")
    return TestClient(
        create_app(weather=weather, brain=brain, live=brain.live, bootstrap_weather=False, load_vision=False)
    )


def test_dashboard_page(tmp_path: Path):
    with _client(tmp_path) as client:
        res = client.get("/dashboard")
    assert res.status_code == 200
    assert "Cerveau" in res.text
    assert "text/html" in res.headers.get("content-type", "")


def test_dashboard_state_updates_after_tick(tmp_path: Path):
    with _client(tmp_path) as client:
        before = client.get("/dashboard/state").json()
        assert before["last_tick"] is None

        tick = client.post(
            "/rpc",
            json={
                "function": "tick",
                "kwargs": {
                    "temperature_c": 19.5,
                    "humidity_pct": 55,
                    "components": {"alarme": False, "pompe": True},
                },
            },
        ).json()
        assert tick["status"] == "ok"

        after = client.get("/dashboard/state").json()
        assert after["version"] >= before["version"]
        assert after["last_tick"]["temperature_c"] == 19.5
        assert after["last_tick"]["humidity_pct"] == 55
        assert after["components"]["pompe"] is True
        assert after["last_action"]["function"] == tick["function"]
        assert after["events"]
        assert after["events"][0]["function"] == "tick"
