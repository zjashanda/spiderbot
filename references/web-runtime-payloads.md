# Web 运行时参数格式

本文件只描述已验证的 Web 方案。不要在这里补充 MCP、wedoc API 或 webhook 方案。

## 前置条件

- 浏览器已打开目标 `doc.weixin.qq.com/smartsheet` 页面。
- 浏览器已通过 CDP 暴露调试端口，例如 `127.0.0.1:9223`。
- 固定使用项目 profile：`.tmp\wecom-web-session`。不要临时更换 profile，否则可能需要重新扫码，且登录态/权限状态不一致。
- 页面里 `ContainerApp.getDidEditable()` 为 `true`。
- 企业微信账号必须对目标智能表有对应权限：读取用访问权限，新增/修改/删除/新增选项用编辑权限。
- 智能表目标链接必须是 `/smartsheet/`，最好携带 `tab` 和 `viewId`。
- 普通 `/sheet/` 只走 `sheet-snapshot`、`sheet-set-cell`、`sheet-clear-cell`，仅支持网格读取和单元格级写入/清空，不支持记录级迁移或行列结构操作。
- 讯飞迁移前，本机必须提前准备 `ixunfuser` 和 `ixunfpwd` 环境变量；不要把账号密码写入命令示例、plan 或结果文件。
- 写入前必须有在线备份；写入后必须复核备份。没有备份就不要写入。

## 操作前检查清单

收到迁移请求后，先逐项确认：

1. 用户给了企业微信智能表链接，且能解析出文档 ID、`tab`、`viewId`。
2. 用户给了讯飞平台数据关键字；默认按 `线上问题` 的创建人账号筛选。
3. 本机能读取 `ixunfuser`、`ixunfpwd`，但不输出变量值。
4. 固定 profile `.tmp\wecom-web-session` 可打开目标表；登录失效时让用户扫码恢复。
5. 目标表字段、单选项、记录 ID 已通过 `snapshot` 备份确认。
6. 写操作先 dry-run；用户明确执行后才传 `--execute` 或写入命令。
7. 写后再次 `snapshot`，对比记录数、字段顺序、目标字段变化和非目标字段变化。

## 备份恢复原则

- 智能表备份目录：`.tmp\smartsheet-web-backups`。
- 普通表备份目录：`.tmp\sheet-web-backups`。
- 迁移计划目录：`.tmp\iflytek-wecom-migration\<时间戳>`。
- 每次新增、修改、删除、新增单选项都要保留 `before_backup` 和 `after_backup`。
- 恢复时基于 `before_backup` 生成反向 update，只恢复异常字段；不要整表覆盖。
- 删除非空记录前必须记录用户确认的 `record_id`，否则只允许删除空记录。
- 复核发现异常时，停止后续操作并输出备份路径与差异摘要。

## 固定 Profile 启动接口

先检查或启动固定 profile：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py ensure-browser `
  --profile-dir .tmp\wecom-web-session `
  --cdp-url http://127.0.0.1:9223 `
  --start-url https://doc.weixin.qq.com/
```

`snapshot/add/update/delete/sheet-snapshot/sheet-set-cell/sheet-clear-cell` 可加：

```text
--auto-start-browser --profile-dir .tmp\wecom-web-session
```

这只会使用固定 profile，不应换成随机目录。

如果登录态已经保存在固定 profile，可以加 `--headless` 新启动无头 Chrome：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py ensure-browser `
  --profile-dir .tmp\wecom-web-session `
  --cdp-url http://127.0.0.1:9223 `
  --start-url https://doc.weixin.qq.com/ `
  --headless
```

注意：`--headless` 只在 CDP 未运行、脚本需要新启动 Chrome 时生效；如果已有可见浏览器占用 `127.0.0.1:9223`，会复用现有浏览器，不能自动变成无头。

## 普通 `/sheet/` 命令

普通表没有智能表的字段 ID 和记录 ID，默认只允许单元格级别操作。每个写入命令都会先备份完整网格，写后再次备份，并校验可见差异只发生在目标单元格。

只读：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py sheet-snapshot `
  --auto-start-browser `
  --profile-dir .tmp\wecom-web-session `
  --url-fragment "e3_xxx" `
  --headless
```

写入空白单元格：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py sheet-set-cell `
  --auto-start-browser `
  --profile-dir .tmp\wecom-web-session `
  --url-fragment "e3_xxx" `
  --cell X195 `
  --value "SPIDERBOT_TEST" `
  --yes `
  --headless
```

更新非空单元格必须提供期望旧值，防止覆盖错目标：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py sheet-set-cell `
  --url-fragment "e3_xxx" `
  --cell X195 `
  --expect-current "SPIDERBOT_TEST" `
  --value "SPIDERBOT_TEST_UPDATED" `
  --yes
```

清空自己写入的测试值：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py sheet-clear-cell `
  --url-fragment "e3_xxx" `
  --cell X195 `
  --expect-current "SPIDERBOT_TEST_UPDATED" `
  --yes
```

不开放普通表行列删除、整行插入、整表粘贴、坐标点击或快捷键批量操作。

## add 的 records-json

顶层必须是数组。每个元素代表一条新增记录：

```json
[
  {
    "client_key": "human-readable-id",
    "copy_format_from": "r3iEll",
    "values": {
      "文本": "新增内容",
      "单选": "测试选项",
      "数字": 1447,
      "日期": "2026-05-25"
    }
  }
]
```

字段 key 可以用字段标题，也可以用字段 ID。

`copy_format_from` 可选。设置后脚本会先复制该记录所有已有字段的 Web 内部 `value`，再用 `values` 覆盖。这个方式适合人员字段，因为人员字段不能可靠地直接用姓名写入。

## update 的 updates-json

顶层必须是数组。每个元素包含目标 `record_id` 和要修改的字段：

```json
[
  {
    "record_id": "r3iEll",
    "values": {
      "日期": "2026-05-25"
    }
  }
]
```

脚本会将每个字段转换为 Web `setRangeRecord` 需要的：

```json
{
  "record_id": {
    "field_id": {
      "value": "normalized value"
    }
  }
}
```

## add-option 的单选项参数

只给单选字段新增选项，不修改任何记录：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py add-option `
  --auto-start-browser --profile-dir .tmp\wecom-web-session `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id HNP4QF `
  --view-id vBOLIW `
  --field "状态" `
  --option-text "待处理" `
  --style 6 `
  --yes
```

写入前后都会保存备份；若规范化文本（去掉零宽字符后）已存在，则返回已存在，不重复新增。

## 讯飞迁移入口

`iflytek_to_wecom.py` 会自动完成：

- 打开/复用固定 profile 的目标企业微信智能表页面。
- 从环境变量读取 `ixunfuser` / `ixunfpwd` 并只读抓取讯飞 `线上问题`。
- 导出讯飞 JSON/XLSX。
- 备份目标表，按 `问题单ID` 去重。
- 生成 `add_records.json` / `update_records.json`，并在写入前 dry-run。

默认不写入；实际写入必须传 `--execute`。

## raw 值

当字段类型无法安全用人类文本表达时，可以传 raw：

```json
{
  "values": {
    "人员": {
      "raw": [
        {
          "id": "13102700749240485"
        }
      ]
    }
  }
}
```

raw 值应来自脚本 `snapshot` 生成的备份文件，不要手写猜测。

## 日期转换

`YYYY-MM-DD` 会按 `Asia/Shanghai` 当日零点转换为毫秒时间戳。例如：

```text
2026-05-25 -> 1779638400000
```

如果目标表格本身使用其他时区，应传 `--timezone` 或直接传毫秒时间戳。

## 删除保护

`delete` 默认只删除 Web 运行时 `recordMap[record_id]` 为空对象的记录。删除非空记录必须显式传 `--allow-non-empty`，并在 `plan.md` 记录用户确认的 record_id。
