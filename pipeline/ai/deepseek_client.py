"""LLM 最小客户端：chat 调用 + 宽容 JSON 解析。

供 meme_generator 与 insight_extractor 共用。
出网走 OUTBOUND_PROXY（本机代理），未设置则直连。

供应商可换：只要是 OpenAI 兼容接口，改 .env 三行即可（代码不用动）——
  DeepSeek  BASE_URL=https://api.deepseek.com/v1        MODEL=deepseek-chat
  智谱      BASE_URL=https://open.bigmodel.cn/api/paas/v4 MODEL=glm-4.7-flash（免费）
  通义      BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1  MODEL=qwen-turbo
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()


class FatalLLMError(RuntimeError):
    """重试也没用的错误（欠费、Key 失效）——调用方应当立刻停机而不是继续空跑。"""


class _RateLimited(RuntimeError):
    """429：并发/频率超限，退避后重试。"""


class DeepSeekClient:
    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 120.0,
    ) -> None:
        self.api_key = api_key or os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
        raw_base = (
            base_url
            or os.getenv("LLM_BASE_URL")
            or os.getenv("DEEPSEEK_BASE_URL")
            or "https://api.deepseek.com"
        ).rstrip("/")
        # base_url 可带版本号（智谱是 /v4，通义是 /v1）；不带则按 DeepSeek 习惯补 /v1
        self.base_url = raw_base if re.search(r"/v\d+$", raw_base) else f"{raw_base}/v1"
        self.model = model or os.getenv("LLM_MODEL") or os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"
        self.timeout = timeout
        self.proxy = os.getenv("OUTBOUND_PROXY") or None
        # 免费/轻量模型（如 glm-*-flash）默认带思考模式，对本项目只是拖慢不提质
        self.no_thinking = (os.getenv("LLM_NO_THINKING") or "1") == "1"
        self.max_retries = int(os.getenv("LLM_MAX_RETRIES") or 5)
        self.retry_base_delay = float(os.getenv("LLM_RETRY_BASE_DELAY") or 3)

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def chat(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.7,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> tuple[str, dict[str, Any]]:
        """返回 (文本, usage)。model 可临时覆盖（如重要环节用更强的模型）。"""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": model or self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        # 观点提取是"照着转写抄要点"，不需要模型先长篇思考——思考模式会让
        # 单次调用慢好几倍（实测 12000 字的块直接超时），关掉又快又省。
        if self.no_thinking:
            body["thinking"] = {"type": "disabled"}

        retries = self.max_retries if max_retries is None else max_retries
        call_timeout = self.timeout if timeout is None else timeout
        last_err: Optional[Exception] = None
        for attempt in range(retries):
            try:
                with httpx.Client(timeout=call_timeout, proxy=self.proxy) as client:
                    resp = client.post(url, headers=headers, json=body)
                # 欠费/鉴权失败重试多少次都没用，直接抛致命错误让调用方立刻停机，
                # 别再干耗算力空跑（曾经因此白跑了近 6 小时）
                if resp.status_code in (401, 402, 403):
                    raise FatalLLMError(
                        f"{resp.status_code} {resp.reason_phrase}："
                        f"{'账户欠费，请充值' if resp.status_code == 402 else 'API Key 无效或无权限'}"
                    )
                # 免费额度的并发限制很紧，429 属于常态，退避后重试即可
                if resp.status_code == 429:
                    raise _RateLimited()
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"], (data.get("usage") or {})
            except FatalLLMError:
                raise
            except (_RateLimited, httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = exc
                if attempt < retries - 1:
                    time.sleep(self.retry_base_delay * (2**attempt))
        raise last_err or RuntimeError("LLM 调用失败")


def parse_json_lenient(text: str) -> Any:
    """宽容解析模型输出：剥 ```json 包裹，失败回退提取首个 JSON 数组/对象。"""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        for pattern in (r"\[.*\]", r"\{.*\}"):
            m = re.search(pattern, text, re.S)
            if m:
                try:
                    return json.loads(m.group(0))
                except json.JSONDecodeError:
                    continue
    return None
