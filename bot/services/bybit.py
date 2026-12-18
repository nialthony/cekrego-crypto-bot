# bot/services/bybit.py
"""Bybit v5 REST client (async, aiohttp).

Auth: HMAC-SHA256, headers X-BAPI-API-KEY / X-BAPI-SIGN / X-BAPI-TIMESTAMP /
X-BAPI-RECV-WINDOW / X-BAPI-SIGN-TYPE: 2.
Sign string (POST) = timestamp + api_key + recv_window + json_payload
Sign string (GET)  = timestamp + api_key + recv_window + query_string

Docs: https://bybit-exchange.github.io/docs/v5/intro
Mainnet: https://api.bybit.com   Testnet: https://api-testnet.bybit.com
"""
import asyncio
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import aiohttp

from bot.services.dns_over_tls import make_resolver

logger = logging.getLogger(__name__)

MAINNET = "https://api.bybit.com"
TESTNET = "https://api-testnet.bybit.com"
RECV_WINDOW = "5000"


class BybitError(Exception):
    """Raised when the API answers with retCode != 0 or transport fails."""


class BybitClient:
    def __init__(
        self,
        api_key: str,
        secret_key: str,
        testnet: bool = True,
        session: Optional[aiohttp.ClientSession] = None,
        timeout: float = 15.0,
        dot_dns_host: str = "",
    ):
        self.api_key = (api_key or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.base_url = TESTNET if testnet else MAINNET
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._lock = asyncio.Lock()
        # Opsional: resolve via DNS-over-TLS (mis. dot.tiar.app) —
        # aktif kalau DOT_DNS_HOST diisi di env.
        self._dot_resolver = make_resolver(dot_dns_host or "")

    # ------------------------------------------------------------------ auth
    def _sign(self, timestamp: str, payload: str) -> str:
        param_str = timestamp + self.api_key + RECV_WINDOW + payload
        return hmac.new(
            self.secret_key.encode("utf-8"), param_str.encode("utf-8"), hashlib.sha256
        ).hexdigest()

    def _headers(self, timestamp: str, payload: str) -> Dict[str, str]:
        return {
            "X-BAPI-API-KEY": self.api_key,
            "X-BAPI-SIGN": self._sign(timestamp, payload),
            "X-BAPI-TIMESTAMP": timestamp,
            "X-BAPI-RECV-WINDOW": RECV_WINDOW,
            "X-BAPI-SIGN-TYPE": "2",
            "Content-Type": "application/json",
        }

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector_kwargs: Dict[str, Any] = {}
            if self._dot_resolver:
                connector_kwargs["resolver"] = self._dot_resolver
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                connector=aiohttp.TCPConnector(**connector_kwargs),
            )
        return self._session

    async def _request(
        self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None, signed: bool = False,
    ) -> Dict[str, Any]:
        url = self.base_url + path
        query = ""
        if params:
            query = urlencode({k: v for k, v in params.items() if v is not None})
            if method == "GET":
                url += "?" + query
        payload = json.dumps(body, separators=(",", ":"), sort_keys=True) if body else ""
        headers: Dict[str, str] = {}
        if signed:
            if not self.api_key or not self.secret_key:
                raise BybitError("BYBIT_API_KEY / BYBIT_SECRET_KEY belum diisi di .env")
            ts = str(int(time.time() * 1000))
            headers = self._headers(ts, payload if body else query)

        session = await self._ensure_session()
        async with self._lock:
            async with session.request(
                method, url, headers=headers,
                data=payload if body else None,
            ) as resp:
                text = await resp.text()
                if resp.status != 200:
                    raise BybitError(f"HTTP {resp.status}: {text[:200]}")
                data = json.loads(text)
        if data.get("retCode") not in (0, None):
            raise BybitError(f"retCode={data.get('retCode')} retMsg={data.get('retMsg')}")
        return data.get("result", {})

    # --------------------------------------------------------------- market
    async def get_klines(
        self, symbol: str, interval: str = "5", limit: int = 200,
        start: Optional[int] = None, end: Optional[int] = None,
    ) -> List[Tuple[int, float, float, float, float]]:
        """Return candles oldest-first: [(start_ms, open, high, low, close), ...]"""
        res = await self._request("GET", "/v5/market/kline", params={
            "category": "linear", "symbol": symbol, "interval": interval,
            "limit": limit, "start": start, "end": end,
        })
        rows = res.get("list", [])
        out = []
        for r in rows:
            out.append((int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])))
        out.reverse()  # API returns newest-first
        return out

    async def get_tickers(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/v5/market/tickers", params={
            "category": "linear", "symbol": symbol,
        })
        return res.get("list", [])

    async def get_instruments(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/v5/market/instruments-info", params={
            "category": "linear", "symbol": symbol, "limit": 100,
        })
        return res.get("list", [])

    # ---------------------------------------------------------------- trade
    async def place_order(
        self, symbol: str, side: str, qty: str,
        order_type: str = "Market", price: str = "",
        take_profit: str = "", stop_loss: str = "",
        order_link_id: str = "", reduce_only: bool = False,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "category": "linear", "symbol": symbol, "side": side,
            "orderType": order_type, "qty": str(qty), "positionIdx": 0,
            "timeInForce": "GTC" if order_type == "Limit" else "IOC",
        }
        if order_type == "Limit":
            body["price"] = str(price)
        if take_profit:
            body["takeProfit"] = str(take_profit)
        if stop_loss:
            body["stopLoss"] = str(stop_loss)
        if order_link_id:
            body["orderLinkId"] = order_link_id
        if reduce_only:
            body["reduceOnly"] = True
        return await self._request(
            "POST", "/v5/order/create", body=body, signed=True
        )

    async def cancel_all(self, symbol: str) -> Dict[str, Any]:
        return await self._request("POST", "/v5/order/cancel-all",
                                  body={"category": "linear", "symbol": symbol},
                                  signed=True)

    async def get_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/v5/position/list", params={
            "category": "linear", "symbol": symbol,
        }, signed=True)
        return res.get("list", [])

    async def get_wallet_balance(self, coin: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/v5/account/wallet-balance", params={
            "accountType": "UNIFIED", "coin": coin,
        }, signed=True)
        return res.get("list", [])

    async def set_leverage(self, symbol: str, leverage: int) -> Dict[str, Any]:
        return await self._request(
            "POST", "/v5/position/set-leverage",
            body={"category": "linear", "symbol": symbol,
                  "buyLeverage": str(leverage), "sellLeverage": str(leverage)},
            signed=True,
        )

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
