"""Optional DeepSeek JSON generation. No database access or business answers."""
import asyncio
import json
from pathlib import Path

import httpx

CONFIG = Path(__file__).with_name(".env")
MODEL = "deepseek-v4-flash"
METRICS = ("pile_count", "normal_pile_count", "grid_with_pile_count", "grid_count",
           "energy_kwh", "load_ratio", "capacity_kw", "charge_load", "station_cnt")


def settings():
    # Read on demand so saving .env never requires a server restart.
    values = {}
    try:
        for line in CONFIG.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL"):
                values[name.strip()] = value.strip().strip("\"'")
    except (OSError, UnicodeError):
        return "", MODEL
    model = values.get("DEEPSEEK_MODEL") or MODEL
    key = values.get("DEEPSEEK_API_KEY", "")
    if model not in (MODEL, "deepseek-v4-pro") or not key.isascii() or any(c.isspace() for c in key):
        return "", MODEL
    return key, model


async def request_json(question, prompt, max_tokens):
    key, model = settings()
    if not key:
        return None, "未配置 DeepSeek"
    if key in question or "sk-" in question or len(question) > 500:
        return None, "未向模型发送该问题"
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(timeout=5, trust_env=False) as client:
            res = await client.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={"model": model, "thinking": {"type": "disabled"},
                      "response_format": {"type": "json_object"}, "max_tokens": max_tokens,
                      "messages": [{"role": "system", "content": prompt},
                                   {"role": "user", "content": question}]})
            res.raise_for_status()
            parsed = json.loads(res.json()["choices"][0]["message"]["content"])
            return parsed, model
    except (httpx.HTTPError, TimeoutError, ValueError, IndexError, KeyError, TypeError):
        return None, "DeepSeek 暂不可用，请检查密钥、余额或网络"


async def classify(question):
    prompt = ("只识别上海充电数据问题中的单一指标。输出 JSON 对象，仅包含 metric 一个字段，"
              "值只能是 " + ", ".join(METRICS) +
              "。不确定、无关、复合问题、需要其他指标或计算时返回 null。严禁输出答案、数字、SQL。")
    parsed, source = await request_json(question, prompt, 80)
    if isinstance(parsed, dict) and set(parsed) == {"metric"} and parsed["metric"] in METRICS:
        return parsed["metric"], source
    return None, source if parsed is None else "模型未识别出支持的指标"
