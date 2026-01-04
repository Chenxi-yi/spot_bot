from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx


@dataclass(frozen=True)
class OkxConfig:
    base_url: str = "https://www.okx.com"
    timeout_sec: int = 10


class OkxPublicClient:
    """
    OKX Public REST client (read-only).
    Docs endpoint family: /api/v5/market/*
    """

    def __init__(self, cfg: OkxConfig) -> None:
        self.cfg = cfg
        self._client = httpx.Client(base_url=cfg.base_url, timeout=cfg.timeout_sec)

    def close(self) -> None:
        self._client.close()

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        r = self._client.get(path, params=params)
        r.raise_for_status()
        data = r.json()
        # OKX standard response: {"code":"0","msg":"","data":[...]}
        if str(data.get("code")) != "0":
            raise RuntimeError(f"OKX API error: code={data.get('code')} msg={data.get('msg')}")
        return data

    def get_ticker(self, inst_id: str) -> Dict[str, Any]:
        """
        Latest ticker for a symbol, includes last price.
        """
        data = self._get("/api/v5/market/ticker", params={"instId": inst_id})
        return data["data"][0]

    def get_candles(self, inst_id: str, bar: str, limit: int = 2) -> List[List[str]]:
        """
        Candles: returns list of [ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]
        ts in ms string
        """
        data = self._get("/api/v5/market/candles", params={"instId": inst_id, "bar": bar, "limit": str(limit)})
        return data["data"]
