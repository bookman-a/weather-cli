"""weather-cli 单元测试（monkeypatch 模拟网络，无需真实联网）。"""

import json

import pytest

from weather_cli import api
from weather_cli.api import (
    AirQuality,
    CityNotFoundError,
    CurrentWeather,
    DailyForecast,
    Location,
    WeatherAPIError,
    WeatherReport,
    aqi_category,
    describe_weather,
    geocode,
    get_air_quality,
    get_weather,
    wind_direction_to_text,
)
from weather_cli.cache import Cache
from weather_cli.cli import main, render_text, report_to_dict

GEOCODE_RESPONSE = {
    "results": [
        {
            "name": "北京",
            "latitude": 39.9075,
            "longitude": 116.3972,
            "admin1": "北京市",
            "timezone": "Asia/Shanghai",
            "population": 21_893_095,
        }
    ]
}

FORECAST_RESPONSE = {
    "current": {
        "time": "2026-12-20T10:00",
        "temperature_2m": 2.3,
        "relative_humidity_2m": 35,
        "apparent_temperature": -1.5,
        "is_day": 1,
        "weather_code": 1,
        "wind_speed_10m": 12.4,
        "wind_direction_10m": 315,
    },
    "daily": {
        "time": ["2026-12-20", "2026-12-21"],
        "weather_code": [1, 3],
        "temperature_2m_max": [5.0, 4.0],
        "temperature_2m_min": [-4.0, -3.0],
        "precipitation_probability_max": [0, 20],
    },
}

HOURLY_RESPONSE = {
    "hourly": {
        "time": [
            "2026-12-20T08:00",
            "2026-12-20T09:00",
            "2026-12-20T10:00",
            "2026-12-20T11:00",
            "2026-12-20T12:00",
            "2026-12-20T13:00",
        ],
        "temperature_2m": [-1.0, 0.0, 2.3, 3.0, 4.0, 4.5],
        "weather_code": [1, 1, 1, 2, 2, 3],
        "precipitation_probability": [0, 0, 0, 10, 20, 30],
    }
}

AIR_QUALITY_RESPONSE = {
    "current": {
        "time": "2026-12-20T10:00",
        "us_aqi": 42,
        "pm2_5": 18.2,
        "pm10": 30.5,
        "nitrogen_dioxide": 22.1,
        "ozone": 55.0,
    }
}


@pytest.fixture
def beijing():
    return Location(
        name="北京",
        latitude=39.9075,
        longitude=116.3972,
        admin1="北京市",
        timezone="Asia/Shanghai",
    )


def _build_report(location, with_hourly=False, with_aqi=False):
    hourly = []
    if with_hourly:
        hourly = [
            api.HourlyForecast("2026-12-20T10:00", 2.3, 1, 0),
            api.HourlyForecast("2026-12-20T11:00", 3.0, 2, 10),
        ]
    aqi = None
    if with_aqi:
        aqi = AirQuality(42, 18.2, 30.5, 22.1, 55.0)

    return WeatherReport(
        location=location,
        current=CurrentWeather(
            temperature=1.0,
            apparent_temperature=-2.0,
            humidity=40,
            weather_code=0,
            wind_speed=5.0,
            wind_direction=180,
            is_day=True,
            observed_at="2026-12-20T10:00",
        ),
        daily=[DailyForecast("2026-12-20", 0, 5.0, -4.0, 0)],
        hourly=hourly,
        air_quality=aqi,
    )


def test_describe_weather_known_and_unknown():
    assert describe_weather(0) == "晴"
    assert describe_weather(61) == "小雨"
    assert "未知" in describe_weather(999)


def test_wind_direction():
    assert wind_direction_to_text(0) == "北风"
    assert wind_direction_to_text(90) == "东风"
    assert wind_direction_to_text(315) == "西北风"


def test_aqi_category():
    assert aqi_category(None) == "未知"
    assert aqi_category(30) == "优"
    assert aqi_category(80) == "中等"
    assert aqi_category(120) == "敏感人群不健康"
    assert aqi_category(170) == "不健康"
    assert aqi_category(250) == "非常不健康"
    assert aqi_category(400) == "危险"


def test_geocode_success(monkeypatch):
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: GEOCODE_RESPONSE)
    location = geocode("北京")
    assert location.name == "北京"
    assert location.latitude == pytest.approx(39.9075)
    assert "北京" in location.display_name


def test_geocode_picks_most_populated(monkeypatch):
    response = {
        "results": [
            {
                "name": "佛山",
                "latitude": 24.0,
                "longitude": 103.0,
                "admin1": "云南",
                "population": 1000,
            },
            {
                "name": "佛山",
                "latitude": 23.02,
                "longitude": 113.12,
                "admin1": "广东",
                "population": 9_500_000,
            },
        ]
    }
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: response)
    location = geocode("佛山")
    assert location.admin1 == "广东"


def test_geocode_suffix_retry(monkeypatch):
    def fake_get_json(url, timeout=10):
        if "%E5%B8%82" in url:  # 「市」字的 URL 编码
            return {
                "results": [
                    {
                        "name": "佛山市",
                        "latitude": 23.03,
                        "longitude": 113.13,
                        "admin1": "广东",
                        "population": 9_042_509,
                    }
                ]
            }
        return {
            "results": [
                {
                    "name": "佛山",
                    "latitude": 28.73,
                    "longitude": 98.81,
                    "admin1": "云南",
                }
            ]
        }

    monkeypatch.setattr(api, "_get_json", fake_get_json)
    location = geocode("佛山")
    assert location.admin1 == "广东"
    assert location.name == "佛山市"


def test_geocode_city_not_found(monkeypatch):
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: {"results": []})
    with pytest.raises(CityNotFoundError):
        geocode("不存在的城市xyz")


def test_get_weather_parsing(monkeypatch, beijing):
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: FORECAST_RESPONSE)
    report = get_weather(beijing, forecast_days=2)

    assert report.current.temperature == pytest.approx(2.3)
    assert report.current.humidity == 35
    assert report.current.description == "大致晴朗"
    assert report.current.wind_direction_text == "西北风"
    assert len(report.daily) == 2
    assert report.daily[0].temp_max == 5.0
    assert report.hourly == []


def test_get_weather_hourly_slicing(monkeypatch, beijing):
    merged = {**FORECAST_RESPONSE, **HOURLY_RESPONSE}
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: merged)

    report = get_weather(beijing, hourly=True, hours=3)

    assert [h.hour_label for h in report.hourly] == ["10:00", "11:00", "12:00"]
    assert report.hourly[0].temperature == pytest.approx(2.3)
    assert report.hourly[1].precipitation_probability == 10
    assert report.hourly[0].description == "大致晴朗"


def test_get_weather_missing_current(monkeypatch, beijing):
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: {"daily": {}})
    with pytest.raises(WeatherAPIError):
        get_weather(beijing)


def test_get_air_quality_parsing(monkeypatch, beijing):
    monkeypatch.setattr(
        api, "_get_json", lambda url, timeout=10: AIR_QUALITY_RESPONSE
    )
    aqi = get_air_quality(beijing)
    assert aqi.us_aqi == 42
    assert aqi.category == "优"
    assert aqi.pm25 == pytest.approx(18.2)
    assert aqi.ozone == pytest.approx(55.0)


def test_get_air_quality_missing_current(monkeypatch, beijing):
    monkeypatch.setattr(api, "_get_json", lambda url, timeout=10: {})
    with pytest.raises(WeatherAPIError):
        get_air_quality(beijing)


def test_cache_hit_expiry_and_clear(tmp_path):
    cache_file = tmp_path / "cache.json"
    cache = Cache(cache_file)

    assert cache.get("k", ttl=60) is None
    cache.set("k", {"a": 1}, ttl=60)
    assert cache.get("k", ttl=60) == {"a": 1}

    reopened = Cache(cache_file)
    assert reopened.get("k", ttl=60) == {"a": 1}

    reopened._data["k"]["expires_at"] = 0
    assert reopened.get("k", ttl=60) is None

    reopened.set("keep", 1, ttl=60)
    reopened.clear()
    assert Cache(cache_file).get("keep", ttl=60) is None
    assert not cache_file.exists()


def test_cache_disabled_with_zero_ttl(tmp_path):
    cache = Cache(tmp_path / "c.json")
    cache.set("k", 1, ttl=0)
    assert cache.get("k", ttl=0) is None


def test_request_json_uses_cache(monkeypatch, tmp_path):
    calls = []

    def fake_http(url, timeout=10):
        calls.append(url)
        return {"ok": True}

    monkeypatch.setattr(api, "_get_json", fake_http)
    cache = Cache(tmp_path / "c.json")

    first = api._request_json("https://example.com", cache=cache, ttl=60)
    second = api._request_json("https://example.com", cache=cache, ttl=60)
    assert first == second == {"ok": True}
    assert len(calls) == 1


def test_render_text_contains_sections(beijing):
    report = _build_report(beijing, with_hourly=True, with_aqi=True)
    text = render_text(report)
    assert "北京" in text
    assert "未来 2 小时" in text
    assert "空气质量" in text
    assert "PM2.5" in text
    assert "逐日预报" in text


def test_report_to_dict_json_serializable(beijing):
    report = _build_report(beijing, with_hourly=True, with_aqi=True)
    payload = report_to_dict(report)
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "北京" in serialized
    assert payload["air_quality"]["category"] == "优"
    assert len(payload["hourly"]) == 2


def test_cli_success(monkeypatch, capsys, beijing):
    monkeypatch.setattr("weather_cli.cli.geocode", lambda *a, **k: beijing)
    monkeypatch.setattr(
        "weather_cli.cli.get_weather",
        lambda *a, **k: _build_report(beijing),
    )

    exit_code = main(["北京", "--no-cache"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "北京" in out


def test_cli_multi_city(monkeypatch, capsys, beijing):
    shanghai = Location(name="上海", latitude=31.23, longitude=121.47, admin1="上海市")

    def fake_geocode(city, *a, **k):
        if city == "幽灵城市":
            raise CityNotFoundError(f"未找到城市：{city}")
        return beijing if city == "北京" else shanghai

    monkeypatch.setattr("weather_cli.cli.geocode", fake_geocode)
    monkeypatch.setattr(
        "weather_cli.cli.get_weather",
        lambda loc, **k: _build_report(loc),
    )

    exit_code = main(["北京", "上海", "幽灵城市", "--no-cache"])
    captured = capsys.readouterr()

    assert exit_code == 2
    assert "北京" in captured.out
    assert "上海" in captured.out
    assert "未找到城市" in captured.err


def test_cli_aqi_flag(monkeypatch, capsys, beijing):
    monkeypatch.setattr("weather_cli.cli.geocode", lambda *a, **k: beijing)
    monkeypatch.setattr(
        "weather_cli.cli.get_weather",
        lambda *a, **k: _build_report(beijing),
    )
    monkeypatch.setattr(
        "weather_cli.cli.get_air_quality",
        lambda *a, **k: AirQuality(42, 18.2, 30.5, 22.1, 55.0),
    )

    exit_code = main(["北京", "--aqi", "--no-cache"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "AQI 42" in out


def test_cli_json_multi_city_envelope(monkeypatch, capsys, beijing):
    shanghai = Location(name="上海", latitude=31.23, longitude=121.47, admin1="上海市")

    def fake_geocode(city, *a, **k):
        if city == "幽灵":
            raise CityNotFoundError("未找到城市：幽灵")
        return beijing if city == "北京" else shanghai

    monkeypatch.setattr("weather_cli.cli.geocode", fake_geocode)
    monkeypatch.setattr(
        "weather_cli.cli.get_weather",
        lambda loc, **k: _build_report(loc),
    )

    exit_code = main(["北京", "幽灵", "--json", "--no-cache"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 2
    assert len(payload["results"]) == 1
    assert payload["results"][0]["location"]["name"] == "北京"
    assert payload["errors"][0]["city"] == "幽灵"


def test_cli_city_not_found(monkeypatch, capsys):
    def raise_not_found(*a, **k):
        raise CityNotFoundError("未找到城市：不存在的城市")

    monkeypatch.setattr("weather_cli.cli.geocode", raise_not_found)
    exit_code = main(["不存在的城市", "--no-cache"])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "未找到城市" in captured.err
