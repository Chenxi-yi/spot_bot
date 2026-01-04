from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx
from urllib.parse import urlencode
from datetime import datetime, timezone
import httpx

@dataclass(frozen=True)
class OkxPrivateConfig:
    mode: str  # "demo" or "live"
    api_key: str
    api_secret: str
    passphrase: str
    timeout_sec: int = 10

    @property
    def base_url(self) -> str:
        # OKX demo/live 都用同域名，demo 主要靠 header 里 x-simulated-trading
        return "https://www.okx.com"

    @property
    def simulated(self) -> bool:
        return self.mode.strip().lower() == "demo"


class OkxPrivateClient:
    """
    OKX Private REST client (read-only for now).
    Implements signature:
      sign = Base64(HMAC_SHA256(secret, timestamp + method + request_path + body))
    Uses headers:
      OK-ACCESS-KEY
      OK-ACCESS-SIGN
      OK-ACCESS-TIMESTAMP
      OK-ACCESS-PASSPHRASE
      x-simulated-trading: 1 (for demo)
    """

    def __init__(self, cfg: OkxPrivateConfig) -> None:
        self.cfg = cfg
        self._client = httpx.Client(base_url=cfg.base_url, timeout=cfg.timeout_sec)


    def close(self) -> None:
        self._client.close()

    def _utc_timestamp(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def _sign(self, timestamp: str, method: str, request_path: str, body: str) -> str:
        msg = f"{timestamp}{method}{request_path}{body}".encode("utf-8")
        secret = self.cfg.api_secret.encode("utf-8")
        mac = hmac.new(secret, msg, hashlib.sha256).digest()
        return base64.b64encode(mac).decode("utf-8")

    def _headers(self, method: str, request_path: str, body: str) -> Dict[str, str]:
        ts = self._utc_timestamp()
        sign = self._sign(ts, method, request_path, body)
        h = {
            "OK-ACCESS-KEY": self.cfg.api_key,
            "OK-ACCESS-SIGN": sign,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": self.cfg.passphrase,
            "Content-Type": "application/json",
        }
        if self.cfg.simulated:
            h["x-simulated-trading"] = "1"
        return h

    def _request(
            self,
            method: str,
            path: str,
            params: dict | None = None,
            json_body: dict | None = None,
    ) -> dict:
        method = method.upper()

        # body: OKX签名要求：GET/DELETE 通常用空字符串；POST才用json字符串
        if json_body is None or method in ("GET", "DELETE"):
            body = ""
        else:
            body = json.dumps(json_body, separators=(",", ":"))

        # ✅ signature request_path must include query string
        request_path = path
        if params:
            request_path = f"{path}?{urlencode(params)}"

        headers = self._headers(method, request_path, body)

        try:
            r = self._client.request(
                method=method,
                url=path,  # ✅关键：明确给 url
                params=params,
                content=body if body else None,
                headers=headers,
            )
            r.raise_for_status()
        except httpx.HTTPStatusError as e:
            # ✅ 打印OKX返回的详细错误（不含密钥）
            print("HTTP ERROR:", e.response.status_code, e.response.text)
            raise

        data = r.json()
        # OKX v5: code == "0" means success
        if str(data.get("code")) != "0":
            raise RuntimeError(f"OKX API error: code={data.get('code')} msg={data.get('msg')}")

        return data

    # -------- Read-only endpoints --------

    def get_balances(self) -> Dict[str, Any]:
        # Account balance (trading account)
        return self._request("GET", "/api/v5/account/balance")

    def get_positions(self) -> Dict[str, Any]:
        # Positions (mostly derivatives; for spot usually empty)
        return self._request("GET", "/api/v5/account/positions")

    def get_open_orders(self, inst_type: str = "SPOT") -> Dict[str, Any]:
        return self._request("GET", "/api/v5/trade/orders-pending", params={"instType": inst_type})
