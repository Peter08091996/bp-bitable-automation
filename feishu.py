from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class FeishuAPIError(RuntimeError):
    pass


class FeishuClient:
    def __init__(self, app_id: str | None = None, app_secret: str | None = None, base_url: str | None = None):
        self.app_id = app_id or os.environ.get("FEISHU_APP_ID")
        self.app_secret = app_secret or os.environ.get("FEISHU_APP_SECRET")
        self.base_url = (base_url or os.environ.get("FEISHU_OPENAPI_BASE_URL") or "https://open.feishu.cn/open-apis").rstrip("/")
        self._tenant_access_token: str | None = os.environ.get("FEISHU_ACCESS_TOKEN")

    def ready(self) -> bool:
        return bool(self._tenant_access_token or (self.app_id and self.app_secret))

    def tenant_access_token(self) -> str:
        if self._tenant_access_token:
            return self._tenant_access_token
        if not self.app_id or not self.app_secret:
            raise FeishuAPIError("缺少 FEISHU_APP_ID / FEISHU_APP_SECRET。")
        payload = {"app_id": self.app_id, "app_secret": self.app_secret}
        url = f"{self.base_url}/auth/v3/tenant_access_token/internal"
        data = self._raw_request("POST", url, payload, auth=False)
        token = data.get("tenant_access_token")
        if not token:
            raise FeishuAPIError(f"未获取到 tenant_access_token：{data}")
        self._tenant_access_token = token
        return token

    def request(self, method: str, path: str, body: dict[str, Any] | None = None, query: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if query:
            url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        return self._raw_request(method, url, body, auth=True)

    def _raw_request(self, method: str, url: str, body: dict[str, Any] | None, auth: bool) -> dict[str, Any]:
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if auth:
            headers["Authorization"] = f"Bearer {self.tenant_access_token()}"
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="ignore")
                raise FeishuAPIError(f"飞书 HTTP {exc.code}: {detail}") from exc
            except urllib.error.URLError as exc:
                if attempt == 2:
                    raise FeishuAPIError(f"飞书请求失败：{exc.reason}") from exc
                time.sleep(1.5 * (attempt + 1))

        if payload.get("code", 0) != 0:
            raise FeishuAPIError(f"飞书 API 错误 {payload.get('code')}: {payload.get('msg')}")
        return payload

    def list_tables(self, app_token: str) -> list[dict[str, Any]]:
        payload = self.request("GET", f"/bitable/v1/apps/{app_token}/tables", query={"page_size": 100})
        return payload.get("data", {}).get("items", [])

    def create_table(self, app_token: str, table: dict[str, Any]) -> dict[str, Any]:
        payload = self.request("POST", f"/bitable/v1/apps/{app_token}/tables", {"table": table})
        return payload.get("data", {})

    def delete_table(self, app_token: str, table_id: str) -> dict[str, Any]:
        payload = self.request("DELETE", f"/bitable/v1/apps/{app_token}/tables/{table_id}")
        return payload.get("data", {})

    def list_fields(self, app_token: str, table_id: str) -> list[dict[str, Any]]:
        payload = self.request("GET", f"/bitable/v1/apps/{app_token}/tables/{table_id}/fields", query={"page_size": 100})
        return payload.get("data", {}).get("items", [])

    def create_field(self, app_token: str, table_id: str, field: dict[str, Any]) -> dict[str, Any]:
        payload = self.request("POST", f"/bitable/v1/apps/{app_token}/tables/{table_id}/fields", field)
        return payload.get("data", {}).get("field", {})

    def list_records(self, app_token: str, table_id: str, page_size: int = 100) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page_token = None
        while True:
            payload = self.request(
                "GET",
                f"/bitable/v1/apps/{app_token}/tables/{table_id}/records",
                query={"page_size": page_size, "page_token": page_token},
            )
            data = payload.get("data", {})
            items.extend(data.get("items", []))
            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
        return items

    def create_record(self, app_token: str, table_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        payload = self.request("POST", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records", {"fields": fields})
        return payload.get("data", {}).get("record", {})

    def batch_delete_records(self, app_token: str, table_id: str, record_ids: list[str]) -> list[dict[str, Any]]:
        payload = self.request("POST", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_delete", {"records": record_ids})
        return payload.get("data", {}).get("records", [])

    def update_record(self, app_token: str, table_id: str, record_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        payload = self.request("PUT", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/{record_id}", {"fields": fields})
        return payload.get("data", {}).get("record", {})

    def upsert_by_text_field(self, app_token: str, table_id: str, lookup_field: str, lookup_value: str, fields: dict[str, Any]) -> dict[str, Any]:
        for record in self.list_records(app_token, table_id):
            if cell_to_text(record.get("fields", {}).get(lookup_field)) == lookup_value:
                return self.update_record(app_token, table_id, record["record_id"], fields)
        return self.create_record(app_token, table_id, fields)


def cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return str(value.get("text") or value.get("name") or value.get("value") or "")
    if isinstance(value, list):
        return "".join(cell_to_text(item) for item in value)
    return str(value)
