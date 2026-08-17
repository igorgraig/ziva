"""
Cliente HTTP para a API da TPL (Platinum Log OMS), versão para rodar em
GitHub Actions (sem cache de auth em arquivo -- cada execução é isolada).

Documentação: https://oms.tpl.com.br/doc/read
Base URL: https://oms.tpl.com.br/api

Observação sobre o método HTTP: a visão geral da doc diz "todos os
métodos usam POST"; usamos POST por padrão (configurável via
TPL_HTTP_METHOD, ver .env.example / secrets do workflow).
"""

import json
import os
import time

import requests

BASE_URL = "https://oms.tpl.com.br/api"
DEFAULT_HTTP_METHOD = "POST"


class TPLAPIError(Exception):
    def __init__(self, endpoint, code, message, payload=None):
        self.endpoint = endpoint
        self.code = code
        self.message = message
        self.payload = payload
        super().__init__(f"[{endpoint}] code={code} message={message}")


class TPLClient:
    def __init__(self, apikey: str, token: str, email: str,
                 base_url: str = BASE_URL, http_method: str = DEFAULT_HTTP_METHOD,
                 session: requests.Session = None):
        self.apikey = apikey
        self.token = token
        self.email = email
        self.base_url = base_url.rstrip("/")
        self.http_method = http_method
        self.session = session or requests.Session()
        self._auth_key = None

    def _call(self, path: str, body: dict, retries: int = 2, backoff: float = 1.5):
        url = f"{self.base_url}/{path}"
        last_exc = None
        for attempt in range(retries + 1):
            try:
                resp = self.session.request(
                    self.http_method, url, json=body, timeout=30,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                )
                return resp.json()
            except (requests.RequestException, json.JSONDecodeError) as exc:
                last_exc = exc
                if attempt < retries:
                    time.sleep(backoff * (attempt + 1))
                    continue
                raise
        raise last_exc  # pragma: no cover

    def authenticate(self) -> str:
        if self._auth_key:
            return self._auth_key
        data = self._call("get/auth", {
            "apikey": self.apikey,
            "token": self.token,
            "email": self.email,
        })
        if "auth" not in data:
            raise TPLAPIError("get/auth", data.get("code"),
                               data.get("message", "erro desconhecido em get/auth"), data)
        self._auth_key = data["auth"]
        return self._auth_key

    def _authed_call(self, path: str, body: dict):
        body = dict(body)
        body["auth"] = self.authenticate()
        data = self._call(path, body)
        code = data.get("code")
        if code is not None and code not in (200,):
            raise TPLAPIError(path, code, data.get("message", ""), data)
        return data

    def orders_by_state(self, state: str) -> dict:
        """state: 'alabel' | 'awms' | 'anf'"""
        return self._authed_call("get/ordersbystate", {"ordersstate": state})

    def order_status(self, order_id=None, order_number=None) -> dict:
        order = {"id": order_id} if order_id is not None else {"number": order_number}
        return self._authed_call("get/orderstatus", {"order": order})

    def order_detail(self, order_id=None, order_number=None) -> dict:
        order = {"id": order_id} if order_id is not None else {"number": order_number}
        return self._authed_call("get/orderdetail", {"order": order})

    def tracker(self, pedido=None, ordem=None) -> dict:
        body = {}
        if pedido is not None:
            body["pedido"] = pedido
        if ordem is not None:
            body["ordem"] = ordem
        return self._authed_call("get/tracker", body)


def client_from_env() -> TPLClient:
    apikey = os.environ["TPL_APIKEY"]
    token = os.environ["TPL_TOKEN"]
    email = os.environ["TPL_EMAIL"]
    base_url = os.environ.get("TPL_BASE_URL", BASE_URL)
    http_method = os.environ.get("TPL_HTTP_METHOD", DEFAULT_HTTP_METHOD)
    return TPLClient(apikey, token, email, base_url=base_url, http_method=http_method)
