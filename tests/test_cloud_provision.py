"""Kiểm thử ThingsBoardClient, provisioning đa phòng động và export_cli với mock HTTP."""

from pathlib import Path
import tempfile
from typing import Any
import unittest
from unittest.mock import MagicMock, patch

from openpyxl import load_workbook
import requests

from cloud.cleanup_records import prune_non_roster_records
from cloud.export_cli import collect_and_export
from cloud.provision import provision_all
from cloud.tb_client import ThingsBoardClient
from common.constants import (
    DEVICE_TYPE_ATTENDANCE_ROOM,
    RoomSpec,
    STATUS_UNKNOWN,
    STATUS_VERIFIED,
    UNASSIGNED_ROOM_ID,
    UNKNOWN_STUDENT,
)
from common.roster import RosterConfig


def _mock_response(status_code: int = 200, json_data: Any = None) -> MagicMock:
    """Tạo đối tượng requests.Response giả lập với mã trạng thái và payload JSON."""
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.json.return_value = {} if json_data is None else json_data
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    return resp


def _make_custom_roster(count: int) -> RosterConfig:
    """Tạo RosterConfig động với N phòng học để kiểm thử mở rộng không cần sửa code."""
    rooms = tuple(
        RoomSpec(
            room_id=f"Room-D{100 + idx}",
            label=f"Phòng Thực hành D{100 + idx}",
            building="Tòa D",
            capacity=40 + idx,
            access_token=f"UIT_LAB06_D{100 + idx}_KEY",
        )
        for idx in range(1, count + 1)
    )
    return RosterConfig(
        device_type=DEVICE_TYPE_ATTENDANCE_ROOM,
        default_cooldown_sec=30,
        rooms=rooms,
        students=("Hồ Hoàng Tiến", "Lê Văn Thiết", "Nguyễn Võ Minh Trí"),
    )


class _FakeThingsBoardServer:
    """Giả lập REST API ThingsBoard tối thiểu cho kiểm thử ThingsBoardClient & provision."""

    def __init__(self) -> None:
        self.devices: dict[str, dict[str, Any]] = {}
        self.telemetry_posts: list[tuple[str, dict[str, Any]]] = []
        self.attr_posts: list[tuple[str, dict[str, Any]]] = []
        self.counter = 0

    def _next_id(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}-{self.counter}"

    def handle_post(self, url: str, **kwargs: Any) -> MagicMock:
        payload = kwargs.get("json") or {}
        if url.endswith("/api/auth/login"):
            return _mock_response(200, {"token": "jwt-demo-value"})
        if "/api/v1/" in url and url.endswith("/telemetry"):
            self.telemetry_posts.append((url, payload))
            return _mock_response(200, {})
        if "/api/v1/" in url and url.endswith("/attributes"):
            self.attr_posts.append((url, payload))
            return _mock_response(200, {})
        return _mock_response(200, {})

    def handle_get(self, url: str, **kwargs: Any) -> MagicMock:
        if url.endswith("/api/tenant/devices"):
            name = (kwargs.get("params") or {}).get("deviceName", "")
            found = self.devices.get(name)
            return _mock_response(200, found) if found else _mock_response(404, {})
        return _mock_response(200, {})

    def handle_request(self, method: str, url: str, **kwargs: Any) -> MagicMock:
        payload = kwargs.get("json") or {}
        if method == "POST" and url.endswith("/api/device"):
            return self._upsert_device(payload)
        if method == "GET" and "/credentials" in url:
            return _mock_response(200, {"credentialsType": "ACCESS_TOKEN", "credentialsId": "OLD"})
        if method == "POST" and url.endswith("/api/widgetsBundle"):
            return _mock_response(200, {"id": {"id": "bundle-1"}, "alias": payload.get("alias")})
        if method == "POST" and url.endswith("/api/widgetType"):
            return _mock_response(200, {"id": {"id": "wt-1"}, "fqn": payload.get("fqn")})
        if method == "POST" and url.endswith("/api/dashboard"):
            return _mock_response(200, {"id": {"id": "dash-1"}, "title": payload.get("title")})
        return self._handle_list_or_noop(method, url)

    def _upsert_device(self, payload: dict[str, Any]) -> MagicMock:
        name = str(payload["name"])
        existing = self.devices.get(name)
        dev_id = existing["id"]["id"] if existing else self._next_id("dev")
        record = {
            "id": {"id": dev_id},
            "name": name,
            "type": payload.get("type", DEVICE_TYPE_ATTENDANCE_ROOM),
            "label": payload.get("label", name),
        }
        self.devices[name] = record
        return _mock_response(200, record)

    def _handle_list_or_noop(self, method: str, url: str) -> MagicMock:
        if method == "GET" and url.endswith("/api/widgetTypes"):
            return _mock_response(
                200,
                {
                    "data": [
                        {
                            "fqn": "cards.entities_table",
                            "tenantId": {"id": "13814000-1dd2-11b2-8080-808080808080"},
                        }
                    ]
                },
            )
        if method == "GET" and (url.endswith("/api/widgetsBundles") or url.endswith("/api/tenant/dashboards")):
            return _mock_response(200, {"data": []})
        return _mock_response(200, {})


def _build_mock_session(server: _FakeThingsBoardServer) -> MagicMock:
    """Gắn các hàm xử lý giả lập vào requests.Session mock."""
    session = MagicMock(spec=requests.Session)
    session.post.side_effect = server.handle_post
    session.get.side_effect = server.handle_get
    session.request.side_effect = server.handle_request
    return session


class TestThingsBoardClientAndProvision(unittest.TestCase):
    """Kiểm chứng ThingsBoardClient (JWT, ensure_device, retry) và provision_all."""

    def test_login_and_ensure_device_create_then_update(self) -> None:
        server = _FakeThingsBoardServer()
        client = ThingsBoardClient("http://tb.local:9090", session=_build_mock_session(server))
        jwt_val = client.login("tenant@thingsboard.org", "demo-credential")
        self.assertEqual(jwt_val, "jwt-demo-value")

        created = client.ensure_device("Room-C101", "Phòng C101", "KEY_C101")
        self.assertEqual(created["type"], DEVICE_TYPE_ATTENDANCE_ROOM)
        self.assertEqual(created["name"], "Room-C101")

        updated = client.ensure_device("Room-C101", "Phòng C101 Mới", "KEY_C101")
        self.assertEqual(updated["id"]["id"], created["id"]["id"])
        self.assertEqual(updated["label"], "Phòng C101 Mới")

    @patch("cloud.tb_client.time.sleep", return_value=None)
    def test_send_telemetry_retries_on_transient_connection_error(self, mock_sleep: MagicMock) -> None:
        session = MagicMock(spec=requests.Session)
        session.post.side_effect = [
            requests.ConnectionError("temporary drop"),
            _mock_response(200, {}),
        ]
        client = ThingsBoardClient("http://tb.local:9090", session=session, max_retries=3)
        client.send_telemetry("KEY_C101", {"ts": 1797304530000, "values": {"room_id": "Room-C101"}})
        self.assertEqual(session.post.call_count, 2)
        mock_sleep.assert_called_once()

    def test_provision_all_syncs_dynamic_n_rooms(self) -> None:
        server = _FakeThingsBoardServer()
        client = ThingsBoardClient("http://tb.local:9090", session=_build_mock_session(server))
        roster = _make_custom_roster(4)
        with tempfile.TemporaryDirectory() as tmp:
            summary = provision_all(
                client,
                "tenant@thingsboard.org",
                "demo-credential",
                roster=roster,
                save_dir=Path(tmp),
            )
            self.assertEqual(len(summary["room_device_ids"]), 4)
            self.assertEqual(set(summary["room_device_ids"].keys()), set(roster.room_ids()))
            self.assertTrue(summary["unassigned_gate_id"])
            self.assertEqual(summary["dashboard_id"], "dash-1")
            self.assertTrue((Path(tmp) / "thingsboard_dashboard.json").is_file())
            self.assertEqual(len(server.attr_posts), 5)


class TestCollectAndExportCli(unittest.TestCase):
    """Kiểm chứng collect_and_export thu thập đa phòng và xuất .csv + .xlsx."""

    def test_collect_and_export_writes_csv_and_xlsx(self) -> None:
        roster = _make_custom_roster(2)
        client = MagicMock(spec=ThingsBoardClient)
        client.get_device_by_name.side_effect = [
            {"id": {"id": "dev-d101"}, "name": "Room-D101"},
            {"id": {"id": "dev-d102"}, "name": "Room-D102"},
            {"id": {"id": "dev-gate"}, "name": "Unassigned-Gate"},
        ]
        client.fetch_device_timeseries.side_effect = [
            {
                "timestamp": [{"ts": 1797304600000, "value": "10:16:40 15/12/2026"}],
                "room_id": [{"ts": 1797304600000, "value": "Room-D101"}],
                "student_name": [{"ts": 1797304600000, "value": "Lê Văn Thiết"}],
                "confidence": [{"ts": 1797304600000, "value": "0.94"}],
                "status": [{"ts": 1797304600000, "value": STATUS_VERIFIED}],
            },
            {
                "timestamp": [{"ts": 1797304500000, "value": "10:15:00 15/12/2026"}],
                "room_id": [{"ts": 1797304500000, "value": "Room-D102"}],
                "student_name": [{"ts": 1797304500000, "value": "Hồ Hoàng Tiến"}],
                "confidence": [{"ts": 1797304500000, "value": "0.91"}],
                "status": [{"ts": 1797304500000, "value": STATUS_VERIFIED}],
            },
            {
                "timestamp": [{"ts": 1797304700000, "value": "10:18:20 15/12/2026"}],
                "room_id": [{"ts": 1797304700000, "value": UNASSIGNED_ROOM_ID}],
                "student_name": [{"ts": 1797304700000, "value": UNKNOWN_STUDENT}],
                "confidence": [{"ts": 1797304700000, "value": "0.0"}],
                "status": [{"ts": 1797304700000, "value": STATUS_UNKNOWN}],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            csv_file = Path(tmp) / "out.csv"
            xlsx_file = Path(tmp) / "out.xlsx"
            rows = collect_and_export(
                client=client,
                roster=roster,
                hours=24,
                csv_path=csv_file,
                xlsx_path=xlsx_file,
            )
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0].room_id, UNASSIGNED_ROOM_ID)
            self.assertEqual(rows[1].room_id, "Room-D101")
            self.assertTrue(csv_file.is_file())
            self.assertTrue(xlsx_file.is_file())
            wb = load_workbook(xlsx_file)
            self.assertEqual(wb.active.max_row, 4)

    def _sample_prune_payloads(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Tạo dữ liệu timeseries giả lập cho phòng học và cổng Unassigned-Gate."""
        room_ts = {
            "timestamp": [
                {"ts": 1797304600000, "value": "10:16:40 15/12/2026"},
                {"ts": 1797304500000, "value": "10:15:00 15/12/2026"},
                {"ts": 1797304400000, "value": "10:13:20 15/12/2026"},
            ],
            "room_id": [
                {"ts": 1797304600000, "value": "Room-D101"},
                {"ts": 1797304500000, "value": "Room-D101"},
                {"ts": 1797304400000, "value": "Room-D101"},
            ],
            "student_name": [
                {"ts": 1797304600000, "value": "Hồ Hoàng Tiến"},
                {"ts": 1797304500000, "value": "Khách Lạ"},
                {"ts": 1797304400000, "value": "Unknown"},
            ],
            "confidence": [
                {"ts": 1797304600000, "value": "0.98"},
                {"ts": 1797304500000, "value": "0.94"},
                {"ts": 1797304400000, "value": "0.38"},
            ],
            "status": [
                {"ts": 1797304600000, "value": STATUS_VERIFIED},
                {"ts": 1797304500000, "value": STATUS_VERIFIED},
                {"ts": 1797304400000, "value": "UNKNOWN"},
            ],
        }
        gate_ts = {
            "timestamp": [{"ts": 1797304300000, "value": "10:11:40 15/12/2026"}],
            "room_id": [{"ts": 1797304300000, "value": UNASSIGNED_ROOM_ID}],
            "student_name": [{"ts": 1797304300000, "value": UNKNOWN_STUDENT}],
            "confidence": [{"ts": 1797304300000, "value": "0.0"}],
            "status": [{"ts": 1797304300000, "value": STATUS_UNKNOWN}],
        }
        return room_ts, gate_ts

    def test_prune_non_roster_records_deletes_outliers_and_keeps_lab5(self) -> None:
        roster = _make_custom_roster(1)
        client = MagicMock(spec=ThingsBoardClient)
        client.get_device_by_name.side_effect = [
            {"id": {"id": "dev-d101"}, "name": "Room-D101"},
            {"id": {"id": "dev-gate"}, "name": "Unassigned-Gate"},
        ]
        client.fetch_device_timeseries.side_effect = list(self._sample_prune_payloads())
        summary = prune_non_roster_records(client, roster, hours=24, keep_unknown=False)
        self.assertEqual(summary, {"checked": 4, "deleted": 3, "remaining": 1})
        self.assertEqual(client.delete_device_timeseries_range.call_count, 3)
        client.send_client_attributes.assert_called_once()
        attrs = client.send_client_attributes.call_args[0][1]
        self.assertEqual(attrs["last_student"], "Hồ Hoàng Tiến")


if __name__ == "__main__":
    unittest.main()
