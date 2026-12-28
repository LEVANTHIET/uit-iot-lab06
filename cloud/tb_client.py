"""Client giao tiếp REST API và Telemetry API với ThingsBoard CE."""

from collections.abc import Sequence
import time
from typing import Any

import requests

from common.constants import DEFAULT_TB_URL, DEVICE_TYPE_ATTENDANCE_ROOM


class ThingsBoardClient:
    """Client hỗ trợ quản lý thiết bị, telemetry, widget và dashboard trên ThingsBoard."""

    def __init__(
        self,
        base_url: str = DEFAULT_TB_URL,
        session: requests.Session | None = None,
        timeout: int = 15,
        max_retries: int = 3,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = int(timeout)
        self.max_retries = max(1, int(max_retries))
        self._token: str | None = None

    def _auth_headers(self) -> dict[str, str]:
        """Trả về header xác thực JWT nếu đã đăng nhập."""
        if not self._token:
            return {}
        return {"X-Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        """Gửi yêu cầu HTTP chuẩn tới endpoint ThingsBoard và kiểm tra mã lỗi."""
        url = f"{self.base_url}{path}"
        headers = dict(self._auth_headers())
        extra_headers = kwargs.pop("headers", None)
        if extra_headers:
            headers.update(extra_headers)
        response = self.session.request(
            method,
            url,
            headers=headers,
            timeout=self.timeout,
            **kwargs,
        )
        response.raise_for_status()
        return response

    def _post_with_retry(self, path: str, payload: dict[str, Any]) -> None:
        """Gửi POST có cơ chế thử lại khi gặp lỗi kết nối mạng."""
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = self.session.post(url, json=payload, timeout=self.timeout)
                response.raise_for_status()
                return
            except requests.RequestException as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
        if last_exc is not None:
            raise last_exc

    def login(self, username: str, password: str) -> str:
        """Đăng nhập tài khoản ThingsBoard và lưu JWT token."""
        response = self.session.post(
            f"{self.base_url}/api/auth/login",
            json={"username": username, "password": password},
            timeout=self.timeout,
        )
        response.raise_for_status()
        token = str(response.json()["token"])
        self._token = token
        return token

    def get_device_by_name(self, name: str) -> dict[str, Any] | None:
        """Tìm kiếm thiết bị theo tên chính xác, trả về None nếu chưa tồn tại."""
        response = self.session.get(
            f"{self.base_url}/api/tenant/devices",
            params={"deviceName": name},
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return dict(response.json())

    def _ensure_device_token(self, device_id: str, access_token: str) -> None:
        """Đảm bảo ACCESS_TOKEN của thiết bị khớp với cấu hình."""
        creds_resp = self._request("GET", f"/api/device/{device_id}/credentials")
        creds = dict(creds_resp.json())
        if creds.get("credentialsId") == access_token:
            return
        creds["credentialsType"] = "ACCESS_TOKEN"
        creds["credentialsId"] = access_token
        self._request("POST", "/api/device/credentials", json=creds)

    def ensure_device(
        self,
        name: str,
        label: str,
        access_token: str,
        device_type: str = DEVICE_TYPE_ATTENDANCE_ROOM,
    ) -> dict[str, Any]:
        """Tạo mới hoặc cập nhật đồng bộ thiết bị phòng học và access token."""
        existing = self.get_device_by_name(name)
        if existing is None:
            created = self._request(
                "POST",
                "/api/device",
                params={"accessToken": access_token},
                json={"name": name, "type": device_type, "label": label},
            )
            return dict(created.json())
        if existing.get("type") != device_type or existing.get("label") != label:
            updated_payload = dict(existing)
            updated_payload["type"] = device_type
            updated_payload["label"] = label
            existing = dict(self._request("POST", "/api/device", json=updated_payload).json())
        self._ensure_device_token(existing["id"]["id"], access_token)
        return existing

    def save_device_attributes(
        self,
        device_id: str,
        attributes: dict[str, Any],
        scope: str = "SERVER_SCOPE",
    ) -> None:
        """Lưu thuộc tính thiết bị theo phạm vi SERVER_SCOPE hoặc SHARED_SCOPE."""
        self._request(
            "POST",
            f"/api/plugins/telemetry/DEVICE/{device_id}/attributes/{scope}",
            json=attributes,
        )

    def send_telemetry(self, access_token: str, payload: dict[str, Any]) -> None:
        """Đẩy bản tin Telemetry lên ThingsBoard kèm cơ chế retry."""
        self._post_with_retry(f"/api/v1/{access_token}/telemetry", payload)

    def send_client_attributes(self, access_token: str, attributes: dict[str, Any]) -> None:
        """Đẩy thuộc tính CLIENT_SCOPE lên ThingsBoard kèm cơ chế retry."""
        self._post_with_retry(f"/api/v1/{access_token}/attributes", attributes)

    def fetch_device_timeseries(
        self,
        device_id: str,
        keys: Sequence[str],
        start_ts: int,
        end_ts: int,
        limit: int = 500,
    ) -> dict[str, list[dict[str, Any]]]:
        """Truy vấn chuỗi thời gian điểm danh của một thiết bị theo khoảng thời gian."""
        response = self._request(
            "GET",
            f"/api/plugins/telemetry/DEVICE/{device_id}/values/timeseries",
            params={
                "keys": ",".join(keys),
                "startTs": int(start_ts),
                "endTs": int(end_ts),
                "limit": int(limit),
                "agg": "NONE",
            },
        )
        return dict(response.json())

    def delete_device_timeseries_range(
        self,
        device_id: str,
        keys: Sequence[str],
        start_ts: int,
        end_ts: int,
        rewrite_latest: bool = True,
    ) -> None:
        """Xóa dữ liệu timeseries của thiết bị trong khoảng [start_ts, end_ts)."""
        self._request(
            "DELETE",
            f"/api/plugins/telemetry/DEVICE/{device_id}/timeseries/delete",
            params={
                "keys": ",".join(keys),
                "startTs": int(start_ts),
                "endTs": int(end_ts),
                "deleteAllDataForKeys": "false",
                "rewriteLatestIfDeleted": "true" if rewrite_latest else "false",
            },
        )

    def list_widget_types(self, page_size: int = 1000) -> list[dict[str, Any]]:
        """Lấy danh sách các Widget Type hiện có trên ThingsBoard."""
        response = self._request(
            "GET",
            "/api/widgetTypes",
            params={"pageSize": int(page_size), "page": 0},
        )
        body = response.json()
        if isinstance(body, list):
            return list(body)
        return list(body.get("data", []))

    def _find_widgets_bundle(self, alias: str, title: str) -> dict[str, Any] | None:
        """Tìm Widget Bundle hiện có theo alias hoặc title."""
        response = self._request("GET", "/api/widgetsBundles")
        body = response.json()
        items = body if isinstance(body, list) else body.get("data", [])
        for item in items:
            if (alias and item.get("alias") == alias) or (title and item.get("title") == title):
                return dict(item)
        return None

    def ensure_widgets_bundle(self, bundle_payload: dict[str, Any]) -> dict[str, Any]:
        """Tạo mới hoặc cập nhật Widget Bundle theo hướng idempotent."""
        payload = dict(bundle_payload)
        existing = self._find_widgets_bundle(
            str(payload.get("alias", "")),
            str(payload.get("title", "")),
        )
        if existing is not None:
            payload["id"] = existing["id"]
        response = self._request("POST", "/api/widgetsBundle", json=payload)
        return dict(response.json())

    def _find_widget_type(self, fqn: str, name: str) -> dict[str, Any] | None:
        """Tìm Widget Type thuộc tenant hiện tại theo fqn hoặc name."""
        response = self._request(
            "GET",
            "/api/widgetTypes",
            params={"pageSize": 100, "page": 0, "tenantOnly": "true"},
        )
        body = response.json()
        items = body if isinstance(body, list) else body.get("data", [])
        for item in items:
            item_fqn = str(item.get("fqn", ""))
            if fqn and (item_fqn == fqn or item_fqn.endswith(f".{fqn}")):
                return dict(item)
            if name and item.get("name") == name:
                return dict(item)
        return None

    def ensure_widget_type(self, widget_payload: dict[str, Any]) -> dict[str, Any]:
        """Tạo mới hoặc cập nhật Custom Widget Type theo hướng idempotent."""
        payload = dict(widget_payload)
        existing = self._find_widget_type(
            str(payload.get("fqn", "")),
            str(payload.get("name", "")),
        )
        if existing is not None:
            payload["id"] = existing["id"]
        response = self._request("POST", "/api/widgetType", json=payload)
        return dict(response.json())

    def link_widget_types_to_bundle(
        self,
        bundle_id: str,
        widget_type_ids: Sequence[str],
    ) -> None:
        """Gắn danh sách Widget Type ID vào một Widget Bundle."""
        self._request(
            "POST",
            f"/api/widgetsBundle/{bundle_id}/widgetTypes",
            json=list(widget_type_ids),
        )

    def _find_dashboard_by_title(self, title: str) -> dict[str, Any] | None:
        """Tìm Dashboard của tenant khớp chính xác tiêu đề."""
        response = self._request(
            "GET",
            "/api/tenant/dashboards",
            params={"pageSize": 100, "page": 0, "textSearch": title},
        )
        body = response.json()
        items = body if isinstance(body, list) else body.get("data", [])
        for item in items:
            if item.get("title") == title:
                return dict(item)
        return None

    def ensure_dashboard(self, dashboard_payload: dict[str, Any]) -> dict[str, Any]:
        """Tạo mới hoặc cập nhật Dashboard giữ nguyên id để tránh trùng lặp."""
        payload = dict(dashboard_payload)
        title = str(payload.get("title", ""))
        existing = self._find_dashboard_by_title(title) if title else None
        if existing is not None:
            dash_id = existing["id"]["id"]
            full_existing = dict(self._request("GET", f"/api/dashboard/{dash_id}").json())
            payload["id"] = full_existing["id"]
        response = self._request("POST", "/api/dashboard", json=payload)
        return dict(response.json())
