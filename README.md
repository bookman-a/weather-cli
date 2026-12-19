# weather-cli 🌤️

[![CI](https://github.com/bookman-a/weather-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/bookman-a/weather-cli/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/)

一个用 Python 编写的命令行天气查询工具，数据来自免费的
[Open-Meteo](https://open-meteo.com/) 接口，**无需注册、无需 API Key**，
运行时仅使用 Python 标准库。

## 功能

- 按城市名查询（自动地理编码，支持中文城市名与重名纠偏）
- 当前温度、体感温度、湿度、风向风速、昼夜状态
- 未来 1–16 天逐日预报（高低温、天气、降水概率）
- **逐小时预报**（`--hourly`，可指定小时数）
- **空气质量查询**（`--aqi`，US AQI、PM2.5、PM10、NO₂、O₃）
- **多城市批量查询**，一条命令同时查询多个城市
- **本地 TTL 缓存**，减少重复请求（可关闭 / 清空 / 自定义有效期）
- JSON 输出，方便脚本与其他工具集成
- 清晰的错误提示与退出码，附带完整单元测试与 GitHub Actions CI

## 安装

需要 Python 3.9+。

```bash
git clone https://github.com/bookman-a/weather-cli.git
cd weather-cli

# 可选：创建虚拟环境
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 以可编辑模式安装，获得 weather 命令
pip install -e .
```

也可以不安装，直接用模块方式运行：

```bash
python -m weather_cli 北京
```

## 使用示例

```bash
# 查询单个城市（默认 5 天逐日预报）
weather 佛山

# 多城市同时查询
weather 北京 上海 广州

# 逐小时预报（默认未来 24 小时，可指定时长）
weather 深圳 --hourly --hours 12

# 空气质量
weather 杭州 --aqi

# 组合使用：7 天预报 + 48 小时逐小时 + AQI
weather 成都 --days 7 --hourly --hours 48 --aqi

# 输出 JSON（单城市为对象，多城市/部分失败时为 results + errors 信封）
weather 北京 上海 --json

# 缓存控制
weather 北京 --no-cache          # 本次跳过缓存
weather 北京 --cache-ttl 1800   # 天气缓存 30 分钟
weather --clear-cache           # 清空本地缓存

# 自定义超时
weather 武汉 --timeout 15
```

### 缓存说明

- 天气与空气质量默认缓存 **10 分钟**，城市地理编码（坐标）缓存 **24 小时**。
- 缓存文件默认位于 `~/.cache/weather-cli/cache.json`。
- 可通过环境变量 `WEATHER_CLI_CACHE_FILE` 自定义缓存文件路径。

### JSON 输出结构

单城市：

```json
{
  "location": { "name": "佛山", "latitude": 23.03, "longitude": 113.13 },
  "current": { "temperature": 7.6, "humidity": 72, "description": "阴" },
  "daily": [],
  "hourly": [],
  "air_quality": { "us_aqi": 42, "category": "优", "pm25": 18.2 }
}
```

多城市或存在失败时：

```json
{
  "results": [ { "...": "每个成功城市的报告" } ],
  "errors": [ { "city": "不存在的城市", "error": "未找到城市：..." } ]
}
```

## 退出码

| 退出码 | 含义 |
| --- | --- |
| 0 | 全部城市查询成功 |
| 1 | 网络或服务异常 |
| 2 | 存在未找到的城市 / 参数错误 |

多城市查询时，单个城市失败不会中断其他城市；最终退出码取最严重的错误类型。

## 项目结构

```
weather-cli/
├── weather_cli/
│   ├── __init__.py
│   ├── __main__.py      # python -m weather_cli 入口
│   ├── api.py           # 地理编码、天气、空气质量接口与数据模型
│   ├── cache.py         # JSON 文件 TTL 缓存
│   └── cli.py           # 参数解析、文本/JSON 渲染、多城市编排
├── tests/
│   └── test_weather.py  # 单元测试（mock 网络请求）
├── .github/workflows/
│   ├── ci.yml           # Python 3.9–3.12 矩阵测试
│   └── release.yml      # 打标签自动构建并发布 PyPI
├── pyproject.toml
├── requirements-dev.txt
├── LICENSE
└── README.md
```

## 运行测试

```bash
pip install -e ".[dev]"
pytest -v
```

## 发布到 PyPI

仓库内置 `.github/workflows/release.yml`，推送 `v*` 标签时自动构建并通过
[PyPI Trusted Publishing（OIDC）](https://docs.pypi.org/trusted-publishers/) 发布，
无需在 GitHub 配置 PyPI Token。

首次发布前需要一次性配置：

1. 在 PyPI 创建项目（或在账号的 **Publishing** 中添加 pending publisher）：
   - Owner：`bookman-a`
   - Repository：`weather-cli`
   - Workflow：`release.yml`
   - Environment：`pypi`
2. 本地更新版本号（`pyproject.toml` 与 `weather_cli/__init__.py`），提交后打标签：

   ```bash
   git tag v0.2.0
   git push origin v0.2.0
   ```

3. 在 GitHub Actions 的 **Release** 工作流中查看发布结果。

> 也可以在本地手动构建：`pip install -e ".[dev]" && python -m build`，
> 产物位于 `dist/`。

## 接口说明

均为免费、无需鉴权的 GET 接口：

- 地理编码：`https://geocoding-api.open-meteo.com/v1/search`
- 天气预报：`https://api.open-meteo.com/v1/forecast`
- 空气质量：`https://air-quality-api.open-meteo.com/v1/air-quality`

## License

MIT
