"""SMM provayder (Perfect Panel / standart SMM API) bilan ishlash."""
from __future__ import annotations

import time

import httpx


class SMMError(Exception):
    pass


class SMMClient:
    def __init__(self, api_url: str, api_key: str):
        self.api_url = api_url
        self.api_key = api_key
        self._cache = None  # (timestamp, services)

    async def _call(self, **data) -> object:
        payload = {"key": self.api_key}
        payload.update(data)
        try:
            async with httpx.AsyncClient(timeout=35.0, follow_redirects=True) as client:
                r = await client.post(
                    self.api_url, data=payload,
                    headers={"User-Agent": "BoostTube/1.0"},
                )
            parsed = r.json()
        except Exception as e:  # noqa: BLE001
            raise SMMError(f"Provayder bilan aloqa xatosi ({type(e).__name__})") from None
        if isinstance(parsed, dict) and parsed.get("error"):
            raise SMMError(str(parsed["error"]))
        return parsed

    async def balance(self) -> dict:
        d = await self._call(action="balance")
        if not isinstance(d, dict):
            raise SMMError("Balans olinmadi")
        return {"balance": d.get("balance", "?"), "currency": d.get("currency", "")}

    async def services(self) -> list:
        now = time.time()
        if self._cache and now - self._cache[0] < 600:
            return self._cache[1]
        d = await self._call(action="services")
        if not isinstance(d, list):
            raise SMMError("Xizmatlar ro'yxati olinmadi")
        self._cache = (now, d)
        return d

    async def add_order(self, service, link: str, quantity: int) -> int:
        d = await self._call(action="add", service=str(service), link=link, quantity=int(quantity))
        if not isinstance(d, dict) or "order" not in d:
            raise SMMError("Buyurtma qabul qilinmadi")
        return int(d["order"])

    async def order_status(self, order_id) -> dict:
        d = await self._call(action="status", order=str(order_id))
        if not isinstance(d, dict):
            raise SMMError("Holat olinmadi")
        return d
