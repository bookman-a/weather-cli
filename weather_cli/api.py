"""Open-Meteo 接口封装。

只使用 Python 标准库，无需安装 requests 等第三方依赖。

- 地理编码：https://open-meteo.com/en/docs/geocoding-api
- 天气预报：https://open-meteo.com/en/docs
- 空气质量：https://open-meteo.com/en/docs/air-quality-api
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from .cache import Cache

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

DEFAULT_TIMEOUT = 10  # 秒
GEOCODE_TTL = 24 * 60 * 60  # 城市坐标相对固定，缓存 24 小时
WEATHER_TTL = 10 * 60  # 天气数据默认缓存 10 分钟

# WMO 天气代码 -> 中文描述
WEATHER_CODES: dict[int, str] = {
    0: "晴",
    1: "大致晴朗",
    2: "局部多云",
    3: "阴",
    45: "有雾",
    48: "雾凇",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "大毛毛雨",
    56: "冻毛毛雨",
    57: "强冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "小阵雨",
    81: "阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "强阵雪",
    95: "雷暴",
    96: "雷暴伴小冰雹",
    99: "雷暴伴大冰雹",
}


class WeatherError(Exception):
    """天气查询相关错误的基类。"""


class CityNotFoundError(WeatherError):
    """未找到指定城市。"""


class WeatherAPIError(WeatherError):
    """天气服务请求或响应异常。"""


@dataclass
class Location:
    """地理编码结果。"""

    name: str
    latitude: float
    longitude: float
    country: str = ""
    admin1: str = ""
    timezone: str = ""

    @property
    def display_name(self) -> str:
        parts = [self.name]
        if self.admin1 and self.admin1 != self.name:
            parts.append(self.admin1)
        if self.country:
            parts.append(self.country)
        return " · ".join(parts)


@dataclass
class CurrentWeather:
    """当前实况。"""

    temperature: float
    apparent_temperature: float
    humidity: int
    weather_code: int
    wind_speed: float
    wind_direction: int
    is_day: bool
    observed_at: str = ""

    @property
    def description(self) -> str:
        return describe_weather(self.weather_code)

    @property
    def wind_direction_text(self) -> str:
        return wind_direction_to_text(self.wind_direction)


@dataclass
class DailyForecast:
    """单日预报。"""

    date: str
    weather_code: int
    temp_max: float
    temp_min: float
    precipitation_probability: int | None

    @property
    def description(self) -> str:
        return describe_weather(self.weather_code)


@dataclass
class HourlyForecast:
    """单小时预报。"""

    time: str
    temperature: float
    weather_code: int
    precipitation_probability: int | None

    @property
    def description(self) -> str:
        return describe_weather(self.weather_code)

    @property
    def hour_label(self) -> str:
        # "2026-12-20T14:00" -> "14:00"
        return self.time[11:16] if len(self.time) >= 16 else self.time


@dataclass
class AirQuality:
    """空气质量数据（基于 US AQI 标准）。"""

    us_aqi: int | None
    pm25: float | None
    pm10: float | None
    nitrogen_dioxide: float | None
    ozone: float | None

    @property
    def category(self) -> str:
        return aqi_category(self.us_aqi)


@dataclass
class WeatherReport:
    """完整天气报告：当前实况 + 逐日/逐小时预报 + 可选空气质量。"""

    location: Location
    current: CurrentWeather
    daily: list[DailyForecast] = field(default_factory=list)
    hourly: list[HourlyForecast] = field(default_factory=list)
    air_quality: AirQuality | None = None


def describe_weather(code: int) -> str:
    """把 WMO 天气代码转换为中文描述。"""
    return WEATHER_CODES.get(int(code), f"未知天气（代码 {code}）")


def wind_direction_to_text(degrees: float) -> str:
    """把风向角度转换为中文方位。"""
    directions = [
        "北风", "东北风", "东风", "东南风",
        "南风", "西南风", "西风", "西北风",
    ]
    index = round(degrees / 45) % 8
    return directions[index]


def aqi_category(aqi: int | float | None) -> str:
    """按 US EPA 标准把 AQI 数值映射为中文等级。"""
    if aqi is None:
        return "未知"
    aqi = float(aqi)
    if aqi <= 50:
        return "优"
    if aqi <= 100:
        return "中等"
    if aqi <= 150:
        return "敏感人群不健康"
    if aqi <= 200:
        return "不健康"
    if aqi <= 300:
        return "非常不健康"
    return "危险"


def _get_json(url: str, timeout: int = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """请求 URL 并解析 JSON，统一包装网络/解析异常。"""
    try:
        with urlopen(url, timeout=timeout) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            raw = response.read().decode(charset)
        data = json.loads(raw)
    except HTTPError as exc:
        raise WeatherAPIError(f"天气服务返回错误：HTTP {exc.code}") from exc
    except URLError as exc:
        raise WeatherAPIError(f"无法连接天气服务：{exc.reason}") from exc
    except (TimeoutError, json.JSONDecodeError) as exc:
        raise WeatherAPIError("天气服务响应超时或数据格式错误") from exc

    if not isinstance(data, dict):
        raise WeatherAPIError("天气服务返回了非预期的数据格式")
    return data


def _request_json(
    url: str,
    timeout: int = DEFAULT_TIMEOUT,
    cache: Cache | None = None,
    ttl: int | float | None = None,
) -> dict[str, Any]:
    """带可选 TTL 缓存的 JSON 请求。缓存键即完整 URL。"""
    if cache is not None and ttl:
        cached = cache.get(url, ttl)
        if isinstance(cached, dict):
            return cached

    data = _get_json(url, timeout)

    if cache is not None and ttl:
        cache.set(url, data, ttl)
    return data


def _population_key(item: dict[str, Any]) -> float:
    population = item.get("population")
    return float(population) if isinstance(population, (int, float)) else -1.0


def _search_candidates(
    name: str,
    timeout: int,
    cache: Cache | None = None,
) -> list[dict[str, Any]]:
    """调用地理编码接口，返回候选地点原始列表。"""
    query = urlencode(
        {"name": name, "count": 10, "language": "zh", "format": "json"}
    )
    url = f"{GEOCODING_URL}?{query}"
    data = _request_json(url, timeout, cache, GEOCODE_TTL)
    return data.get("results") or []


def geocode(
    city: str,
    timeout: int = DEFAULT_TIMEOUT,
    cache: Cache | None = None,
) -> Location:
    """通过城市名查询经纬度（Open-Meteo Geocoding API）。

    重名处理策略：

    1. 一次拉取多个候选，优先选择人口最多的地点；
    2. 中文查询常因不带"市"而只命中村镇（且无人口字段），
       若最佳候选缺少人口信息，则自动补"市"后缀重试一次，
       例如「佛山」->「佛山市」；
    3. 后缀重试无结果时保留原始候选。
    """
    city = city.strip()
    if not city:
        raise CityNotFoundError("城市名称不能为空")

    results = _search_candidates(city, timeout, cache)
    item = max(results, key=_population_key) if results else None

    needs_suffix_retry = item is not None and item.get("population") is None
    if needs_suffix_retry and not city.endswith(("市", "省", "区", "县", "州")):
        suffixed = _search_candidates(f"{city}市", timeout, cache)
        if suffixed:
            item = max(suffixed, key=_population_key)

    if item is None:
        raise CityNotFoundError(f"未找到城市：{city}")

    try:
        return Location(
            name=item["name"],
            latitude=float(item["latitude"]),
            longitude=float(item["longitude"]),
            country=item.get("country", ""),
            admin1=item.get("admin1", ""),
            timezone=item.get("timezone", ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise WeatherAPIError("地理编码响应缺少必要字段") from exc


def _parse_current(data: dict[str, Any]) -> CurrentWeather:
    current_data = data.get("current")
    if not current_data:
        raise WeatherAPIError("天气响应中缺少当前实况数据")

    try:
        return CurrentWeather(
            temperature=float(current_data["temperature_2m"]),
            apparent_temperature=float(current_data["apparent_temperature"]),
            humidity=int(current_data["relative_humidity_2m"]),
            weather_code=int(current_data["weather_code"]),
            wind_speed=float(current_data["wind_speed_10m"]),
            wind_direction=int(current_data["wind_direction_10m"]),
            is_day=bool(current_data.get("is_day", 1)),
            observed_at=current_data.get("time", ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise WeatherAPIError("当前天气数据字段缺失或格式错误") from exc


def _parse_daily(data: dict[str, Any]) -> list[DailyForecast]:
    daily_data = data.get("daily") or {}
    dates = daily_data.get("time") or []
    codes = daily_data.get("weather_code") or []
    highs = daily_data.get("temperature_2m_max") or []
    lows = daily_data.get("temperature_2m_min") or []
    precip = daily_data.get("precipitation_probability_max") or []

    daily: list[DailyForecast] = []
    for i, date in enumerate(dates):
        try:
            daily.append(
                DailyForecast(
                    date=date,
                    weather_code=int(codes[i]),
                    temp_max=float(highs[i]),
                    temp_min=float(lows[i]),
                    precipitation_probability=(
                        int(precip[i])
                        if i < len(precip) and precip[i] is not None
                        else None
                    ),
                )
            )
        except (IndexError, TypeError, ValueError):
            # 单日数据异常时跳过，不影响其他日期展示
            continue
    return daily


def _parse_hourly(
    data: dict[str, Any],
    observed_at: str,
    hours: int,
) -> list[HourlyForecast]:
    hourly_data = data.get("hourly") or {}
    times = hourly_data.get("time") or []
    temperatures = hourly_data.get("temperature_2m") or []
    codes = hourly_data.get("weather_code") or []
    precip = hourly_data.get("precipitation_probability") or []

    if not times:
        return []

    # 从当前观测时刻所在的小时开始截取；匹配不到则从第一个小时开始
    start_index = 0
    if observed_at:
        hour_prefix = observed_at[:13]  # "YYYY-MM-DDTHH"
        for i, timestamp in enumerate(times):
            if str(timestamp)[:13] == hour_prefix:
                start_index = i
                break

    result: list[HourlyForecast] = []
    end_index = min(start_index + max(1, hours), len(times))
    for i in range(start_index, end_index):
        try:
            result.append(
                HourlyForecast(
                    time=str(times[i]),
                    temperature=float(temperatures[i]),
                    weather_code=int(codes[i]),
                    precipitation_probability=(
                        int(precip[i])
                        if i < len(precip) and precip[i] is not None
                        else None
                    ),
                )
            )
        except (IndexError, TypeError, ValueError):
            continue
    return result


def get_weather(
    location: Location,
    forecast_days: int = 5,
    hourly: bool = False,
    hours: int = 24,
    timeout: int = DEFAULT_TIMEOUT,
    cache: Cache | None = None,
    ttl: int | float = WEATHER_TTL,
) -> WeatherReport:
    """查询指定位置的当前天气、逐日预报，可选逐小时预报。"""
    forecast_days = max(1, min(int(forecast_days), 16))
    hours = max(1, min(int(hours), 168))

    params: dict[str, Any] = {
        "latitude": location.latitude,
        "longitude": location.longitude,
        "current": (
            "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "is_day,weather_code,wind_speed_10m,wind_direction_10m"
        ),
        "daily": (
            "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max"
        ),
        "timezone": "auto",
        "forecast_days": forecast_days,
    }

    if hourly:
        params["hourly"] = (
            "temperature_2m,weather_code,precipitation_probability"
        )
        # 逐小时超过 24 小时时确保拉取足够天数
        if hours > 24:
            params["forecast_days"] = max(forecast_days, min(8, (hours // 24) + 1))

    url = f"{FORECAST_URL}?{urlencode(params)}"
    data = _request_json(url, timeout, cache, ttl)

    current = _parse_current(data)
    daily = _parse_daily(data)
    hourly_forecast = _parse_hourly(data, current.observed_at, hours) if hourly else []

    return WeatherReport(
        location=location,
        current=current,
        daily=daily,
        hourly=hourly_forecast,
    )


def get_air_quality(
    location: Location,
    timeout: int = DEFAULT_TIMEOUT,
    cache: Cache | None = None,
    ttl: int | float = WEATHER_TTL,
) -> AirQuality:
    """查询指定位置的空气质量（US AQI 及主要污染物浓度）。"""
    params = {
        "latitude": location.latitude,
        "longitude": location.longitude,
        "current": (
            "us_aqi,pm2_5,pm10,nitrogen_dioxide,ozone"
        ),
        "timezone": "auto",
    }
    url = f"{AIR_QUALITY_URL}?{urlencode(params)}"
    data = _request_json(url, timeout, cache, ttl)

    current_data = data.get("current")
    if not current_data:
        raise WeatherAPIError("空气质量响应中缺少 current 数据")

    def _optional_float(key: str) -> float | None:
        value = current_data.get(key)
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    aqi_value = current_data.get("us_aqi")
    try:
        us_aqi = int(aqi_value) if aqi_value is not None else None
    except (TypeError, ValueError):
        us_aqi = None

    return AirQuality(
        us_aqi=us_aqi,
        pm25=_optional_float("pm2_5"),
        pm10=_optional_float("pm10"),
        nitrogen_dioxide=_optional_float("nitrogen_dioxide"),
        ozone=_optional_float("ozone"),
    )
