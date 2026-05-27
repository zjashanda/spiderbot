# spiderbot

"企业微信文档 Web 安全增删改查与讯飞数据迁移技能。Use when Codex needs to operate `doc.weixin.qq.com/smartsheet` through an already logged-in browser Web session only: read/snapshot records, back up online data, add rows, update cells, delete rows, add single-select options, verify changes with the page runtime, or migrate iFlytek/讯飞云+ `线上问题` data into a WeCom smartsheet by keyword/creator with dedupe. Also supports ordinary `doc.weixin.qq.com/sheet` read/snapshot and single-cell set/clear with mandatory backup. This skill intentionally excludes MCP, wedoc API write endpoints, and webhook write flows."

## Skill layout

- `agents/openai.yaml`
- `references/iflytek-category-map.md`
- `references/iflytek-online-problem.md`
- `references/web-runtime-payloads.md`
- `scripts/discover_iflytek_project.js`
- `scripts/export_iflytek_xlsx.py`
- `scripts/fetch_iflytek_online_problem.js`
- `scripts/iflytek_to_wecom.py`
- `scripts/wecom_smartsheet_web.py`
- `SKILL.md`

## Install the skill

Copy this folder into:

```text
~/.codex/skills/spiderbot
```

Then restart Codex.

## Usage and workflow

## 核心原则

- 只使用已登录浏览器页面里的 Web 运行时对象：`ContainerApp -> editor -> behaviorApi`。
- 不使用 MCP 写入、wedoc API 写入、外部表单 webhook、坐标点击、`Ctrl+A`、批量粘贴或右键坐标菜单。
- 每次新增、修改、删除前必须先在线读取并保存备份；操作后必须再次在线读取并保存复核备份。
- 删除默认只允许空记录；删除非空记录必须由用户明确说明目标 record_id，并在脚本中显式传 `--allow-non-empty`。
- 普通 `/sheet/` 仅开放单元格级读写清空：`sheet-snapshot`、`sheet-set-cell`、`sheet-clear-cell`；暂不开放行列插入、行列删除或整表粘贴。
- 若备份后的字段顺序或记录顺序在写入前发生变化，停止操作，不要强行执行。
- 不把完整登录凭据、MCP apikey、webhook key 写入 `plan.md`、脚本参数示例或最终回复。
- 迁移外部平台数据时，先按目标表的唯一字段（默认 `问题单ID`）去重；已有问题单默认跳过，不重复追加。

## 执行前准备清单

后续其他人使用本 skill 前，先确认以下内容。缺一项就先停止说明，不要直接写入在线表格。

### 用户需要提供

- 企业微信智能表格链接：必须是 `/smartsheet/` 链接，最好带 `tab=` 和 `viewId=`，便于精确定位子表和视图。
- 讯飞平台数据关键字：默认按 `线上问题` 的创建人账号筛选，例如 `chuni2`、`lxxu9`、`chuni2,lxxu9`。
- 执行意图：默认只生成迁移计划；实际写入必须明确说明“执行/写入/追加/同步”。
- 同步策略：默认只追加缺失 `问题单ID`；若要修改已有记录，必须明确允许 `--update-existing`。
- 缺失单选项策略：默认发现缺失选项就停止；若允许补齐，必须明确允许 `--ensure-select-options`。

### 企业微信文档权限

- 用固定 profile `.tmp\wecom-web-session` 打开目标智能表时，账号必须能访问目标文档。
- 若要新增、修改、删除或新增单选项，企业微信文档里该账号必须有编辑权限。
- 若页面要求登录或二维码过期，让用户用同一个固定 profile 扫码；不要换 profile。
- 智能表迁移目标必须使用 `/smartsheet/` 链接，字段应与迁移口径匹配，至少包含 `问题单ID`、`标题`、`状态`、`提出时间`、`完成时间`、`提出人`、`当前处理人`、`问题单链接`。
- 普通 `/sheet/` 链接只能使用 `sheet-*` 命令做网格读取、单元格写入和单元格清空；不要把普通表当作智能表做记录级迁移。

### 讯飞平台权限和变量

- 讯飞账号必须能登录 `one.iflytek.com`，并能访问项目 `核心研发平台语音群`。
- 讯飞账号必须能查看目标分类，当前已稳定支持 `线上问题`。
- 本机环境变量必须提前准备：

```powershell
[Environment]::SetEnvironmentVariable('ixunfuser', '账号', 'User')
[Environment]::SetEnvironmentVariable('ixunfpwd', '密码', 'User')
```

- 如果希望写到系统变量，把 `User` 换成 `Machine`，但不要把账号密码写入 skill、plan、命令日志或最终回复。
- 可选环境变量：`ixunfproject`，用于覆盖默认项目名；可选 `CHROME_PATH`，用于指定 Chrome 路径。
- 脚本会尝试从 Process/User/Machine 作用域读取 `ixunfuser`、`ixunfpwd`，读取不到就停止。

### 本地工具和依赖

- 需要 Python、Node.js、npm、Chrome。
- 需要 `puppeteer-core`，默认路径为 `%TEMP%\codex-puppeteer-core\node_modules\puppeteer-core`；缺失时可让入口脚本加 `--install-puppeteer` 自动安装。
- PowerShell 里执行中文参数时，优先设置：

```powershell
$env:PYTHONIOENCODING='utf-8'
```

## 备份和恢复约定

- 每次读写前都必须先备份在线表格；写入后必须再次备份并对比。
- 备份默认目录：`.tmp\smartsheet-web-backups`。
- 迁移计划默认目录：`.tmp\iflytek-wecom-migration\<时间戳>`。
- 备份文件不要删除；如果写入有问题，优先用写入前备份和写入后备份对比，确认受影响的 `record_id`、字段 ID 和旧值。
- 恢复时不要整表覆盖；按备份中受影响的 `record_id` 生成反向 update，只恢复异常字段。
- 删除操作最危险：默认只删空记录；删除非空记录必须记录用户明确确认的 `record_id`，并保留删除前备份。
- 若写后复核发现记录数、字段顺序、非目标字段或非目标记录发生异常变化，立即停止后续操作，把备份路径和差异摘要反馈给用户。

## 目录与脚本

主要脚本：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py --help
```

讯飞线上问题到企业微信智能表的统一入口：

```powershell
python .\spiderbot\scripts\iflytek_to_wecom.py --help
```

脚本只连接本机已登录 Chrome/Edge 的 CDP 调试端口，默认 `http://127.0.0.1:9223`。目标页面必须已经打开企业微信智能表格。

## 固定浏览器 Profile

必须固定使用同一个浏览器 profile，避免今天扫码登录这个目录、明天又换另一个目录导致登录态丢失或权限判断不一致。

当前项目约定：

```text
profile: .tmp\wecom-web-session
CDP:     127.0.0.1:9223
```

如果浏览器未启动，优先用同一个 profile 启动 Chrome：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py ensure-browser `
  --profile-dir .tmp\wecom-web-session `
  --cdp-url http://127.0.0.1:9223 `
  --start-url https://doc.weixin.qq.com/
```

登录态已保存在固定 profile 后，可以无头启动，避免桌面出现浏览器窗口：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py ensure-browser `
  --profile-dir .tmp\wecom-web-session `
  --cdp-url http://127.0.0.1:9223 `
  --start-url https://doc.weixin.qq.com/ `
  --headless
```

无头模式只在“新启动浏览器”时生效；如果 `127.0.0.1:9223` 已有可见浏览器在运行，脚本会复用现有浏览器并提示 `headless_applied=false`。首次登录、登录过期或平台要求扫码时，仍需临时使用可见浏览器扫码。

脚本会复用已运行的 `127.0.0.1:9223`；若未运行，则用固定 profile 启动 Chrome。不要新建随机 profile。不要删除 `.tmp\wecom-web-session`，除非用户明确要求清空登录态。若换机器或换目录，先说明会需要重新扫码。

所有 `snapshot/add/update/delete` 也支持显式自动启动：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py snapshot `
  --auto-start-browser `
  --profile-dir .tmp\wecom-web-session `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8
```

仅在确认要使用该固定 profile 时传 `--auto-start-browser`；不要让脚本临时创建其他 profile。
如需无头执行，给 `snapshot/add/update/delete/add-option/open-page/sheet-snapshot/sheet-set-cell/sheet-clear-cell` 同时传 `--headless`，但必须先确认没有同端口可见浏览器占用该 profile。

推荐备份目录：

```text
.tmp\smartsheet-web-backups
```

详细输入格式见 `references/web-runtime-payloads.md`。

## 普通 `/sheet/` 表格单元格操作

普通表格走 `window.SpreadsheetApp` 运行时，已验证可在无头 Chrome 中读取 195x25 网格，并只对自造空白单元格完成写入、更新、清空、复核。普通表不具备智能表的字段/record_id 语义，默认只允许单元格级别操作。

只读备份普通表：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py sheet-snapshot `
  --auto-start-browser `
  --profile-dir .tmp\wecom-web-session `
  --url-fragment "e3_xxx" `
  --headless
```

写入一个空白单元格；如果目标单元格非空，脚本会拒绝，除非显式传 `--expect-current` 或 `--allow-overwrite`：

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

清空自己刚写入的单元格；清空非空单元格时优先传 `--expect-current`，防止误删别人内容：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py sheet-clear-cell `
  --auto-start-browser `
  --profile-dir .tmp\wecom-web-session `
  --url-fragment "e3_xxx" `
  --cell X195 `
  --expect-current "SPIDERBOT_TEST" `
  --yes `
  --headless
```

普通表每次写入都会保存 `before_backup` 和 `after_backup`，并校验可见差异只发生在目标单元格。不要使用普通表命令做行列删除、批量粘贴、坐标点击或 `Ctrl+A`。

## 讯飞线上问题迁移入口

当用户给出“在线文档链接 + 平台数据关键字”时，默认按如下方式处理：

1. 在线文档链接必须是企业微信智能表格链接，最好带 `tab` 和 `viewId`。
2. 平台数据关键字默认理解为讯飞 `线上问题` 的创建人账号，例如 `chuni2`、`lxxu9`；多个账号用英文逗号。
3. 讯飞账号密码只从环境变量读取：`ixunfuser`、`ixunfpwd`；可从 Process/User/Machine 作用域读取，不输出明文。
4. 先只读抓取讯飞数据并导出 JSON/XLSX，再备份目标智能表。
5. 按目标表 `问题单ID` 去重；默认只追加目标表缺失的记录，不覆盖已有记录。
6. 若要同步修改已有记录，必须显式加 `--update-existing`；若要实际写入，必须显式加 `--execute`。
7. 若迁移记录包含目标表没有的单选项，默认停止；确认允许补齐选项后加 `--ensure-select-options --execute`。

默认字段映射：

| 企业微信字段 | 讯飞字段/规则 |
| --- | --- |
| `问题单ID` | `ID`，兜底 `__id` |
| `标题` | `标题` |
| `状态` | 默认固定写 `待处理`；如需用讯飞原状态，传 `--status-mode source` |
| `提出时间` | `创建时间` 转毫秒时间戳 |
| `完成时间` | `完成时间`，兜底 `关闭时间` |
| `提出人` | 默认用 `创建人`；如需用讯飞 `提出人`，传 `--proposer-source submitter` |
| `当前处理人` | `处理人`，兜底 `分析人`、`解决人` |
| `问题单链接` | 由 `productId` 和 `ID` 生成讯飞详情链接 |

只抓取和生成迁移计划，不写入：

```powershell
python .\spiderbot\scripts\iflytek_to_wecom.py `
  --target-url "https://doc.weixin.qq.com/smartsheet/xxx?tab=HNP4QF&viewId=vBOLIW" `
  --keyword chuni2 `
  --headless
```

确认后追加缺失记录：

```powershell
python .\spiderbot\scripts\iflytek_to_wecom.py `
  --target-url "https://doc.weixin.qq.com/smartsheet/xxx?tab=HNP4QF&viewId=vBOLIW" `
  --keyword chuni2 `
  --execute
```

若要把已有问题单也按映射字段同步更新：

```powershell
python .\spiderbot\scripts\iflytek_to_wecom.py `
  --target-url "https://doc.weixin.qq.com/smartsheet/xxx?tab=HNP4QF&viewId=vBOLIW" `
  --keyword chuni2 `
  --update-existing `
  --execute
```

讯飞接口细节见 `references/iflytek-online-problem.md`；其他分类入口线索见 `references/iflytek-category-map.md`。当前脚本已落地并验证的是 `线上问题` 分类，其他分类需要先按参考文件补充对应抓取脚本。

## 标准流程

1. 读取当前目录 `plan.md`；不存在则创建。
2. 在 `plan.md` 写入本次计划、目标 URL 片段、目标 `table_id` / `view_id`、安全边界。
3. 执行 `snapshot` 做在线备份，确认字段、记录顺序、目标 record_id。
4. 生成 add/update/delete 的 JSON 参数文件。
5. 对写操作先 `--dry-run`，确认即将写入的字段和值。
6. 用户已明确授权后，传 `--yes` 执行写操作。
7. 读取脚本输出的 `before_backup` 和 `after_backup`，对比是否只变化了预期内容。
8. 将已执行、未执行、待执行同步到 `plan.md`。

## 读取与备份

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py snapshot `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8 `
  --label before-operation `
  --friendly
```

输出包含：

- `backup`：完整 Web 运行时备份路径。
- `record_count`：当前视图记录数。
- `field_ids`：当前可见字段 ID。
- `records`：加 `--friendly` 时输出便于阅读的记录摘要。

## 新增记录

写入前先创建 JSON 文件，例如 `.tmp\add-records.json`：

```json
[
  {
    "client_key": "demo-1",
    "values": {
      "文本": "新增示例 1"
    }
  },
  {
    "client_key": "demo-copy-format",
    "copy_format_from": "r3iEll",
    "values": {
      "文本": "按 r3iEll 格式新增",
      "日期": "2026-05-25"
    }
  }
]
```

执行前预演：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py add `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8 `
  --records-json .tmp\add-records.json `
  --dry-run `
  --yes
```

确认后执行：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py add `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8 `
  --records-json .tmp\add-records.json `
  --yes
```

脚本会自动生成 `before-add` 和 `after-add` 两份在线备份。

## 新增单选项

新增单选项必须先备份，且只允许修改目标字段的 options，不修改记录数据：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py add-option `
  --auto-start-browser `
  --profile-dir .tmp\wecom-web-session `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id HNP4QF `
  --view-id vBOLIW `
  --field "状态" `
  --option-text "待处理" `
  --yes
```

若选项已存在，命令会返回 `already_exists=true`，不会重复新增。

## 修改记录

写入前创建 JSON 文件，例如 `.tmp\updates.json`：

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

执行：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py update `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8 `
  --updates-json .tmp\updates.json `
  --yes
```

只修改 JSON 中列出的字段。脚本会检查每个目标单元格的 Web 编辑权限。

## 删除记录

默认只允许删除空记录：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py delete `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8 `
  --record-ids "rBeutk,rGAzx8" `
  --yes
```

如果要删除非空记录，必须先让用户明确确认 record_id，再显式传：

```powershell
python .\spiderbot\scripts\wecom_smartsheet_web.py delete `
  --url-fragment "s3_AcsA7Ab1ALQ" `
  --table-id q979lj `
  --view-id vukaF8 `
  --record-ids "rSYGWb" `
  --allow-non-empty `
  --yes
```

## 字段值规则

- 文本：传普通字符串，脚本会转为富文本节点。
- 单选：传选项文本或选项 ID；脚本会按当前字段选项映射为内部 option id。
- 数字：传数字。
- 日期：传 `YYYY-MM-DD`，脚本按 `Asia/Shanghai` 当日零点转毫秒时间戳；也可直接传毫秒时间戳。
- 人员：不要直接传姓名；使用 `copy_format_from` 从已有同格式记录复制人员字段，或在 JSON 中传 Web 运行时备份里的 raw 值。

## 停止条件

遇到以下情况必须停止并向用户说明：

- 找不到已登录目标页面或 CDP 端口不可用。
- `ContainerApp`、`editor`、`behaviorApi` 缺失。
- 写入前字段 ID 或记录顺序与刚备份不一致。
- 目标 record_id 不存在。
- 目标删除记录不是空记录，且没有 `--allow-non-empty`。
- Web 权限检查返回非 true。
- 写后复核发现非预期记录或字段变化。

## 禁止内容

- 不要在此 skill 中恢复 MCP/API/webhook 写入方案。
- 不要用 `wecom-cli doc smartsheet_add_records/update/delete` 作为写入方案。
- 不要用外部表单 webhook 作为新增方案。
- 不要用网页坐标、录制脚本坐标、剪贴板批量 TSV 粘贴。
