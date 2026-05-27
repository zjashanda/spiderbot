#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Migrate iFlytek online-problem data into a WeCom smartsheet safely.

This orchestrates the bundled iFlytek readonly fetcher and the Web-runtime
WeCom smartsheet writer. Writes are opt-in via --execute and always use
fresh online backups plus duplicate checks by 问题单ID.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
FETCH_SCRIPT = SCRIPT_DIR / "fetch_iflytek_online_problem.js"
EXPORT_SCRIPT = SCRIPT_DIR / "export_iflytek_xlsx.py"
WECOM_SCRIPT = SCRIPT_DIR / "wecom_smartsheet_web.py"
DEFAULT_PROFILE_DIR = ".tmp/wecom-web-session"
DEFAULT_CDP_URL = "http://127.0.0.1:9223"
DEFAULT_CATEGORY = "线上问题"
DEFAULT_PROJECT = "核心研发平台语音群"
DEFAULT_TABLE_NAME = "问题单_算法处理中"

FIELD_PROBLEM_ID = "问题单ID"
FIELD_TITLE = "标题"
FIELD_STATUS = "状态"
FIELD_CREATED_AT = "提出时间"
FIELD_FINISHED_AT = "完成时间"
FIELD_PROPOSER = "提出人"
FIELD_HANDLER = "当前处理人"
FIELD_LINK = "问题单链接"


class MigrationError(RuntimeError):
    """Raised when the migration cannot proceed safely."""


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def run_command(cmd: List[str], *, cwd: Path, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    proc = subprocess.run(cmd, cwd=str(cwd), env=env, text=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise MigrationError(
            "command failed: "
            + " ".join(cmd[:3])
            + f" ...\nstdout:\n{proc.stdout[-2000:]}\nstderr:\n{proc.stderr[-2000:]}"
        )
    text = proc.stdout.strip()
    if not text:
        return {"ok": True, "stdout": ""}
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end >= start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    return {"ok": True, "stdout": text}


def get_windows_env(name: str) -> str:
    value = os.environ.get(name)
    if value:
        return value
    if os.name != "nt":
        return ""
    try:
        import winreg  # type: ignore

        locations = [
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ]
        for root, subkey in locations:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, name)
                    if value:
                        return str(value)
            except FileNotFoundError:
                continue
            except OSError:
                continue
    except Exception:
        return ""
    return ""


def build_iflytek_env() -> Dict[str, str]:
    env = os.environ.copy()
    for name in ("ixunfuser", "ixunfpwd", "ixunfproject"):
        value = get_windows_env(name)
        if value:
            env[name] = value
    missing = [name for name in ("ixunfuser", "ixunfpwd") if not env.get(name)]
    if missing:
        raise MigrationError("缺少讯飞登录环境变量：" + ",".join(missing))
    return env


def ensure_puppeteer_core(install: bool) -> Dict[str, Any]:
    temp_root = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") / "codex-puppeteer-core"
    module_dir = temp_root / "node_modules" / "puppeteer-core"
    if module_dir.exists():
        return {"ok": True, "installed": False, "module_dir": str(module_dir)}
    if not install:
        raise MigrationError(
            f"缺少 puppeteer-core：{module_dir}；请先加 --install-puppeteer 或手动 npm install --prefix {temp_root} puppeteer-core"
        )
    run_command(["npm", "install", "--prefix", str(temp_root), "puppeteer-core"], cwd=Path.cwd())
    return {"ok": True, "installed": True, "module_dir": str(module_dir)}


def parse_target(target_url: str, table_id: str, view_id: str) -> Tuple[str, str, str]:
    parsed = urlparse(target_url)
    doc_fragment = ""
    if parsed.path:
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] == "smartsheet":
            doc_fragment = parts[1]
    query = parse_qs(parsed.query)
    resolved_table = table_id or (query.get("tab") or [""])[0]
    resolved_view = view_id or (query.get("viewId") or [""])[0]
    if not doc_fragment:
        raise MigrationError("target URL 中未找到 /smartsheet/<docid>")
    if not resolved_table or not resolved_view:
        raise MigrationError("target URL 中缺少 tab/viewId，请补充 --table-id 与 --view-id")
    return doc_fragment, resolved_table, resolved_view


def normalize_option_text(value: Any) -> str:
    return str(value or "").replace("\u200b", "").strip()


def field_title_map(snapshot: Dict[str, Any]) -> Dict[str, str]:
    return {
        detail.get("title"): fid
        for fid, detail in (snapshot.get("fieldDetails") or {}).items()
        if detail.get("title")
    }


def select_options(snapshot: Dict[str, Any], field_title: str) -> Dict[str, str]:
    fid = field_title_map(snapshot).get(field_title)
    if not fid:
        return {}
    detail = (snapshot.get("fieldDetails") or {}).get(fid) or {}
    return {
        normalize_option_text(option.get("text")): option.get("id")
        for option in ((detail.get("property") or {}).get("options") or [])
        if option.get("id")
    }


def text_cell_value(cell: Optional[Dict[str, Any]]) -> str:
    if not cell:
        return ""
    value = cell.get("value")
    if isinstance(value, list):
        return "".join(str(item.get("text", "")) for item in value if isinstance(item, dict))
    return "" if value is None else str(value)


def select_cell_value(snapshot: Dict[str, Any], field_id: str, cell: Optional[Dict[str, Any]]) -> str:
    if not cell:
        return ""
    options = {
        option.get("id"): option.get("text")
        for option in (((snapshot.get("fieldDetails") or {}).get(field_id) or {}).get("property") or {}).get("options", [])
    }
    value = cell.get("value")
    if isinstance(value, list) and value:
        return normalize_option_text(options.get(value[0], value[0]))
    return ""


def url_cell_value(cell: Optional[Dict[str, Any]]) -> str:
    if not cell:
        return ""
    value = cell.get("value")
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict):
            return str(first.get("link") or first.get("text") or "")
    return ""


def date_cell_value(cell: Optional[Dict[str, Any]]) -> Optional[int]:
    if not cell:
        return None
    value = cell.get("value")
    if isinstance(value, (int, float)):
        return int(value)
    return None


def current_value(snapshot: Dict[str, Any], record_id: str, field_title: str) -> Any:
    title_map = field_title_map(snapshot)
    field_id = title_map.get(field_title)
    if not field_id:
        return None
    detail = (snapshot.get("fieldDetails") or {}).get(field_id) or {}
    cell = ((snapshot.get("recordMap") or {}).get(record_id) or {}).get(field_id)
    field_type = detail.get("type")
    if field_type == 1:
        return text_cell_value(cell)
    if field_type == 17:
        return select_cell_value(snapshot, field_id, cell)
    if field_type == 4:
        return date_cell_value(cell)
    if field_type == 8:
        return url_cell_value(cell)
    return (cell or {}).get("value")


def target_ids(snapshot: Dict[str, Any]) -> Dict[str, str]:
    title_map = field_title_map(snapshot)
    field_id = title_map.get(FIELD_PROBLEM_ID)
    if not field_id:
        raise MigrationError(f"目标表缺少字段：{FIELD_PROBLEM_ID}")
    out: Dict[str, str] = {}
    for record_id in snapshot.get("recordIds") or []:
        value = text_cell_value(((snapshot.get("recordMap") or {}).get(record_id) or {}).get(field_id)).strip()
        if value:
            out[value] = record_id
    return out


def parse_iflytek_time_ms(value: Any, tz_name: str) -> Optional[int]:
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if ZoneInfo is None:
        tz = _dt.timezone(_dt.timedelta(hours=8))
    else:
        tz = ZoneInfo(tz_name)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = _dt.datetime.strptime(text, fmt).replace(tzinfo=tz)
            return int(dt.timestamp() * 1000)
        except ValueError:
            continue
    return None


def build_problem_url(row: Dict[str, Any], problem_id: str) -> str:
    existing = str(row.get("__url") or row.get("问题单链接") or "").strip()
    if existing:
        return existing
    product_id = str(row.get("__productId") or row.get("productId") or "100255").strip()
    return f"https://one.iflytek.com/cloud-work/cyxt/panshi/problemIteration/problemDetail?productId={product_id}&flowType=2&id={problem_id}"


def map_iflytek_row(row: Dict[str, Any], args: argparse.Namespace) -> Optional[Dict[str, Any]]:
    problem_id = str(row.get("ID") or row.get("__id") or "").strip()
    if not problem_id:
        return None
    values: Dict[str, Any] = {
        FIELD_PROBLEM_ID: problem_id,
        FIELD_TITLE: str(row.get("标题") or "").strip(),
    }
    if args.status_mode == "fixed":
        values[FIELD_STATUS] = args.fixed_status
    elif args.status_mode == "source":
        status = str(row.get("状态") or "").strip()
        if status:
            values[FIELD_STATUS] = status

    created_ms = parse_iflytek_time_ms(row.get("创建时间") or row.get("提出时间"), args.timezone)
    if created_ms is not None:
        values[FIELD_CREATED_AT] = created_ms
    finished_ms = parse_iflytek_time_ms(row.get("完成时间") or row.get("关闭时间"), args.timezone)
    if finished_ms is not None:
        values[FIELD_FINISHED_AT] = finished_ms

    proposer = row.get("创建人") if args.proposer_source == "creator" else (row.get("提出人") or row.get("创建人"))
    if proposer:
        values[FIELD_PROPOSER] = str(proposer).strip()
    handler = row.get("处理人") or row.get("分析人") or row.get("解决人")
    if handler:
        values[FIELD_HANDLER] = str(handler).strip()
    elif normalize_option_text(row.get("状态")) in {"关闭", "已关闭"}:
        values[FIELD_HANDLER] = "已关闭"

    url = build_problem_url(row, problem_id)
    values[FIELD_LINK] = {"raw": [{"type": "url", "text": url, "link": url}]}
    return {"client_key": f"iflytek-{problem_id}", "values": values, "source": row}


def desired_compare_value(field_title: str, value: Any) -> Any:
    if isinstance(value, dict) and "raw" in value and field_title == FIELD_LINK:
        raw = value.get("raw") or []
        first = raw[0] if raw else {}
        return str(first.get("link") or first.get("text") or "")
    if field_title in {FIELD_STATUS, FIELD_PROPOSER, FIELD_HANDLER}:
        return normalize_option_text(value)
    return value


def diff_existing(snapshot: Dict[str, Any], record_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for field_title, desired in values.items():
        current = current_value(snapshot, record_id, field_title)
        expected = desired_compare_value(field_title, desired)
        if field_title in {FIELD_STATUS, FIELD_PROPOSER, FIELD_HANDLER}:
            if normalize_option_text(current) != normalize_option_text(expected):
                out[field_title] = desired
        elif current != expected:
            out[field_title] = desired
    return out


def missing_select_options(snapshot: Dict[str, Any], specs: Iterable[Dict[str, Any]]) -> Dict[str, List[str]]:
    missing: Dict[str, List[str]] = {}
    for field_title in (FIELD_STATUS, FIELD_PROPOSER, FIELD_HANDLER):
        known = select_options(snapshot, field_title)
        if not known:
            continue
        needed = []
        for spec in specs:
            value = spec.get("values", {}).get(field_title)
            if not value:
                continue
            norm = normalize_option_text(value)
            if norm and norm not in known and norm not in needed:
                needed.append(norm)
        if needed:
            missing[field_title] = needed
    return missing


def invoke_wecom(args: argparse.Namespace, command_args: List[str]) -> Dict[str, Any]:
    if getattr(args, "headless", False):
        commands_with_auto_start = {"open-page", "snapshot", "add", "update", "delete", "add-option", "ensure-browser"}
        if command_args and command_args[0] in commands_with_auto_start and "--headless" not in command_args:
            command_args = [*command_args, "--headless"]
    return run_command([sys.executable, str(WECOM_SCRIPT), *command_args], cwd=Path.cwd())


def snapshot_target(args: argparse.Namespace, doc_fragment: str, table_id: str, view_id: str, label: str) -> Dict[str, Any]:
    result = invoke_wecom(args, [
        "snapshot",
        "--auto-start-browser",
        "--profile-dir", args.profile_dir,
        "--cdp-url", args.cdp_url,
        "--url-fragment", doc_fragment,
        "--table-id", table_id,
        "--view-id", view_id,
        "--label", label,
    ])
    backup = Path(result["backup"])
    return {"command_result": result, "backup": str(backup), "snapshot": read_json(backup)}


def ensure_options(args: argparse.Namespace, doc_fragment: str, table_id: str, view_id: str,
                   missing: Dict[str, List[str]]) -> List[Dict[str, Any]]:
    results = []
    for field_title, values in missing.items():
        for option_text in values:
            results.append(invoke_wecom(args, [
                "add-option",
                "--auto-start-browser",
                "--profile-dir", args.profile_dir,
                "--cdp-url", args.cdp_url,
                "--url-fragment", doc_fragment,
                "--table-id", table_id,
                "--view-id", view_id,
                "--field", field_title,
                "--option-text", option_text,
                "--style", str(args.default_option_style),
                "--yes",
            ]))
    return results


def run_fetch(args: argparse.Namespace) -> Dict[str, Any]:
    ensure_puppeteer_core(args.install_puppeteer)
    env = build_iflytek_env()
    creators = args.creators or args.keyword
    if not creators:
        raise MigrationError("请提供 --keyword 或 --creators，例如 chuni2")
    project = args.project or env.get("ixunfproject") or DEFAULT_PROJECT
    fetch_result = run_command([
        "node",
        str(FETCH_SCRIPT),
        "--creators", creators,
        "--filter-key", args.filter_key,
        "--project", project,
    ], cwd=Path.cwd(), env=env)
    combined = Path(fetch_result["combinedFlatPath"])
    xlsx_path = combined.parent / f"online_problem_{args.filter_key}_{creators.replace(',', '_')}.xlsx"
    export_result = run_command([sys.executable, str(EXPORT_SCRIPT), str(combined), str(xlsx_path)], cwd=Path.cwd())
    fetch_result["xlsx"] = export_result.get("xlsx", str(xlsx_path))
    return fetch_result


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch iFlytek online problems and migrate them to WeCom smartsheet")
    parser.add_argument("--target-url", required=True, help="目标企业微信智能表链接，建议包含 tab 和 viewId")
    parser.add_argument("--table-id", default="", help="可选；默认从 target-url 的 tab 解析")
    parser.add_argument("--view-id", default="", help="可选；默认从 target-url 的 viewId 解析")
    parser.add_argument("--keyword", default="", help="平台数据关键字；线上问题默认按创建人账号筛选，如 chuni2")
    parser.add_argument("--creators", default="", help="创建人账号列表，逗号分隔；优先级高于 --keyword")
    parser.add_argument("--filter-key", default="creator", help="讯飞线上问题筛选字段，默认 creator")
    parser.add_argument("--category", default=DEFAULT_CATEGORY, choices=[DEFAULT_CATEGORY])
    parser.add_argument("--project", default="", help=f"讯飞项目名，默认 {DEFAULT_PROJECT} 或 ixunfproject")
    parser.add_argument("--profile-dir", default=DEFAULT_PROFILE_DIR)
    parser.add_argument("--cdp-url", default=DEFAULT_CDP_URL)
    parser.add_argument("--headless", action="store_true", help="Use headless Chrome when the fixed-profile browser is auto-started")
    parser.add_argument("--timezone", default="Asia/Shanghai")
    parser.add_argument("--status-mode", choices=["fixed", "source", "empty"], default="fixed")
    parser.add_argument("--fixed-status", default="待处理")
    parser.add_argument("--proposer-source", choices=["creator", "submitter"], default="creator")
    parser.add_argument("--ensure-select-options", action="store_true", help="写入前自动补齐缺失的单选项")
    parser.add_argument("--default-option-style", type=int, default=6)
    parser.add_argument("--update-existing", action="store_true", help="生成并执行已有问题单的字段同步更新")
    parser.add_argument("--execute", action="store_true", help="实际写入；默认只抓取、备份、生成计划和 dry-run")
    parser.add_argument("--install-puppeteer", action="store_true", help="缺少 puppeteer-core 时自动安装")
    parser.add_argument("--out-dir", default=".tmp/iflytek-wecom-migration")
    args = parser.parse_args(argv)

    if args.status_mode == "empty":
        args.fixed_status = ""

    try:
        doc_fragment, table_id, view_id = parse_target(args.target_url, args.table_id, args.view_id)
        stamp = now_stamp()
        out_dir = Path(args.out_dir) / stamp
        out_dir.mkdir(parents=True, exist_ok=True)

        open_result = invoke_wecom(args, [
            "open-page",
            "--auto-start-browser",
            "--profile-dir", args.profile_dir,
            "--cdp-url", args.cdp_url,
            "--target-url", args.target_url,
        ])
        fetch_result = run_fetch(args)
        rows = read_json(Path(fetch_result["combinedFlatPath"]))
        before = snapshot_target(args, doc_fragment, table_id, view_id, f"before-iflytek-migration-{stamp}")
        snapshot = before["snapshot"]
        existing_ids = target_ids(snapshot)

        mapped = [spec for spec in (map_iflytek_row(row, args) for row in rows) if spec]
        to_add = [spec for spec in mapped if str(spec["values"][FIELD_PROBLEM_ID]) not in existing_ids]
        updates = []
        if args.update_existing:
            for spec in mapped:
                problem_id = str(spec["values"][FIELD_PROBLEM_ID])
                record_id = existing_ids.get(problem_id)
                if not record_id:
                    continue
                diff = diff_existing(snapshot, record_id, spec["values"])
                if diff:
                    updates.append({"record_id": record_id, "values": diff, "problem_id": problem_id})

        missing = missing_select_options(snapshot, to_add + updates)
        option_results: List[Dict[str, Any]] = []
        if missing:
            if args.execute and args.ensure_select_options:
                option_results = ensure_options(args, doc_fragment, table_id, view_id, missing)
                before = snapshot_target(args, doc_fragment, table_id, view_id, f"after-ensure-options-{stamp}")
                snapshot = before["snapshot"]
                missing = missing_select_options(snapshot, to_add + updates)
            if missing:
                raise MigrationError("存在缺失单选项，未写入：" + json.dumps(missing, ensure_ascii=False))

        add_json = out_dir / "add_records.json"
        update_json = out_dir / "update_records.json"
        write_json(add_json, [{"client_key": spec["client_key"], "values": spec["values"]} for spec in to_add])
        write_json(update_json, [{"record_id": spec["record_id"], "values": spec["values"]} for spec in updates])

        dry_runs: Dict[str, Any] = {}
        write_results: Dict[str, Any] = {}
        if to_add:
            dry_runs["add"] = invoke_wecom(args, [
                "add",
                "--auto-start-browser",
                "--profile-dir", args.profile_dir,
                "--cdp-url", args.cdp_url,
                "--url-fragment", doc_fragment,
                "--table-id", table_id,
                "--view-id", view_id,
                "--records-json", str(add_json),
                "--dry-run",
                "--yes",
            ])
            if args.execute:
                write_results["add"] = invoke_wecom(args, [
                    "add",
                    "--auto-start-browser",
                    "--profile-dir", args.profile_dir,
                    "--cdp-url", args.cdp_url,
                    "--url-fragment", doc_fragment,
                    "--table-id", table_id,
                    "--view-id", view_id,
                    "--records-json", str(add_json),
                    "--yes",
                ])
        if updates:
            dry_runs["update"] = invoke_wecom(args, [
                "update",
                "--auto-start-browser",
                "--profile-dir", args.profile_dir,
                "--cdp-url", args.cdp_url,
                "--url-fragment", doc_fragment,
                "--table-id", table_id,
                "--view-id", view_id,
                "--updates-json", str(update_json),
                "--dry-run",
                "--yes",
            ])
            if args.execute:
                write_results["update"] = invoke_wecom(args, [
                    "update",
                    "--auto-start-browser",
                    "--profile-dir", args.profile_dir,
                    "--cdp-url", args.cdp_url,
                    "--url-fragment", doc_fragment,
                    "--table-id", table_id,
                    "--view-id", view_id,
                    "--updates-json", str(update_json),
                    "--yes",
                ])

        after = None
        if write_results:
            after = snapshot_target(args, doc_fragment, table_id, view_id, f"after-iflytek-migration-{stamp}")

        summary = {
            "ok": True,
            "executed": bool(args.execute),
            "target": {"doc_fragment": doc_fragment, "table_id": table_id, "view_id": view_id, "table_name": DEFAULT_TABLE_NAME},
            "open_result": open_result,
            "fetch": fetch_result,
            "fetched_rows": len(rows),
            "mapped_rows": len(mapped),
            "existing_problem_ids": len(existing_ids),
            "to_add_count": len(to_add),
            "to_update_count": len(updates),
            "skipped_existing_count": len(mapped) - len(to_add),
            "option_results": option_results,
            "before_backup": before["backup"],
            "after_backup": after["backup"] if after else None,
            "add_json": str(add_json),
            "update_json": str(update_json),
            "dry_runs": dry_runs,
            "write_results": write_results,
            "out_dir": str(out_dir),
        }
        write_json(out_dir / "migration_summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
