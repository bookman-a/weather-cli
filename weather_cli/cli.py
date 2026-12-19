"""weather-cli 命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import __version__
from .api import (
    AirQuality,
    CityNotFoundError,
    WeatherError,
    WeatherReport,
    geocode,
    get_air_quality,
    get_weather,
)
from .cache import Cache

DIVIDER = "=" * 64


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="weather",
        description="查询一个或多个城市的天气、逐小时预报与空气质量"
                    "（数据来源：Open-Meteo，无需 API Key）。",
    )
    parser.add_argument(
        "cities",
        nargs="*",
        metavar="city",
        help="要查询的城市名称，可同时传多个，例如：weather 北京 上海 广州",
    )
    parser.add_argument(
        "-d", "--days",
        type=int,
        default=5,
        help="逐日预报天数（1-16，默认 5 天）",
    )
    parser.add_argument(
        "--hourly",
        action="store_true",
        help="显示逐小时预报",
    )
    parser.add_argument(
        "--hours",
        type=int,
        default=24,
        help="逐小时预报的小时数（1-168，默认 24）",
    )
    parser.add_argument(
        "--aqi",
        action="store_true",
        help="同时查询空气质量（US AQI 与主要污染物）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="以 JSON 格式输出结果，便于脚本处理",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="禁用本地缓存，强制请求最新数据",
    )
    parser.add_argument(
        "--cache-ttl",
        type=int,
        default=600,
        help="天气/空气质量缓存秒数（默认 600 秒；城市坐标固定缓存 24 小时）",
    )
    parser.add_argument(
        "--clear-cache",
        action="store_true",
        help="清空本地缓存后继续查询（可与其他参数组合）",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="网络请求超时时间（秒，默认 10）",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"weather-cli {__version__}",
    )
    return parser


def _format_aqi(aqi: AirQuality) -> str:
    parts = [f"🍃 空气质量：AQI {aqi.us_aqi if aqi.us_aqi is not None else '—'}"
             f"（{aqi.category}）"]
    pollutants = []
    if aqi.pm25 is not None:
        pollutants.append(f"PM2.5 {aqi.pm25:.1f}")
    if aqi.pm10 is not None:
        pollutants.append(f"PM10 {aqi.pm10:.1f}")
    if aqi.nitrogen_dioxide is not None:
        pollutants.append(f"NO₂ {aqi.nitrogen_dioxide:.1f}")
    if aqi.ozone is not None:
        pollutants.append(f"O₃ {aqi.ozone:.1f}")
    if pollutants:
        parts.append("   污染物（μg/m³）：" + "，".join(pollutants))
    return "\n".join(parts)


def render_text(report: WeatherReport) -> str:
    """把单个城市的天气报告渲染为易读文本。"""
    cur = report.current
    lines = [
        f"📍 {report.location.display_name}",
        f"🕒 观测时间：{cur.observed_at or '未知'}",
        "",
        f"{'☀️' if cur.is_day else '🌙'} 当前天气：{cur.description}",
        f"🌡️ 温度：{cur.temperature:.1f}°C（体感 {cur.apparent_temperature:.1f}°C）",
        f"💧 相对湿度：{cur.humidity}%",
        f"🌬️ 风：{cur.wind_direction_text} {cur.wind_speed:.1f} km/h",
    ]

    if report.air_quality is not None:
        lines.append(_format_aqi(report.air_quality))

    if report.hourly:
        lines.extend(["", f"🕒 未来 {len(report.hourly)} 小时预报："])
        lines.append(f"  {'时间':<8}{'天气':<12}{'温度':>7}{'降水概率':>10}")
        for hour in report.hourly:
            precip = (
                f"{hour.precipitation_probability}%"
                if hour.precipitation_probability is not None
                else "—"
            )
            lines.append(
                f"  {hour.hour_label:<8}{hour.description:<12}"
                f"{hour.temperature:>6.1f}°{precip:>9}"
            )

    if report.daily:
        lines.extend(["", "📅 逐日预报："])
        lines.append(f"  {'日期':<12}{'天气':<10}{'最低':>6}{'最高':>6}{'降水概率':>10}")
        for day in report.daily:
            precip = (
                f"{day.precipitation_probability}%"
                if day.precipitation_probability is not None
                else "—"
            )
            lines.append(
                f"  {day.date:<12}{day.description:<10}"
                f"{day.temp_min:>5.1f}°{day.temp_max:>5.1f}°{precip:>9}"
            )

    return "\n".join(lines)


def report_to_dict(report: WeatherReport) -> dict:
    """把天气报告转换为可 JSON 序列化的字典。"""
    payload = {
        "location": {
            "name": report.location.name,
            "display_name": report.location.display_name,
            "latitude": report.location.latitude,
            "longitude": report.location.longitude,
            "timezone": report.location.timezone,
        },
        "current": {
            "time": report.current.observed_at,
            "description": report.current.description,
            "temperature": report.current.temperature,
            "apparent_temperature": report.current.apparent_temperature,
            "humidity": report.current.humidity,
            "wind_direction": report.current.wind_direction_text,
            "wind_speed": report.current.wind_speed,
            "is_day": report.current.is_day,
        },
        "daily": [
            {
                "date": day.date,
                "description": day.description,
                "temp_min": day.temp_min,
                "temp_max": day.temp_max,
                "precipitation_probability": day.precipitation_probability,
            }
            for day in report.daily
        ],
    }

    if report.hourly:
        payload["hourly"] = [
            {
                "time": hour.time,
                "description": hour.description,
                "temperature": hour.temperature,
                "precipitation_probability": hour.precipitation_probability,
            }
            for hour in report.hourly
        ]

    if report.air_quality is not None:
        aqi = report.air_quality
        payload["air_quality"] = {
            "us_aqi": aqi.us_aqi,
            "category": aqi.category,
            "pm25": aqi.pm25,
            "pm10": aqi.pm10,
            "nitrogen_dioxide": aqi.nitrogen_dioxide,
            "ozone": aqi.ozone,
        }

    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.cities and not args.clear_cache:
        parser.error("请至少提供一个城市名称，或使用 --clear-cache 清空缓存")

    cache = None if args.no_cache else Cache()
    if args.clear_cache:
        if cache is not None:
            cache.clear()
            print("🗑️  本地缓存已清空。")
        if not args.cities:
            return 0

    reports: list[WeatherReport] = []
    errors: list[dict[str, str]] = []
    has_not_found = False

    for city in args.cities:
        try:
            location = geocode(city, timeout=args.timeout, cache=cache)
            report = get_weather(
                location,
                forecast_days=args.days,
                hourly=args.hourly,
                hours=args.hours,
                timeout=args.timeout,
                cache=cache,
                ttl=args.cache_ttl,
            )

            if args.aqi:
                try:
                    report.air_quality = get_air_quality(
                        location,
                        timeout=args.timeout,
                        cache=cache,
                        ttl=args.cache_ttl,
                    )
                except WeatherError as exc:
                    # 空气质量是附加信息，失败不影响天气主结果
                    print(f"⚠️ {location.name} 空气质量查询失败：{exc}",
                          file=sys.stderr)

            reports.append(report)
        except CityNotFoundError as exc:
            has_not_found = True
            errors.append({"city": city, "error": str(exc)})
            print(f"❌ {exc}", file=sys.stderr)
        except WeatherError as exc:
            errors.append({"city": city, "error": str(exc)})
            print(f"⚠️ 查询 {city} 失败：{exc}", file=sys.stderr)

    if args.as_json:
        if len(args.cities) == 1 and reports and not errors:
            output = report_to_dict(reports[0])
        else:
            output = {
                "results": [report_to_dict(r) for r in reports],
                "errors": errors,
            }
        print(json.dumps(output, ensure_ascii=False, indent=2))
    elif reports:
        blocks = [render_text(report) for report in reports]
        print(f"\n\n{DIVIDER}\n\n".join(blocks))

    if not reports:
        return 2 if has_not_found else 1
    # 部分城市失败：城市未找到返回 2，其余异常返回 1；全部成功返回 0
    if errors:
        return 2 if has_not_found else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
