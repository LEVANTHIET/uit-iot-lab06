function escapeHtml(value) {
  if (value == null) {
    return '';
  }
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function pad2(num) {
  return String(num).padStart(2, '0');
}

function formatTimestamp(tsMs) {
  const dt = new Date(Number(tsMs));
  if (Number.isNaN(dt.getTime())) {
    return '-';
  }
  const timePart = `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}:${pad2(dt.getSeconds())}`;
  const datePart = `${pad2(dt.getDate())}/${pad2(dt.getMonth() + 1)}/${dt.getFullYear()}`;
  return `${timePart} ${datePart}`;
}

function resolveDeviceId(meta) {
  if (meta.entityId) {
    return String(meta.entityId);
  }
  if (meta.entity && meta.entity.id) {
    return String(meta.entity.id.id);
  }
  return 'unknown-room';
}

function resolveDeviceName(meta, fallbackId) {
  if (meta.entityName) {
    return String(meta.entityName);
  }
  if (meta.name) {
    return String(meta.name);
  }
  return fallbackId;
}

function resolveKeyName(ds) {
  if (!ds || !ds.dataKey) {
    return '';
  }
  if (ds.dataKey.name) {
    return String(ds.dataKey.name);
  }
  return String(ds.dataKey.label || '');
}

function extractDatasourceMeta(ds) {
  const meta = (ds && ds.datasource) ? ds.datasource : {};
  const deviceId = resolveDeviceId(meta);
  const deviceName = resolveDeviceName(meta, deviceId);
  const keyName = resolveKeyName(ds);
  return { deviceId, deviceName, keyName };
}

function formatConfidencePct(rawVal) {
  const num = Number(rawVal);
  if (Number.isNaN(num)) {
    return 0;
  }
  const pct = num <= 1 ? num * 100 : num;
  return Math.max(0, Math.min(100, pct));
}

function normalizeStatus(rawStatus, studentName) {
  const upper = String(rawStatus == null ? '' : rawStatus).trim().toUpperCase();
  if (upper === 'VERIFIED' || upper === 'UNKNOWN') {
    return upper;
  }
  return studentName === 'Unknown' ? 'UNKNOWN' : 'VERIFIED';
}

function normalizeRecord(raw) {
  const roomId = raw.room_id ? String(raw.room_id) : raw.deviceName;
  const studentName = raw.student_name ? String(raw.student_name) : 'Unknown';
  const timestamp = raw.timestamp ? String(raw.timestamp) : formatTimestamp(raw.tsMs);
  const confidencePct = formatConfidencePct(raw.confidence);
  const status = normalizeStatus(raw.status, studentName);
  return {
    tsMs: raw.tsMs,
    timestamp: timestamp,
    roomId: roomId,
    studentName: studentName,
    confidencePct: confidencePct,
    confidenceText: `${confidencePct.toFixed(1)}%`,
    status: status
  };
}

function ingestSeriesPoints(bucketMap, meta, points) {
  if (!meta.keyName || !Array.isArray(points)) {
    return;
  }
  points.forEach((pt) => {
    const tsMs = Array.isArray(pt) ? Number(pt[0]) : Number(pt.ts);
    const val = Array.isArray(pt) ? pt[1] : pt.value;
    const key = `${meta.deviceId}__${tsMs}`;
    let entry = bucketMap.get(key);
    if (!entry) {
      entry = { deviceId: meta.deviceId, deviceName: meta.deviceName, tsMs: tsMs };
      bucketMap.set(key, entry);
    }
    entry[meta.keyName] = val;
  });
}

function groupCtxRecords(ctxData) {
  if (!Array.isArray(ctxData)) {
    return [];
  }
  const bucketMap = new Map();
  ctxData.forEach((ds) => {
    const meta = extractDatasourceMeta(ds);
    ingestSeriesPoints(bucketMap, meta, ds.data);
  });
  const rows = Array.from(bucketMap.values()).map(normalizeRecord);
  rows.sort((a, b) => b.tsMs - a.tsMs);
  return rows;
}

function populateSelect(selectEl, values, defaultLabel) {
  const current = selectEl.value;
  const unique = Array.from(new Set(values)).sort();
  let html = `<option value="">${escapeHtml(defaultLabel)}</option>`;
  unique.forEach((val) => {
    html += `<option value="${escapeHtml(val)}">${escapeHtml(val)}</option>`;
  });
  selectEl.innerHTML = html;
  if (unique.includes(current)) {
    selectEl.value = current;
  }
}

function matchesQuery(row, query) {
  if (!query) {
    return true;
  }
  const text = `${row.timestamp} ${row.roomId} ${row.studentName} ${row.confidenceText} ${row.status}`;
  return text.toLowerCase().includes(query);
}

function filterRecords(rows, roomVal, studentVal, statusVal, queryVal) {
  const query = queryVal.trim().toLowerCase();
  return rows.filter((row) => {
    if (roomVal && row.roomId !== roomVal) { return false; }
    if (studentVal && row.studentName !== studentVal) { return false; }
    if (statusVal && row.status !== statusVal) { return false; }
    return matchesQuery(row, query);
  });
}

function isAssignedRoom(roomId) {
  const normalized = String(roomId == null ? '' : roomId).trim().toUpperCase();
  return normalized !== '' && normalized !== 'NULL' && normalized !== 'UNASSIGNED-GATE';
}

function updateKpis(els, rows) {
  const roomSet = new Set();
  let verifiedCount = 0;
  let unknownCount = 0;
  rows.forEach((r) => {
    if (isAssignedRoom(r.roomId)) {
      roomSet.add(r.roomId);
    }
    if (r.status === 'VERIFIED') {
      verifiedCount += 1;
    } else {
      unknownCount += 1;
    }
  });
  els.kpiTotal.textContent = String(rows.length);
  els.kpiRooms.textContent = String(roomSet.size);
  els.kpiVerified.textContent = String(verifiedCount);
  els.kpiUnknown.textContent = String(unknownCount);
  els.badge.textContent = `${rows.length} bản ghi`;
}

function renderRowHtml(row) {
  const isVerified = row.status === 'VERIFIED';
  const roomCls = isAssignedRoom(row.roomId) ? 'tb-room-badge' : 'tb-room-badge tb-room-badge-null';
  const studentCls = isVerified ? 'tb-student-name' : 'tb-student-name tb-student-unknown';
  const statusCls = isVerified ? 'tb-status-pill tb-status-verified' : 'tb-status-pill tb-status-unknown';
  const fillCls = row.confidencePct >= 60 ? 'tb-conf-fill' : 'tb-conf-fill tb-conf-fill-low';
  const widthPct = row.confidencePct.toFixed(1);
  return `<tr>`
    + `<td class="tb-cell-time">${escapeHtml(row.timestamp)}</td>`
    + `<td><span class="${roomCls}">${escapeHtml(row.roomId)}</span></td>`
    + `<td class="${studentCls}">${escapeHtml(row.studentName)}</td>`
    + `<td><div class="tb-conf-wrap"><div class="tb-conf-bar">`
    + `<div class="${fillCls}" style="width:${widthPct}%"></div></div>`
    + `<span class="tb-conf-text">${escapeHtml(row.confidenceText)}</span></div></td>`
    + `<td><span class="${statusCls}">${escapeHtml(row.status)}</span></td>`
    + `</tr>`;
}

function renderTable(tbodyEl, rows) {
  if (!rows.length) {
    tbodyEl.innerHTML = '<tr><td colspan="5" class="tb-empty">Không có bản ghi điểm danh phù hợp bộ lọc.</td></tr>';
    return;
  }
  tbodyEl.innerHTML = rows.slice(0, 500).map(renderRowHtml).join('');
}

function downloadBlob(content, mimeType, filename) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function buildCsvPayload(rows) {
  const headers = ['Thời gian (h:m:s d/m/y)', 'Mã phòng (Room ID)', 'Sinh viên (Student Name)', 'Độ tin cậy (%)', 'Trạng thái'];
  const lines = [headers.join(',')];
  rows.forEach((r) => {
    const cols = [r.timestamp, r.roomId, r.studentName, r.confidenceText, r.status]
      .map((c) => `"${String(c).replace(/"/g, '""')}"`);
    lines.push(cols.join(','));
  });
  return '\ufeff' + lines.join('\n');
}

function buildExcelHtmlPayload(rows) {
  const headers = ['Thời gian (h:m:s d/m/y)', 'Mã phòng (Room ID)', 'Sinh viên (Student Name)', 'Độ tin cậy (%)', 'Trạng thái'];
  const ths = headers.map((h) => `<th>${escapeHtml(h)}</th>`).join('');
  const trs = rows.map((r) => (
    `<tr><td>${escapeHtml(r.timestamp)}</td><td>${escapeHtml(r.roomId)}</td>`
    + `<td>${escapeHtml(r.studentName)}</td><td>${escapeHtml(r.confidenceText)}</td>`
    + `<td>${escapeHtml(r.status)}</td></tr>`
  )).join('');
  return `<html xmlns:o="urn:schemas-microsoft-com:office:office" `
    + `xmlns:x="urn:schemas-microsoft-com:office:excel"><head><meta charset="UTF-8"/></head>`
    + `<body><table border="1"><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></body></html>`;
}

function queryWidgetEls(root) {
  return {
    room: root.querySelector('#tbRoomFilter'),
    student: root.querySelector('#tbStudentFilter'),
    status: root.querySelector('#tbStatusFilter'),
    search: root.querySelector('#tbSearchInput'),
    reset: root.querySelector('#tbResetBtn'),
    csv: root.querySelector('#tbCsvBtn'),
    xls: root.querySelector('#tbXlsBtn'),
    body: root.querySelector('#tbAttendanceBody'),
    badge: root.querySelector('#tbRowBadge'),
    kpiTotal: root.querySelector('#tbKpiTotal'),
    kpiRooms: root.querySelector('#tbKpiRooms'),
    kpiVerified: root.querySelector('#tbKpiVerified'),
    kpiUnknown: root.querySelector('#tbKpiUnknown')
  };
}

function bindWidgetEvents(els, state, refreshView) {
  els.room.addEventListener('change', refreshView);
  els.student.addEventListener('change', refreshView);
  els.status.addEventListener('change', refreshView);
  els.search.addEventListener('input', refreshView);
  els.reset.addEventListener('click', () => {
    els.room.value = '';
    els.student.value = '';
    els.status.value = '';
    els.search.value = '';
    refreshView();
  });
  els.csv.addEventListener('click', () => {
    downloadBlob(buildCsvPayload(state.visibleRows), 'text/csv;charset=utf-8;', 'attendance_storage.csv');
  });
  els.xls.addEventListener('click', () => {
    downloadBlob(buildExcelHtmlPayload(state.visibleRows), 'application/vnd.ms-excel;charset=utf-8;', 'attendance_storage.xls');
  });
}

self.onInit = function () {
  const root = self.ctx.$container[0];
  const els = queryWidgetEls(root);
  const state = { allRows: [], visibleRows: [] };

  function refreshView() {
    state.visibleRows = filterRecords(
      state.allRows,
      els.room.value,
      els.student.value,
      els.status.value,
      els.search.value
    );
    updateKpis(els, state.visibleRows);
    renderTable(els.body, state.visibleRows);
  }

  self.onDataUpdated = function () {
    state.allRows = groupCtxRecords(self.ctx.data);
    populateSelect(els.room, state.allRows.map((r) => r.roomId), 'Tất cả phòng');
    populateSelect(els.student, state.allRows.map((r) => r.studentName), 'Tất cả sinh viên');
    refreshView();
  };

  bindWidgetEvents(els, state, refreshView);
  self.onDataUpdated();
};

self.onDestroy = function () {};
