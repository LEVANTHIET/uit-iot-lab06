"""Kiểm thử trình đóng gói Dashboard ThingsBoard và tài nguyên Custom Widget."""

import json
from pathlib import Path
import tempfile
import unittest

from common.constants import (
    DEVICE_TYPE_ATTENDANCE_GATE,
    DEVICE_TYPE_ATTENDANCE_ROOM,
    TELEMETRY_KEYS,
)
from dashboard.builder import (
    ALIAS_ATTENDANCE_ROOMS,
    ALIAS_UNASSIGNED_GATE,
    BUNDLE_ALIAS,
    CUSTOM_WIDGET_ALIAS,
    DASHBOARD_TITLE,
    WIDGETS_DIR,
    build_custom_widget_payload,
    build_dashboard_payload,
    build_widget_bundle_payload,
    export_static_artifacts,
    resolve_widget_fqns,
)


class TestDashboardBuilder(unittest.TestCase):
    """Kiểm chứng hợp đồng sinh payload Widget Bundle, Custom Widget và Dashboard."""

    def test_widget_bundle_and_custom_widget_payloads(self) -> None:
        bundle = build_widget_bundle_payload()
        self.assertEqual(bundle["alias"], BUNDLE_ALIAS)
        self.assertTrue(bundle["title"])

        widget = build_custom_widget_payload()
        self.assertEqual(widget["fqn"], CUSTOM_WIDGET_ALIAS)
        self.assertEqual(widget["bundleAlias"], BUNDLE_ALIAS)
        descriptor = widget["descriptor"]
        self.assertEqual(descriptor["type"], "timeseries")
        self.assertTrue(descriptor["templateHtml"].strip())
        self.assertTrue(descriptor["templateCss"].strip())
        self.assertTrue(descriptor["controllerScript"].strip())
        default_cfg = json.loads(descriptor["defaultConfig"])
        self.assertIn("timewindow", default_cfg)

    def test_resolve_widget_fqns_maps_system_entities_table(self) -> None:
        sample_infos = [
            {
                "fqn": "cards.entities_table",
                "tenantId": {"id": "13814000-1dd2-11b2-8080-808080808080"},
            }
        ]
        resolved = resolve_widget_fqns(sample_infos)
        self.assertEqual(resolved["entities_table"], "system.cards.entities_table")
        self.assertIn(CUSTOM_WIDGET_ALIAS, resolved["attendance_storage"])

    def test_dashboard_payload_uses_dynamic_device_type_alias_and_keys(self) -> None:
        dash = build_dashboard_payload()
        self.assertEqual(dash["title"], DASHBOARD_TITLE)
        config = dash["configuration"]
        alias = config["entityAliases"][ALIAS_ATTENDANCE_ROOMS]
        self.assertEqual(alias["filter"]["type"], "deviceType")
        self.assertTrue(alias["filter"]["resolveMultiple"])
        self.assertEqual(alias["filter"]["deviceType"], DEVICE_TYPE_ATTENDANCE_ROOM)

        gate_alias = config["entityAliases"][ALIAS_UNASSIGNED_GATE]
        self.assertEqual(gate_alias["filter"]["type"], "deviceType")
        self.assertEqual(gate_alias["filter"]["deviceType"], DEVICE_TYPE_ATTENDANCE_GATE)

        overview_widget = config["widgets"]["w_rooms_overview"]
        overview_aliases = [d["entityAliasId"] for d in overview_widget["config"]["datasources"]]
        self.assertEqual(overview_aliases, [ALIAS_ATTENDANCE_ROOMS])

        storage_widget = config["widgets"]["w_attendance_storage"]
        storage_ds = storage_widget["config"]["datasources"]
        self.assertEqual(
            [d["entityAliasId"] for d in storage_ds],
            [ALIAS_ATTENDANCE_ROOMS, ALIAS_UNASSIGNED_GATE],
        )
        for ds in storage_ds:
            key_names = [item["name"] for item in ds["dataKeys"]]
            self.assertEqual(tuple(key_names), TELEMETRY_KEYS)

    def test_export_static_artifacts_writes_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_path, dash_path = export_static_artifacts(Path(tmp))
            self.assertTrue(bundle_path.is_file())
            self.assertTrue(dash_path.is_file())
            bundle_json = json.loads(bundle_path.read_text(encoding="utf-8"))
            dash_json = json.loads(dash_path.read_text(encoding="utf-8"))
            self.assertIn("widgetsBundle", bundle_json)
            self.assertIn("widgetTypes", bundle_json)
            self.assertEqual(dash_json["title"], DASHBOARD_TITLE)


class TestCustomWidgetStaticAssets(unittest.TestCase):
    """Kiểm tra tĩnh HTML/JS của Custom Widget đảm bảo đủ bộ lọc và gom phiên."""

    def test_widget_html_contains_required_controls(self) -> None:
        html = (WIDGETS_DIR / "attendance_storage_widget.html").read_text(encoding="utf-8")
        required_ids = (
            "tbRoomFilter",
            "tbStudentFilter",
            "tbStatusFilter",
            "tbSearchInput",
            "tbCsvBtn",
            "tbXlsBtn",
            "tbAttendanceBody",
        )
        for element_id in required_ids:
            self.assertIn(f'id="{element_id}"', html)

    def test_widget_js_contains_session_grouping_and_export(self) -> None:
        js = (WIDGETS_DIR / "attendance_storage_widget.js").read_text(encoding="utf-8")
        self.assertIn("groupCtxRecords", js)
        self.assertIn("isAssignedRoom", js)
        self.assertIn("UNASSIGNED-GATE", js)
        self.assertIn("${meta.deviceId}__${tsMs}", js)
        self.assertIn("buildCsvPayload", js)
        self.assertIn("buildExcelHtmlPayload", js)
        self.assertIn("#tbRoomFilter", js)
        self.assertIn("#tbStudentFilter", js)
        self.assertIn("#tbStatusFilter", js)
        self.assertIn("#tbSearchInput", js)
        self.assertIn("#tbCsvBtn", js)
        self.assertIn("#tbXlsBtn", js)


if __name__ == "__main__":
    unittest.main()
