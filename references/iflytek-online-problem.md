# 线上问题数据获取说明

## 默认口径

- 项目：`核心研发平台语音群`
- 分类：`线上问题`
- 默认页面：`/cyxt/panshi/problemIteration/problem`
- 已验证项目 ID：`100255`
- 常用筛选：`creator`（创建人）

## 已验证接口

字段列表：

```http
GET /cyxt/api/panshi/psOnlineproblem/list/field?productId=<projectId>&isProcess=1
```

分页数据：

```http
POST /cyxt/api/panshi/psOnlineproblem/page?productId=<projectId>
```

人员字段筛选值必须使用数组，例如：

```json
{"fieldKey": "creator", "fieldValue": ["lxxu9"], "fieldOperator": "in", "fieldType": "5"}
```

不要把人员字段写成单字符串，单字符串曾触发未正确筛选的结果。

## 常用字段

| 字段 key | 中文含义 | 说明 |
| --- | --- | --- |
| `creator` | 创建人 | 已验证，可按账号筛选 |
| `handlePerson` | 处理人 | 可按账号筛选，使用前先确认字段存在 |
| `title` | 标题 | 常用 `like` |
| `status` | 状态 | 枚举字段，先查字段/选项 |
| `priority` | 优先级 | 枚举字段，先查字段/选项 |
| `problemLevel` | 问题等级 | 枚举字段，先查字段/选项 |
| `moduleId` | 所属模块 | 多选/树形字段，先查选项 |

## 脚本用法

设置登录变量：

```powershell
$env:ixunfuser="账号"
$env:ixunfpwd="密码"
```

获取单个创建人：

```powershell
node .\iflytek-project-data\scripts\fetch_online_problem.js --creator=lxxu9
```

获取多个创建人：

```powershell
node .\iflytek-project-data\scripts\fetch_online_problem.js --creators=lxxu9,chuni2
```

生成 Excel：

```powershell
python .\iflytek-project-data\scripts\export_xlsx.py .\result\<输出目录>\online_problem_combined_flat.json .\result\<输出目录>\online_problem_lxxu9_chuni2.xlsx
```

## 已验证数据量

- `creator=lxxu9`：42 条。
- `creator=chuni2`：98 条。

数据量会随平台实时变化，以脚本当次接口返回 total 为准。
