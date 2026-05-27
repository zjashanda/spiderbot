import json
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo


def preferred_headers(rows):
    leading = [
        "筛选创建人", "ID", "标题", "状态", "创建人", "创建人__key", "创建时间", "提出人", "提出人__key",
        "处理人", "处理人__key", "所属模块", "问题等级", "优先级", "线上问题类型",
        "更新时间", "完成时间", "计划上线日期", "是否挂起", "是否已知问题", "是否关联工单",
    ]
    headers, seen = [], set()
    for header in leading:
        if any(header in row for row in rows):
            headers.append(header)
            seen.add(header)
    for row in rows:
        for header in row:
            if header.startswith("__") or header in seen:
                continue
            headers.append(header)
            seen.add(header)
    return headers or ["提示"]


def normalize(value):
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    return json.dumps(value, ensure_ascii=False)


def export_xlsx(flat_json, output_xlsx):
    rows = json.loads(Path(flat_json).read_text(encoding="utf-8"))
    if not rows:
        rows = [{"提示": "未获取到数据"}]
    headers = preferred_headers(rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "线上问题"
    ws.append(headers)
    for row in rows:
        ws.append([normalize(row.get(header, "")) for header in headers])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="D9E2F3")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=ws.max_column):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = border

    for col_idx, header in enumerate(headers, 1):
        width = 48 if header in {"标题", "重现步骤", "原因分析", "修复细节", "备注"} else 18
        if "时间" in header or "日期" in header:
            width = 20
        if header.endswith("__key"):
            width = 16
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.sheet_view.showGridLines = False
    if ws.max_row >= 2:
        table = Table(displayName="DataTable", ref=f"A1:{get_column_letter(ws.max_column)}{ws.max_row}")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showColumnStripes=False)
        ws.add_table(table)

    summary = wb.create_sheet("说明")
    summary.append(["项目", "内容"])
    summary.append(["来源JSON", str(Path(flat_json).resolve())])
    summary.append(["导出行数", len(rows) if "提示" not in rows[0] else 0])
    summary.append(["生成文件", str(Path(output_xlsx).resolve())])
    for row in summary.iter_rows(min_row=1, max_row=summary.max_row, max_col=2):
        for cell in row:
            cell.border = border
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    summary["A1"].fill = header_fill
    summary["B1"].fill = header_fill
    summary["A1"].font = header_font
    summary["B1"].font = header_font
    summary.column_dimensions["A"].width = 16
    summary.column_dimensions["B"].width = 80
    summary.sheet_view.showGridLines = False

    output = Path(output_xlsx)
    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)

    check = load_workbook(output, read_only=True, data_only=True)
    sheet = check[check.sheetnames[0]]
    result = {"xlsx": str(output), "rows": sheet.max_row - 1, "cols": sheet.max_column}
    check.close()
    return result


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python export_xlsx.py <flat_json> <output.xlsx>")
    print(json.dumps(export_xlsx(sys.argv[1], sys.argv[2]), ensure_ascii=False, indent=2))
