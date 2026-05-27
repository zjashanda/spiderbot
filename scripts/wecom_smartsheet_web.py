#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Safe Web-runtime operations for Enterprise WeChat smartsheets.

This script intentionally uses the already logged-in browser page and the
smartsheet Web runtime. It does not call MCP, wedoc API write endpoints, or
webhook endpoints.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse
from urllib.request import urlopen

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover - Python < 3.9 fallback is not expected here.
    ZoneInfo = None  # type: ignore


TABLE_ID_DEFAULT = "q979lj"
VIEW_ID_DEFAULT = "vukaF8"
CDP_URL_DEFAULT = "http://127.0.0.1:9223"
PROFILE_DIR_DEFAULT = ".tmp/wecom-web-session"
START_URL_DEFAULT = "https://doc.weixin.qq.com/"
TEXT_NODE = {"type": "text"}


SNAPSHOT_JS = r"""
async ({tableId, viewId}) => {
  const safeClone = (obj) => {
    const seen = new WeakSet();
    return JSON.parse(JSON.stringify(obj, (k, v) => {
      if (typeof v === 'bigint') return v.toString();
      if (typeof v === 'function') return undefined;
      if (v && typeof v === 'object') {
        if (seen.has(v)) return '[Circular]';
        seen.add(v);
      }
      return v;
    }));
  };
  const app = window.ContainerApp;
  const ed = app?.containerSdk?.smartSheetSdk?.editor;
  const core = ed?.getCore?.();
  const table = core?.base?.getTableByTableId?.(tableId);
  const view = table?.getViewByViewId?.(viewId);
  const fieldIds = view?.getVisibleFieldIds?.() || [];
  const recordIds = view?.getDisplayedRecordIds?.() || [];
  const tableRecordIds = table?.getRecordIdList?.() || [];
  const recordMap = table?.getRecordMapJSON?.() || {};
  const fields = app?.getTableFields ? await app.getTableFields(tableId) : [];
  const fieldDetails = {};
  for (const fid of fieldIds) {
    const f = table?.getFieldByFieldId?.(fid);
    fieldDetails[fid] = {
      id: fid,
      title: f?.getTitle?.(),
      type: f?.getType?.(),
      property: f?.getProperty?.(),
      json: f?.toJSON?.()
    };
  }
  return safeClone({
    url: location.href,
    title: document.title,
    capturedAt: new Date().toISOString(),
    tableId,
    viewId,
    didEditable: app?.getDidEditable?.() ?? null,
    fieldIds,
    recordIds,
    tableRecordIds,
    fields,
    fieldDetails,
    recordMap
  });
}
"""


SHEET_SNAPSHOT_JS = r"""
async () => {
  const app = window.SpreadsheetApp;
  const workbook = app?.workbook;
  const sheet = workbook?.activeSheet;
  if (!app || !workbook || !sheet) throw new Error('SpreadsheetApp runtime missing');
  const sheetId = sheet.getSheetId();
  const rowCount = sheet.getRowCount();
  const colCount = sheet.getColCount();
  const values = [];
  const nonEmpty = [];
  const readCell = (rowIndex, colIndex) => {
    let value = '';
    try {
      const cell = sheet.getCellDataAtPosition(rowIndex, colIndex);
      value = app.e2eTools?.getCellEditValue?.(workbook, rowIndex, colIndex, sheetId, cell) ?? '';
    } catch (e) {
      value = '__ERR__' + (e?.message || e);
    }
    if (value === null || value === undefined) value = '';
    return String(value);
  };
  for (let rowIndex = 0; rowIndex < rowCount; rowIndex += 1) {
    const row = [];
    for (let colIndex = 0; colIndex < colCount; colIndex += 1) {
      const value = readCell(rowIndex, colIndex);
      row.push(value);
      if (value !== '') nonEmpty.push({rowIndex, colIndex, value});
    }
    values.push(row);
  }
  return {
    url: location.href,
    title: document.title,
    capturedAt: new Date().toISOString(),
    sheetId,
    sheetName: sheet.getSheetName?.() ?? '',
    rowCount,
    colCount,
    nonEmptyCount: nonEmpty.length,
    lastNonEmpty: nonEmpty.slice(-20),
    values
  };
}
"""


SHEET_SET_CELL_JS = r"""
async ({rowIndex, colIndex, value, expectedSheetId}) => {
  const app = window.SpreadsheetApp;
  const workbook = app?.workbook;
  const sheet = workbook?.activeSheet;
  const out = {ok: false, error: null, beforeValue: null, afterValue: null, sheetId: null};
  const readCell = () => {
    const cell = sheet.getCellDataAtPosition(rowIndex, colIndex);
    const text = app.e2eTools?.getCellEditValue?.(workbook, rowIndex, colIndex, sheet.getSheetId(), cell) ?? '';
    return text === null || text === undefined ? '' : String(text);
  };
  const makeRange = (sheetId) => {
    const selectionRanges = app.view?.getSelectionRanges?.() || [];
    const RangeCtor = selectionRanges[0]?.constructor;
    return RangeCtor ? new RangeCtor(sheetId, rowIndex, rowIndex, colIndex, colIndex)
                     : {sheetId, startRowIndex: rowIndex, endRowIndex: rowIndex, startColIndex: colIndex, endColIndex: colIndex};
  };
  try {
    if (!app || !workbook || !sheet || !app.behaviorApi?.cellApi?.setSingleValue) {
      throw new Error('SpreadsheetApp cellApi.setSingleValue missing');
    }
    const sheetId = sheet.getSheetId();
    out.sheetId = sheetId;
    if (expectedSheetId && sheetId !== expectedSheetId) throw new Error('active sheet changed: ' + sheetId);
    if (rowIndex < 0 || colIndex < 0 || rowIndex >= sheet.getRowCount() || colIndex >= sheet.getColCount()) {
      throw new Error('cell out of range');
    }
    const range = makeRange(sheetId);
    if (app.sheetStatus?.canEdit && app.sheetStatus.canEdit([range]) !== true) {
      throw new Error('target cell is not editable');
    }
    out.beforeValue = readCell();
    await app.behaviorApi.cellApi.setSingleValue({sheetId, rowIndex, colIndex, isChanged: true, userEnterValue: String(value)});
    await new Promise(resolve => setTimeout(resolve, 500));
    out.afterValue = readCell();
    out.ok = true;
  } catch (e) {
    out.error = String(e?.stack || e?.message || e);
  }
  return out;
}
"""


SHEET_CLEAR_CELL_JS = r"""
async ({rowIndex, colIndex, expectedSheetId}) => {
  const app = window.SpreadsheetApp;
  const workbook = app?.workbook;
  const sheet = workbook?.activeSheet;
  const out = {ok: false, error: null, beforeValue: null, afterValue: null, sheetId: null, method: 'clearContent'};
  const readCell = () => {
    const cell = sheet.getCellDataAtPosition(rowIndex, colIndex);
    const text = app.e2eTools?.getCellEditValue?.(workbook, rowIndex, colIndex, sheet.getSheetId(), cell) ?? '';
    return text === null || text === undefined ? '' : String(text);
  };
  const makeRange = (sheetId) => {
    const selectionRanges = app.view?.getSelectionRanges?.() || [];
    const RangeCtor = selectionRanges[0]?.constructor;
    return RangeCtor ? new RangeCtor(sheetId, rowIndex, rowIndex, colIndex, colIndex)
                     : {sheetId, startRowIndex: rowIndex, endRowIndex: rowIndex, startColIndex: colIndex, endColIndex: colIndex};
  };
  try {
    if (!app || !workbook || !sheet || !app.behaviorApi?.cellApi?.clearContent) {
      throw new Error('SpreadsheetApp cellApi.clearContent missing');
    }
    const sheetId = sheet.getSheetId();
    out.sheetId = sheetId;
    if (expectedSheetId && sheetId !== expectedSheetId) throw new Error('active sheet changed: ' + sheetId);
    if (rowIndex < 0 || colIndex < 0 || rowIndex >= sheet.getRowCount() || colIndex >= sheet.getColCount()) {
      throw new Error('cell out of range');
    }
    const range = makeRange(sheetId);
    if (app.sheetStatus?.canEdit && app.sheetStatus.canEdit([range]) !== true) {
      throw new Error('target cell is not editable');
    }
    out.beforeValue = readCell();
    await app.behaviorApi.cellApi.clearContent({gridRanges: [range]});
    await new Promise(resolve => setTimeout(resolve, 500));
    out.afterValue = readCell();
    out.ok = true;
  } catch (e) {
    out.error = String(e?.stack || e?.message || e);
  }
  return out;
}
"""


MUTATE_ADD_JS = r"""
async ({tableId, viewId, expectedFieldIds, expectedRecordIds, records}) => {
  const safeClone = (obj) => {
    const seen = new WeakSet();
    return JSON.parse(JSON.stringify(obj, (k, v) => {
      if (typeof v === 'bigint') return v.toString();
      if (typeof v === 'function') return undefined;
      if (v && typeof v === 'object') {
        if (seen.has(v)) return '[Circular]';
        seen.add(v);
      }
      return v;
    }));
  };
  const app = window.ContainerApp;
  const ed = app?.containerSdk?.smartSheetSdk?.editor;
  const core = ed?.getCore?.();
  const table = core?.base?.getTableByTableId?.(tableId);
  const view = table?.getViewByViewId?.(viewId);
  const api = ed?.getBehaviorApi?.();
  const out = {ok: false, inserted: [], beforeRecordIds: null, afterRecordIds: null, error: null};
  try {
    if (!app || !ed || !core || !table || !view || !api) throw new Error('runtime object missing');
    if (typeof api.insertRecord !== 'function') throw new Error('insertRecord not available');
    if (app.getDidEditable?.() !== true) throw new Error('page is not editable');
    const fieldIds = view?.getVisibleFieldIds?.() || [];
    const recordIds = view?.getDisplayedRecordIds?.() || [];
    out.beforeRecordIds = recordIds;
    if (JSON.stringify(fieldIds) !== JSON.stringify(expectedFieldIds)) throw new Error('visible fields changed: ' + JSON.stringify(fieldIds));
    if (JSON.stringify(recordIds) !== JSON.stringify(expectedRecordIds)) throw new Error('displayed records changed: ' + JSON.stringify(recordIds));
    const perm = core.permissionService?.getPermissionStatus?.('canInsertRecord', {tableId, viewId});
    if (perm !== true) throw new Error('canInsertRecord is not true: ' + JSON.stringify(perm));
    for (const rec of records) {
      const raw = await api.insertRecord({
        tableId,
        viewId,
        delta: {nextRecordId: null, count: 1, cellValue: rec.cellValue}
      });
      if (!raw?.isSuccess || !raw?.data?.recordIds?.length) {
        throw new Error('insert failed: ' + JSON.stringify(raw));
      }
      out.inserted.push({clientKey: rec.clientKey, recordId: raw.data.recordIds[0], result: raw});
    }
    out.afterRecordIds = view?.getDisplayedRecordIds?.() || [];
    out.ok = true;
  } catch (e) {
    out.error = String(e?.stack || e?.message || e);
  }
  return safeClone(out);
}
"""


MUTATE_UPDATE_JS = r"""
async ({tableId, viewId, expectedFieldIds, expectedRecordIds, recordsDelta}) => {
  const safeClone = (obj) => {
    const seen = new WeakSet();
    return JSON.parse(JSON.stringify(obj, (k, v) => {
      if (typeof v === 'bigint') return v.toString();
      if (typeof v === 'function') return undefined;
      if (v && typeof v === 'object') {
        if (seen.has(v)) return '[Circular]';
        seen.add(v);
      }
      return v;
    }));
  };
  const app = window.ContainerApp;
  const ed = app?.containerSdk?.smartSheetSdk?.editor;
  const core = ed?.getCore?.();
  const table = core?.base?.getTableByTableId?.(tableId);
  const view = table?.getViewByViewId?.(viewId);
  const api = ed?.getBehaviorApi?.();
  const out = {ok: false, beforeRecordIds: null, updateResult: null, error: null};
  try {
    if (!app || !ed || !core || !table || !view || !api) throw new Error('runtime object missing');
    if (typeof api.setRangeRecord !== 'function') throw new Error('setRangeRecord not available');
    if (app.getDidEditable?.() !== true) throw new Error('page is not editable');
    const fieldIds = view?.getVisibleFieldIds?.() || [];
    const recordIds = view?.getDisplayedRecordIds?.() || [];
    out.beforeRecordIds = recordIds;
    if (JSON.stringify(fieldIds) !== JSON.stringify(expectedFieldIds)) throw new Error('visible fields changed: ' + JSON.stringify(fieldIds));
    if (JSON.stringify(recordIds) !== JSON.stringify(expectedRecordIds)) throw new Error('displayed records changed: ' + JSON.stringify(recordIds));
    const recordMap = table?.getRecordMapJSON?.() || {};
    for (const [recordId, delta] of Object.entries(recordsDelta)) {
      if (!recordMap[recordId]) throw new Error('record not found: ' + recordId);
      for (const fieldId of Object.keys(delta)) {
        const perm = core.permissionService?.getPermissionStatus?.('canEditCell', {tableId, viewId, recordId, fieldId});
        if (perm !== true) throw new Error('canEditCell is not true for ' + recordId + '/' + fieldId + ': ' + JSON.stringify(perm));
      }
    }
    const raw = await api.setRangeRecord({tableId, viewId, records: recordsDelta});
    out.updateResult = raw;
    out.ok = !!raw?.isSuccess;
  } catch (e) {
    out.error = String(e?.stack || e?.message || e);
  }
  return safeClone(out);
}
"""


MUTATE_DELETE_JS = r"""
async ({tableId, viewId, expectedFieldIds, expectedRecordIds, recordIdsToDelete, allowNonEmpty}) => {
  const safeClone = (obj) => {
    const seen = new WeakSet();
    return JSON.parse(JSON.stringify(obj, (k, v) => {
      if (typeof v === 'bigint') return v.toString();
      if (typeof v === 'function') return undefined;
      if (v && typeof v === 'object') {
        if (seen.has(v)) return '[Circular]';
        seen.add(v);
      }
      return v;
    }));
  };
  const app = window.ContainerApp;
  const ed = app?.containerSdk?.smartSheetSdk?.editor;
  const core = ed?.getCore?.();
  const table = core?.base?.getTableByTableId?.(tableId);
  const view = table?.getViewByViewId?.(viewId);
  const api = ed?.getBehaviorApi?.();
  const out = {ok: false, beforeRecordIds: null, afterRecordIds: null, deleteResult: null, error: null};
  try {
    if (!app || !ed || !core || !table || !view || !api) throw new Error('runtime object missing');
    if (typeof api.deleteRecord !== 'function') throw new Error('deleteRecord not available');
    if (app.getDidEditable?.() !== true) throw new Error('page is not editable');
    const fieldIds = view?.getVisibleFieldIds?.() || [];
    const recordIds = view?.getDisplayedRecordIds?.() || [];
    out.beforeRecordIds = recordIds;
    if (JSON.stringify(fieldIds) !== JSON.stringify(expectedFieldIds)) throw new Error('visible fields changed: ' + JSON.stringify(fieldIds));
    if (JSON.stringify(recordIds) !== JSON.stringify(expectedRecordIds)) throw new Error('displayed records changed: ' + JSON.stringify(recordIds));
    const recordMap = table?.getRecordMapJSON?.() || {};
    for (const recordId of recordIdsToDelete) {
      if (!recordMap[recordId]) throw new Error('record not found: ' + recordId);
      if (!allowNonEmpty && Object.keys(recordMap[recordId]).length !== 0) {
        throw new Error('refuse to delete non-empty record without --allow-non-empty: ' + recordId);
      }
    }
    const perm = core.permissionService?.getPermissionStatus?.('canDeleteRecord', {tableId, viewId, recordIds: recordIdsToDelete});
    if (perm !== true) throw new Error('canDeleteRecord is not true: ' + JSON.stringify(perm));
    const raw = await api.deleteRecord({tableId, viewId, recordIds: recordIdsToDelete});
    out.deleteResult = raw;
    out.afterRecordIds = view?.getDisplayedRecordIds?.() || [];
    out.ok = !!raw?.isSuccess;
  } catch (e) {
    out.error = String(e?.stack || e?.message || e);
  }
  return safeClone(out);
}
"""


MUTATE_ADD_OPTION_JS = r"""
async ({tableId, viewId, fieldId, expectedFieldIds, expectedRecordIds, optionText, style}) => {
  const safeClone = (obj) => {
    const seen = new WeakSet();
    return JSON.parse(JSON.stringify(obj, (k, v) => {
      if (typeof v === 'bigint') return v.toString();
      if (typeof v === 'function') return undefined;
      if (v && typeof v === 'object') {
        if (seen.has(v)) return '[Circular]';
        seen.add(v);
      }
      return v;
    }));
  };
  const normalizeOptionText = (value) => String(value || '').replace(/\u200b/g, '').trim();
  const app = window.ContainerApp;
  const ed = app?.containerSdk?.smartSheetSdk?.editor;
  const core = ed?.getCore?.();
  const table = core?.base?.getTableByTableId?.(tableId);
  const view = table?.getViewByViewId?.(viewId);
  const field = table?.getFieldByFieldId?.(fieldId);
  const api = ed?.getBehaviorApi?.();
  const out = {ok: false, alreadyExists: false, beforeOptions: [], afterOptions: [], newOption: null, result: null, error: null};
  try {
    if (!app || !ed || !core || !table || !view || !field || !api) throw new Error('runtime object missing');
    if (typeof api.setFieldAttributes !== 'function') throw new Error('setFieldAttributes not available');
    if (app.getDidEditable?.() !== true) throw new Error('page is not editable');
    const fieldIds = view?.getVisibleFieldIds?.() || [];
    const recordIds = view?.getDisplayedRecordIds?.() || [];
    if (JSON.stringify(fieldIds) !== JSON.stringify(expectedFieldIds)) throw new Error('visible fields changed: ' + JSON.stringify(fieldIds));
    if (JSON.stringify(recordIds) !== JSON.stringify(expectedRecordIds)) throw new Error('displayed records changed: ' + JSON.stringify(recordIds));
    const perm = core.permissionService?.getPermissionStatus?.('canEditField', {tableId, viewId, fieldId});
    if (perm !== true) throw new Error('canEditField is not true: ' + JSON.stringify(perm));
    const beforeProp = safeClone(field.getProperty?.() || {});
    const beforeOptions = beforeProp.options || [];
    out.beforeOptions = beforeOptions;
    const existing = beforeOptions.find((option) => normalizeOptionText(option.text) === normalizeOptionText(optionText));
    if (existing) {
      out.ok = true;
      out.alreadyExists = true;
      out.newOption = existing;
      out.afterOptions = beforeOptions;
      return safeClone(out);
    }
    const existingIds = new Set(beforeOptions.map((option) => option.id));
    const chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
    let optionId = '';
    for (let tries = 0; tries < 100; tries++) {
      optionId = 'o' + Array.from({length: 5}, () => chars[Math.floor(Math.random() * chars.length)]).join('');
      if (!existingIds.has(optionId)) break;
    }
    if (!optionId || existingIds.has(optionId)) throw new Error('failed to create unique option id');
    const newOption = {id: optionId, text: optionText, style};
    out.newOption = newOption;
    const newProperty = {...beforeProp, options: [...beforeOptions, newOption]};
    const raw = await api.setFieldAttributes({
      tableId,
      viewId,
      fieldId,
      delta: {type: field.getType?.(), property: newProperty}
    });
    out.result = safeClone(raw);
    for (let i = 0; i < 60; i++) {
      await new Promise((resolve) => setTimeout(resolve, 250));
      const options = safeClone(table.getFieldByFieldId?.(fieldId)?.getProperty?.()?.options || []);
      if (options.some((option) => normalizeOptionText(option.text) === normalizeOptionText(optionText))) {
        out.ok = true;
        out.afterOptions = options;
        return safeClone(out);
      }
    }
    out.afterOptions = safeClone(table.getFieldByFieldId?.(fieldId)?.getProperty?.()?.options || []);
    throw new Error('option not visible after setFieldAttributes');
  } catch (e) {
    out.error = String(e?.stack || e?.message || e);
  }
  return safeClone(out);
}
"""


class WebSmartsheetError(RuntimeError):
    """Raised when a safe Web smartsheet operation fails."""


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def read_json_file(path: Path) -> Any:
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "utf-16le", "utf-8"):
        try:
            return json.loads(data.decode(enc))
        except Exception:
            continue
    raise WebSmartsheetError(f"cannot decode JSON file: {path}")


def write_json_file(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_profile_dir(profile_dir: str) -> Path:
    path = Path(profile_dir)
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def cdp_port(cdp_url: str) -> int:
    parsed = urlparse(cdp_url)
    if parsed.port:
        return int(parsed.port)
    return 443 if parsed.scheme == "https" else 80


def cdp_available(cdp_url: str, timeout: float = 1.0) -> bool:
    try:
        with urlopen(cdp_url.rstrip("/") + "/json/version", timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def find_chrome(chrome_path: Optional[str] = None) -> str:
    if chrome_path:
        p = Path(chrome_path)
        if p.exists():
            return str(p)
        found = shutil.which(chrome_path)
        if found:
            return found
        raise WebSmartsheetError(f"chrome executable not found: {chrome_path}")
    candidates: List[Path] = []
    for env_name in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(Path(base) / "Google/Chrome/Application/chrome.exe")
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    found = shutil.which("chrome.exe") or shutil.which("chrome")
    if found:
        return found
    raise WebSmartsheetError("chrome executable not found; pass --chrome-path")


def launch_fixed_profile_browser(
    cdp_url: str,
    profile_dir: str,
    start_url: str,
    chrome_path: Optional[str],
    wait_seconds: float,
    headless: bool = False,
) -> Dict[str, Any]:
    profile = resolve_profile_dir(profile_dir)
    profile.mkdir(parents=True, exist_ok=True)
    if cdp_available(cdp_url):
        return {
            "ok": True,
            "already_running": True,
            "cdp_url": cdp_url,
            "profile_dir": str(profile),
            "headless_requested": headless,
            "headless_applied": False,
            "note": "existing CDP browser reused; --headless only applies when launching a new browser",
        }

    chrome = find_chrome(chrome_path)
    args = [
        chrome,
        f"--remote-debugging-port={cdp_port(cdp_url)}",
        f"--user-data-dir={profile}",
    ]
    if headless:
        args.extend(["--headless=new", "--disable-gpu", "--window-size=1600,1000"])
    args.append(start_url)
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creationflags)

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if cdp_available(cdp_url):
            return {
                "ok": True,
                "already_running": False,
                "cdp_url": cdp_url,
                "profile_dir": str(profile),
                "chrome": chrome,
                "start_url": start_url,
                "headless": headless,
            }
        time.sleep(0.5)
    raise WebSmartsheetError(
        f"browser launched with fixed profile but CDP not ready: {cdp_url}, profile={profile}"
    )


def parse_csv(value: str) -> List[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def column_name(col_index: int) -> str:
    if col_index < 0:
        raise WebSmartsheetError(f"invalid column index: {col_index}")
    name = ""
    col = col_index + 1
    while col:
        col, rem = divmod(col - 1, 26)
        name = chr(ord("A") + rem) + name
    return name


def column_index(col_name: str) -> int:
    token = col_name.strip().upper()
    if not token or not token.isalpha():
        raise WebSmartsheetError(f"invalid column name: {col_name}")
    out = 0
    for ch in token:
        out = out * 26 + (ord(ch) - ord("A") + 1)
    return out - 1


def parse_cell_ref(cell: str) -> Tuple[int, int, str]:
    token = cell.strip().upper()
    letters = "".join(ch for ch in token if ch.isalpha())
    digits = "".join(ch for ch in token if ch.isdigit())
    if not letters or not digits or token != letters + digits:
        raise WebSmartsheetError(f"invalid A1 cell reference: {cell}")
    row_index = int(digits) - 1
    col_index = column_index(letters)
    if row_index < 0:
        raise WebSmartsheetError(f"invalid row in cell reference: {cell}")
    return row_index, col_index, f"{letters}{row_index + 1}"


def sheet_cell_value(snapshot: Dict[str, Any], row_index: int, col_index: int) -> str:
    values = snapshot.get("values") or []
    if row_index >= len(values) or col_index >= len(values[row_index]):
        raise WebSmartsheetError(
            f"cell {column_name(col_index)}{row_index + 1} is outside "
            f"{snapshot.get('rowCount')}x{snapshot.get('colCount')} sheet"
        )
    return str(values[row_index][col_index] or "")


def diff_sheet_values(before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, Any]]:
    before_values = before.get("values") or []
    after_values = after.get("values") or []
    rows = max(len(before_values), len(after_values))
    cols = max(int(before.get("colCount") or 0), int(after.get("colCount") or 0))
    diffs: List[Dict[str, Any]] = []
    for row_index in range(rows):
        before_row = before_values[row_index] if row_index < len(before_values) else []
        after_row = after_values[row_index] if row_index < len(after_values) else []
        for col_index in range(cols):
            old = str(before_row[col_index] or "") if col_index < len(before_row) else ""
            new = str(after_row[col_index] or "") if col_index < len(after_row) else ""
            if old != new:
                diffs.append(
                    {
                        "rowIndex": row_index,
                        "colIndex": col_index,
                        "cell": f"{column_name(col_index)}{row_index + 1}",
                        "before": old,
                        "after": new,
                    }
                )
    return diffs


def field_title_map(snapshot: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for fid, detail in (snapshot.get("fieldDetails") or {}).items():
        title = detail.get("title")
        if title:
            out[title] = fid
    return out


def resolve_field_id(snapshot: Dict[str, Any], key: str) -> str:
    if key in (snapshot.get("fieldDetails") or {}):
        return key
    title_map = field_title_map(snapshot)
    if key in title_map:
        return title_map[key]
    raise WebSmartsheetError(f"unknown field: {key}")


def option_text_to_id(snapshot: Dict[str, Any], field_id: str, text: str) -> str:
    def norm(value: Any) -> str:
        return str(value or "").replace("\u200b", "").strip()

    detail = (snapshot.get("fieldDetails") or {}).get(field_id) or {}
    options = ((detail.get("property") or {}).get("options")) or []
    for option in options:
        if option.get("id") == text or norm(option.get("text")) == norm(text):
            return option.get("id")
    raise WebSmartsheetError(f"option not found for field {field_id}: {text}")


def local_date_to_ms(value: str, tz_name: str) -> int:
    if value.isdigit():
        return int(value)
    dt: Optional[_dt.datetime] = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = _dt.datetime.strptime(value, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        raise WebSmartsheetError(f"date must be YYYY-MM-DD, YYYY-MM-DD HH:MM:SS, or millisecond timestamp: {value}")
    if ZoneInfo is None:
        tz = _dt.timezone(_dt.timedelta(hours=8))
    else:
        tz = ZoneInfo(tz_name)
    dt = dt.replace(tzinfo=tz)
    return int(dt.timestamp() * 1000)


def normalize_value(snapshot: Dict[str, Any], field_id: str, value: Any, tz_name: str) -> Any:
    if isinstance(value, dict) and "raw" in value:
        return value["raw"]
    detail = (snapshot.get("fieldDetails") or {}).get(field_id) or {}
    field_type = detail.get("type")
    # Runtime field type values observed in the Web app:
    # 1 text, 2 number, 4 date, 7 user, 17 single select.
    if field_type == 1:
        if isinstance(value, list):
            return value
        return [dict(TEXT_NODE, text=str(value))]
    if field_type == 17:
        if isinstance(value, list):
            return value
        return [option_text_to_id(snapshot, field_id, str(value))]
    if field_type == 2:
        if value is None or value == "":
            return None
        return float(value) if isinstance(value, str) and "." in value else int(value)
    if field_type == 4:
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            return int(value)
        return local_date_to_ms(str(value), tz_name)
    if field_type == 7:
        if isinstance(value, list):
            return value
        raise WebSmartsheetError(
            f"user field {field_id} must use raw runtime value or copy_format_from; direct names are unsafe"
        )
    return value


def build_insert_cell_value(
    snapshot: Dict[str, Any], spec: Dict[str, Any], tz_name: str
) -> Tuple[str, Dict[str, Any]]:
    record_map = snapshot.get("recordMap") or {}
    client_key = spec.get("client_key") or spec.get("clientKey") or spec.get("marker") or ""
    cell_value: Dict[str, Any] = {}
    copy_from = spec.get("copy_format_from") or spec.get("copyFormatFrom")
    if copy_from:
        source = record_map.get(copy_from)
        if not source:
            raise WebSmartsheetError(f"copy_format_from record not found: {copy_from}")
        for fid, cell in source.items():
            if isinstance(cell, dict) and "value" in cell:
                cell_value[fid] = copy.deepcopy(cell["value"])
    values = spec.get("values") or {}
    for key, value in values.items():
        fid = resolve_field_id(snapshot, key)
        cell_value[fid] = normalize_value(snapshot, fid, value, tz_name)
    if not client_key:
        client_key = json.dumps(values, ensure_ascii=False)[:80]
    return client_key, cell_value


def build_update_delta(snapshot: Dict[str, Any], specs: List[Dict[str, Any]], tz_name: str) -> Dict[str, Any]:
    record_map = snapshot.get("recordMap") or {}
    delta: Dict[str, Any] = {}
    for spec in specs:
        record_id = spec.get("record_id") or spec.get("recordId")
        if not record_id:
            raise WebSmartsheetError("update spec missing record_id")
        if record_id not in record_map:
            raise WebSmartsheetError(f"record not found in backup: {record_id}")
        values = spec.get("values") or {}
        if not values:
            raise WebSmartsheetError(f"update spec has no values: {record_id}")
        delta[record_id] = {}
        for key, value in values.items():
            fid = resolve_field_id(snapshot, key)
            delta[record_id][fid] = {"value": normalize_value(snapshot, fid, value, tz_name)}
    return delta


def friendly_records(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    details = snapshot.get("fieldDetails") or {}
    option_lookup: Dict[str, Dict[str, str]] = {}
    for fid, detail in details.items():
        option_lookup[fid] = {
            opt.get("id"): opt.get("text")
            for opt in ((detail.get("property") or {}).get("options") or [])
            if opt.get("id")
        }
    rows = []
    for idx, rid in enumerate(snapshot.get("recordIds") or [], start=1):
        raw = (snapshot.get("recordMap") or {}).get(rid) or {}
        values: Dict[str, Any] = {}
        for fid in snapshot.get("fieldIds") or []:
            title = (details.get(fid) or {}).get("title") or fid
            cell = raw.get(fid)
            if not cell:
                values[title] = None
                continue
            value = cell.get("value")
            ftype = (details.get(fid) or {}).get("type")
            if ftype == 1 and isinstance(value, list):
                values[title] = "".join(str(x.get("text", "")) for x in value if isinstance(x, dict))
            elif ftype == 17 and isinstance(value, list):
                values[title] = [option_lookup.get(fid, {}).get(x, x) for x in value]
            else:
                values[title] = value
        rows.append({"row": idx, "record_id": rid, "values": values})
    return rows


async def get_page(playwright, cdp_url: str, url_fragment: str):
    browser = await playwright.chromium.connect_over_cdp(cdp_url)
    pages = [pg for ctx in browser.contexts for pg in ctx.pages]
    for page in pages:
        if "doc.weixin.qq.com/smartsheet" in (page.url or "") and url_fragment in (page.url or ""):
            return browser, page
    raise WebSmartsheetError(f"target smartsheet page not found in CDP browser: {url_fragment}")


async def get_sheet_page(playwright, cdp_url: str, url_fragment: str):
    browser = await playwright.chromium.connect_over_cdp(cdp_url)
    pages = [pg for ctx in browser.contexts for pg in ctx.pages]
    for page in pages:
        if "doc.weixin.qq.com/sheet" in (page.url or "") and url_fragment in (page.url or ""):
            return browser, page
    raise WebSmartsheetError(f"target ordinary sheet page not found in CDP browser: {url_fragment}")


async def open_page(playwright, cdp_url: str, target_url: str, wait_seconds: float) -> Dict[str, Any]:
    browser = await playwright.chromium.connect_over_cdp(cdp_url)
    context = browser.contexts[0] if browser.contexts else await browser.new_context()
    existing = [pg for ctx in browser.contexts for pg in ctx.pages if target_url in (pg.url or "")]
    page = existing[0] if existing else await context.new_page()
    if not existing:
        await page.goto(target_url, wait_until="domcontentloaded", timeout=int(wait_seconds * 1000))
    return {"ok": True, "url": page.url, "title": await page.title()}


async def capture_snapshot(page, table_id: str, view_id: str) -> Dict[str, Any]:
    snap = await page.evaluate(SNAPSHOT_JS, {"tableId": table_id, "viewId": view_id})
    if not snap.get("fieldIds"):
        raise WebSmartsheetError("snapshot has no fields; check table/view id or page state")
    return snap


def backup_path(out_dir: Path, label: str) -> Path:
    safe_label = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in label).strip("-")
    return out_dir / f"{now_stamp()}-{safe_label or 'snapshot'}.json"


async def backup(page, table_id: str, view_id: str, out_dir: Path, label: str) -> Tuple[Path, Dict[str, Any]]:
    snap = await capture_snapshot(page, table_id, view_id)
    path = backup_path(out_dir, label)
    write_json_file(path, snap)
    return path, snap


async def capture_sheet_snapshot(page) -> Dict[str, Any]:
    snap = await page.evaluate(SHEET_SNAPSHOT_JS)
    if not snap.get("sheetId"):
        raise WebSmartsheetError("ordinary sheet snapshot has no sheetId; check page state")
    return snap


async def sheet_backup(page, out_dir: Path, label: str) -> Tuple[Path, Dict[str, Any]]:
    snap = await capture_sheet_snapshot(page)
    path = backup_path(out_dir, label)
    write_json_file(path, snap)
    return path, snap


def ensure_yes(args: argparse.Namespace) -> None:
    if not getattr(args, "yes", False):
        raise WebSmartsheetError("write operation requires --yes after explicit human confirmation")


def maybe_auto_start_browser(args: argparse.Namespace) -> Optional[Dict[str, Any]]:
    if getattr(args, "auto_start_browser", False):
        return launch_fixed_profile_browser(
            args.cdp_url,
            args.profile_dir,
            args.start_url,
            args.chrome_path,
            args.wait_seconds,
            getattr(args, "headless", False),
        )
    return None


async def cmd_ensure_browser(args: argparse.Namespace) -> Dict[str, Any]:
    return launch_fixed_profile_browser(
        args.cdp_url,
        args.profile_dir,
        args.start_url,
        args.chrome_path,
        args.wait_seconds,
        getattr(args, "headless", False),
    )


async def cmd_open_page(args: argparse.Namespace) -> Dict[str, Any]:
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        return await open_page(p, args.cdp_url, args.target_url, args.wait_seconds)


async def cmd_snapshot(args: argparse.Namespace) -> Dict[str, Any]:
    from playwright.async_api import async_playwright

    browser_state = maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_page(p, args.cdp_url, args.url_fragment)
        path, snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), args.label)
    result = {
        "ok": True,
        "backup": str(path),
        "record_count": len(snap.get("recordIds") or []),
        "field_ids": snap.get("fieldIds"),
    }
    if browser_state:
        result["browser"] = browser_state
    if args.friendly:
        result["records"] = friendly_records(snap)
    return result


def sheet_preview(snapshot: Dict[str, Any], max_rows: int, max_cols: int) -> List[List[str]]:
    values = snapshot.get("values") or []
    return [
        [str(value or "") for value in row[:max_cols]]
        for row in values[:max_rows]
    ]


async def cmd_sheet_snapshot(args: argparse.Namespace) -> Dict[str, Any]:
    from playwright.async_api import async_playwright

    browser_state = maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_sheet_page(p, args.cdp_url, args.url_fragment)
        await page.wait_for_function(
            "window.SpreadsheetApp && window.SpreadsheetApp.workbook && window.SpreadsheetApp.workbook.activeSheet",
            timeout=int(args.wait_seconds * 1000),
        )
        path, snap = await sheet_backup(page, Path(args.out_dir), args.label)
    result = {
        "ok": True,
        "backup": str(path),
        "title": snap.get("title"),
        "sheet_id": snap.get("sheetId"),
        "sheet_name": snap.get("sheetName"),
        "row_count": snap.get("rowCount"),
        "col_count": snap.get("colCount"),
        "non_empty_count": snap.get("nonEmptyCount"),
        "last_non_empty": snap.get("lastNonEmpty"),
        "preview": sheet_preview(snap, args.preview_rows, args.preview_cols),
    }
    if browser_state:
        result["browser"] = browser_state
    return result


async def cmd_sheet_set_cell(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_yes(args)
    row_index, col_index, a1 = parse_cell_ref(args.cell)
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_sheet_page(p, args.cdp_url, args.url_fragment)
        await page.wait_for_function(
            "window.SpreadsheetApp && window.SpreadsheetApp.workbook && window.SpreadsheetApp.workbook.activeSheet",
            timeout=int(args.wait_seconds * 1000),
        )
        before_path, before = await sheet_backup(page, Path(args.out_dir), f"before-set-cell-{a1}")
        current = sheet_cell_value(before, row_index, col_index)
        if args.expect_current is not None and current != args.expect_current:
            raise WebSmartsheetError(
                f"{a1} current value mismatch: expected {args.expect_current!r}, got {current!r}; "
                f"backup={before_path}"
            )
        if args.expect_current is None and current and not args.allow_overwrite:
            raise WebSmartsheetError(
                f"{a1} is not empty; refuse to overwrite without --expect-current or --allow-overwrite; "
                f"current={current!r}, backup={before_path}"
            )
        if args.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "before_backup": str(before_path),
                "cell": a1,
                "current": current,
                "new_value": args.value,
            }
        result = await page.evaluate(
            SHEET_SET_CELL_JS,
            {
                "rowIndex": row_index,
                "colIndex": col_index,
                "value": args.value,
                "expectedSheetId": before.get("sheetId"),
            },
        )
        if not result.get("ok"):
            raise WebSmartsheetError(result.get("error") or "sheet set cell failed")
        await page.wait_for_timeout(int(args.write_wait_seconds * 1000))
        after_path, after = await sheet_backup(page, Path(args.out_dir), f"after-set-cell-{a1}")
    diffs = diff_sheet_values(before, after)
    if not (
        len(diffs) == 1
        and diffs[0]["rowIndex"] == row_index
        and diffs[0]["colIndex"] == col_index
        and diffs[0]["after"] == args.value
    ):
        raise WebSmartsheetError(
            "unexpected visible diff after sheet-set-cell: "
            + json.dumps(diffs[:10], ensure_ascii=False)
            + f"; before={before_path}; after={after_path}"
        )
    return {
        "ok": True,
        "cell": a1,
        "before_value": current,
        "after_value": args.value,
        "before_backup": str(before_path),
        "after_backup": str(after_path),
        "diffs": diffs,
    }


async def cmd_sheet_clear_cell(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_yes(args)
    row_index, col_index, a1 = parse_cell_ref(args.cell)
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_sheet_page(p, args.cdp_url, args.url_fragment)
        await page.wait_for_function(
            "window.SpreadsheetApp && window.SpreadsheetApp.workbook && window.SpreadsheetApp.workbook.activeSheet",
            timeout=int(args.wait_seconds * 1000),
        )
        before_path, before = await sheet_backup(page, Path(args.out_dir), f"before-clear-cell-{a1}")
        current = sheet_cell_value(before, row_index, col_index)
        if args.expect_current is not None and current != args.expect_current:
            raise WebSmartsheetError(
                f"{a1} current value mismatch: expected {args.expect_current!r}, got {current!r}; "
                f"backup={before_path}"
            )
        if current and args.expect_current is None and not args.allow_clear_non_empty:
            raise WebSmartsheetError(
                f"{a1} is not empty; refuse to clear without --expect-current or --allow-clear-non-empty; "
                f"current={current!r}, backup={before_path}"
            )
        if args.dry_run:
            return {"ok": True, "dry_run": True, "before_backup": str(before_path), "cell": a1, "current": current}
        result = await page.evaluate(
            SHEET_CLEAR_CELL_JS,
            {
                "rowIndex": row_index,
                "colIndex": col_index,
                "expectedSheetId": before.get("sheetId"),
            },
        )
        if not result.get("ok"):
            raise WebSmartsheetError(result.get("error") or "sheet clear cell failed")
        await page.wait_for_timeout(int(args.write_wait_seconds * 1000))
        after_path, after = await sheet_backup(page, Path(args.out_dir), f"after-clear-cell-{a1}")
    diffs = diff_sheet_values(before, after)
    if current:
        ok_diff = (
            len(diffs) == 1
            and diffs[0]["rowIndex"] == row_index
            and diffs[0]["colIndex"] == col_index
            and diffs[0]["before"] == current
            and diffs[0]["after"] == ""
        )
    else:
        ok_diff = len(diffs) == 0
    if not ok_diff:
        raise WebSmartsheetError(
            "unexpected visible diff after sheet-clear-cell: "
            + json.dumps(diffs[:10], ensure_ascii=False)
            + f"; before={before_path}; after={after_path}"
        )
    return {
        "ok": True,
        "cell": a1,
        "before_value": current,
        "after_value": "",
        "before_backup": str(before_path),
        "after_backup": str(after_path),
        "diffs": diffs,
    }


async def cmd_add(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_yes(args)
    specs = read_json_file(Path(args.records_json))
    if not isinstance(specs, list):
        raise WebSmartsheetError("--records-json must contain a JSON list")
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_page(p, args.cdp_url, args.url_fragment)
        before_path, snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "before-add")
        records = []
        for spec in specs:
            client_key, cell_value = build_insert_cell_value(snap, spec, args.timezone)
            records.append({"clientKey": client_key, "cellValue": cell_value})
        if args.dry_run:
            return {"ok": True, "dry_run": True, "before_backup": str(before_path), "records": records}
        result = await page.evaluate(
            MUTATE_ADD_JS,
            {
                "tableId": args.table_id,
                "viewId": args.view_id,
                "expectedFieldIds": snap.get("fieldIds"),
                "expectedRecordIds": snap.get("recordIds"),
                "records": records,
            },
        )
        if not result.get("ok"):
            raise WebSmartsheetError(result.get("error") or "add failed")
        after_path, after_snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "after-add")
    return {
        "ok": True,
        "before_backup": str(before_path),
        "after_backup": str(after_path),
        "inserted": result.get("inserted"),
        "record_count_after": len(after_snap.get("recordIds") or []),
    }


async def cmd_update(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_yes(args)
    specs = read_json_file(Path(args.updates_json))
    if not isinstance(specs, list):
        raise WebSmartsheetError("--updates-json must contain a JSON list")
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_page(p, args.cdp_url, args.url_fragment)
        before_path, snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "before-update")
        records_delta = build_update_delta(snap, specs, args.timezone)
        if args.dry_run:
            return {"ok": True, "dry_run": True, "before_backup": str(before_path), "recordsDelta": records_delta}
        result = await page.evaluate(
            MUTATE_UPDATE_JS,
            {
                "tableId": args.table_id,
                "viewId": args.view_id,
                "expectedFieldIds": snap.get("fieldIds"),
                "expectedRecordIds": snap.get("recordIds"),
                "recordsDelta": records_delta,
            },
        )
        if not result.get("ok"):
            raise WebSmartsheetError(result.get("error") or "update failed")
        after_path, after_snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "after-update")
    return {
        "ok": True,
        "before_backup": str(before_path),
        "after_backup": str(after_path),
        "updated_record_ids": list(records_delta.keys()),
        "record_count_after": len(after_snap.get("recordIds") or []),
    }


async def cmd_delete(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_yes(args)
    record_ids = parse_csv(args.record_ids)
    if not record_ids:
        raise WebSmartsheetError("--record-ids is empty")
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_page(p, args.cdp_url, args.url_fragment)
        before_path, snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "before-delete")
        missing = [rid for rid in record_ids if rid not in (snap.get("recordMap") or {})]
        if missing:
            raise WebSmartsheetError(f"record ids not found in backup: {missing}")
        if not args.allow_non_empty:
            non_empty = [rid for rid in record_ids if (snap.get("recordMap") or {}).get(rid)]
            if non_empty:
                raise WebSmartsheetError(
                    "refuse to delete non-empty records without --allow-non-empty: " + ",".join(non_empty)
                )
        if args.dry_run:
            return {"ok": True, "dry_run": True, "before_backup": str(before_path), "record_ids": record_ids}
        result = await page.evaluate(
            MUTATE_DELETE_JS,
            {
                "tableId": args.table_id,
                "viewId": args.view_id,
                "expectedFieldIds": snap.get("fieldIds"),
                "expectedRecordIds": snap.get("recordIds"),
                "recordIdsToDelete": record_ids,
                "allowNonEmpty": bool(args.allow_non_empty),
            },
        )
        if not result.get("ok"):
            raise WebSmartsheetError(result.get("error") or "delete failed")
        after_path, after_snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "after-delete")
    return {
        "ok": True,
        "before_backup": str(before_path),
        "after_backup": str(after_path),
        "deleted_record_ids": record_ids,
        "record_count_after": len(after_snap.get("recordIds") or []),
    }


async def cmd_add_option(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_yes(args)
    from playwright.async_api import async_playwright

    maybe_auto_start_browser(args)
    async with async_playwright() as p:
        _, page = await get_page(p, args.cdp_url, args.url_fragment)
        before_path, snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "before-add-option")
        field_id = resolve_field_id(snap, args.field)
        detail = (snap.get("fieldDetails") or {}).get(field_id) or {}
        if detail.get("type") != 17:
            raise WebSmartsheetError(f"field is not single select: {args.field}/{field_id}")
        options = ((detail.get("property") or {}).get("options")) or []
        existing = [
            option
            for option in options
            if str(option.get("text") or "").replace("\u200b", "").strip()
            == args.option_text.replace("\u200b", "").strip()
            or option.get("id") == args.option_text
        ]
        if args.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "before_backup": str(before_path),
                "field_id": field_id,
                "already_exists": bool(existing),
                "existing": existing,
                "option_text": args.option_text,
                "style": args.style,
            }
        result = await page.evaluate(
            MUTATE_ADD_OPTION_JS,
            {
                "tableId": args.table_id,
                "viewId": args.view_id,
                "fieldId": field_id,
                "expectedFieldIds": snap.get("fieldIds"),
                "expectedRecordIds": snap.get("recordIds"),
                "optionText": args.option_text,
                "style": args.style,
            },
        )
        if not result.get("ok"):
            raise WebSmartsheetError(result.get("error") or "add option failed")
        after_path, after_snap = await backup(page, args.table_id, args.view_id, Path(args.out_dir), "after-add-option")
    return {
        "ok": True,
        "before_backup": str(before_path),
        "after_backup": str(after_path),
        "field_id": field_id,
        "already_exists": result.get("alreadyExists"),
        "new_option": result.get("newOption"),
        "record_count_after": len(after_snap.get("recordIds") or []),
    }


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cdp-url", default=CDP_URL_DEFAULT, help="Chrome DevTools URL for the logged-in browser")
    parser.add_argument("--url-fragment", required=True, help="Unique fragment of the target smartsheet URL/doc id")
    parser.add_argument("--table-id", default=TABLE_ID_DEFAULT)
    parser.add_argument("--view-id", default=VIEW_ID_DEFAULT)
    parser.add_argument("--out-dir", default=".tmp/smartsheet-web-backups")
    parser.add_argument("--auto-start-browser", action="store_true", help="Start Chrome with the fixed profile if CDP is not active")
    parser.add_argument("--profile-dir", default=PROFILE_DIR_DEFAULT, help="Fixed browser profile directory")
    parser.add_argument("--chrome-path", default=None, help="Optional chrome.exe path")
    parser.add_argument("--start-url", default=START_URL_DEFAULT, help="URL to open when auto-starting Chrome")
    parser.add_argument("--wait-seconds", type=float, default=15.0, help="Seconds to wait for CDP after launching Chrome")
    parser.add_argument("--headless", action="store_true", help="Launch Chrome in headless mode when auto-starting")


def add_sheet_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cdp-url", default=CDP_URL_DEFAULT, help="Chrome DevTools URL for the logged-in browser")
    parser.add_argument("--url-fragment", required=True, help="Unique fragment of the target ordinary /sheet/ URL/doc id")
    parser.add_argument("--out-dir", default=".tmp/sheet-web-backups")
    parser.add_argument("--auto-start-browser", action="store_true", help="Start Chrome with the fixed profile if CDP is not active")
    parser.add_argument("--profile-dir", default=PROFILE_DIR_DEFAULT, help="Fixed browser profile directory")
    parser.add_argument("--chrome-path", default=None, help="Optional chrome.exe path")
    parser.add_argument("--start-url", default=START_URL_DEFAULT, help="URL to open when auto-starting Chrome")
    parser.add_argument("--wait-seconds", type=float, default=15.0, help="Seconds to wait for CDP/runtime")
    parser.add_argument("--headless", action="store_true", help="Launch Chrome in headless mode when auto-starting")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Safe Web-runtime CRUD for Enterprise WeChat smartsheets and ordinary sheets")
    sub = parser.add_subparsers(dest="command", required=True)

    p_browser = sub.add_parser("ensure-browser", help="Start or check the fixed-profile browser")
    p_browser.add_argument("--cdp-url", default=CDP_URL_DEFAULT)
    p_browser.add_argument("--profile-dir", default=PROFILE_DIR_DEFAULT)
    p_browser.add_argument("--chrome-path", default=None)
    p_browser.add_argument("--start-url", default=START_URL_DEFAULT)
    p_browser.add_argument("--wait-seconds", type=float, default=15.0)
    p_browser.add_argument("--headless", action="store_true", help="Launch Chrome in headless mode")

    p_open = sub.add_parser("open-page", help="Open a WeCom/Tencent Docs URL in the fixed-profile browser")
    p_open.add_argument("--cdp-url", default=CDP_URL_DEFAULT)
    p_open.add_argument("--target-url", required=True)
    p_open.add_argument("--auto-start-browser", action="store_true")
    p_open.add_argument("--profile-dir", default=PROFILE_DIR_DEFAULT)
    p_open.add_argument("--chrome-path", default=None)
    p_open.add_argument("--start-url", default=START_URL_DEFAULT)
    p_open.add_argument("--wait-seconds", type=float, default=20.0)
    p_open.add_argument("--headless", action="store_true", help="Launch Chrome in headless mode when auto-starting")

    p_snapshot = sub.add_parser("snapshot", help="Read and back up current Web runtime data")
    add_common(p_snapshot)
    p_snapshot.add_argument("--label", default="snapshot")
    p_snapshot.add_argument("--friendly", action="store_true", help="Print friendly records in command output")

    p_sheet_snapshot = sub.add_parser("sheet-snapshot", help="Read and back up an ordinary /sheet/ workbook grid")
    add_sheet_common(p_sheet_snapshot)
    p_sheet_snapshot.add_argument("--label", default="sheet-snapshot")
    p_sheet_snapshot.add_argument("--preview-rows", type=int, default=15)
    p_sheet_snapshot.add_argument("--preview-cols", type=int, default=12)

    p_sheet_set = sub.add_parser("sheet-set-cell", help="Set one ordinary /sheet/ cell after mandatory backup")
    add_sheet_common(p_sheet_set)
    p_sheet_set.add_argument("--cell", required=True, help="A1 cell reference, for example Y195")
    p_sheet_set.add_argument("--value", required=True)
    p_sheet_set.add_argument("--expect-current", default=None, help="Expected current value before writing")
    p_sheet_set.add_argument("--allow-overwrite", action="store_true", help="Allow overwriting a non-empty cell without --expect-current")
    p_sheet_set.add_argument("--write-wait-seconds", type=float, default=2.0)
    p_sheet_set.add_argument("--yes", action="store_true")
    p_sheet_set.add_argument("--dry-run", action="store_true")

    p_sheet_clear = sub.add_parser("sheet-clear-cell", help="Clear one ordinary /sheet/ cell after mandatory backup")
    add_sheet_common(p_sheet_clear)
    p_sheet_clear.add_argument("--cell", required=True, help="A1 cell reference, for example Y195")
    p_sheet_clear.add_argument("--expect-current", default=None, help="Expected current value before clearing")
    p_sheet_clear.add_argument("--allow-clear-non-empty", action="store_true", help="Allow clearing a non-empty cell without --expect-current")
    p_sheet_clear.add_argument("--write-wait-seconds", type=float, default=2.0)
    p_sheet_clear.add_argument("--yes", action="store_true")
    p_sheet_clear.add_argument("--dry-run", action="store_true")

    p_add = sub.add_parser("add", help="Add records through Web runtime after mandatory backup")
    add_common(p_add)
    p_add.add_argument("--records-json", required=True)
    p_add.add_argument("--timezone", default="Asia/Shanghai")
    p_add.add_argument("--yes", action="store_true")
    p_add.add_argument("--dry-run", action="store_true")

    p_update = sub.add_parser("update", help="Update records through Web runtime after mandatory backup")
    add_common(p_update)
    p_update.add_argument("--updates-json", required=True)
    p_update.add_argument("--timezone", default="Asia/Shanghai")
    p_update.add_argument("--yes", action="store_true")
    p_update.add_argument("--dry-run", action="store_true")

    p_delete = sub.add_parser("delete", help="Delete records through Web runtime after mandatory backup")
    add_common(p_delete)
    p_delete.add_argument("--record-ids", required=True, help="Comma-separated record ids")
    p_delete.add_argument("--allow-non-empty", action="store_true", help="Allow deleting non-empty records")
    p_delete.add_argument("--yes", action="store_true")
    p_delete.add_argument("--dry-run", action="store_true")

    p_add_option = sub.add_parser("add-option", help="Add a single-select option through Web runtime after mandatory backup")
    add_common(p_add_option)
    p_add_option.add_argument("--field", required=True, help="Single-select field title or field id")
    p_add_option.add_argument("--option-text", required=True)
    p_add_option.add_argument("--style", type=int, default=6)
    p_add_option.add_argument("--yes", action="store_true")
    p_add_option.add_argument("--dry-run", action="store_true")

    return parser


async def dispatch(args: argparse.Namespace) -> Dict[str, Any]:
    if args.command == "ensure-browser":
        return await cmd_ensure_browser(args)
    if args.command == "open-page":
        return await cmd_open_page(args)
    if args.command == "snapshot":
        return await cmd_snapshot(args)
    if args.command == "sheet-snapshot":
        return await cmd_sheet_snapshot(args)
    if args.command == "sheet-set-cell":
        return await cmd_sheet_set_cell(args)
    if args.command == "sheet-clear-cell":
        return await cmd_sheet_clear_cell(args)
    if args.command == "add":
        return await cmd_add(args)
    if args.command == "update":
        return await cmd_update(args)
    if args.command == "delete":
        return await cmd_delete(args)
    if args.command == "add-option":
        return await cmd_add_option(args)
    raise WebSmartsheetError(f"unknown command: {args.command}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(dispatch(args))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
