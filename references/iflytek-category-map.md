# 讯飞云+核心研发平台语音群分类地图

本文档记录在 `核心研发平台语音群` 项目中已发现的可获取分类、页面路径和接口线索。账号权限不同，菜单和数据范围可能不同；以实际登录账号返回为准。

## 项目信息

- 项目名称：核心研发平台语音群
- 已发现 `projectId` / `productId`：`100255`
- 典型进入路径：登录 SSO -> `one.iflytek.com/cloud-work/cyxt/dashboard` -> 工作站 -> 选择项目。
- 项目列表接口：`/cyxt/collab/api/base/project/getAccessProjects`
- 切换/读取项目权限菜单：`/cyxt/collab/api/base/project/changeProjectBule?projectId=<projectId>`

## 工作站可见事项分类

工作站首页可见的事项/数据入口包括：

- 我的事项
- 逾期事项
- 客户反馈
- 产品需求
- 系统需求
- AI需求
- 任务
- 提测版本
- 缺陷
- 线上问题
- 发布
- 变更
- 需求问题
- 工单
- 审批
- 测试任务

## 项目内 Panshi 菜单分类

### 需求

| 分类 | 页面路径 | 已发现接口线索 |
| --- | --- | --- |
| 客户反馈（新） | `/cyxt/panshi/feedbackNew/index` | `/cyxt/api/dm/feedback/v1/page`、`/cyxt/api/dm/feedback/v1/group_view`、`/cyxt/api/panshi/v1/ccf/queryAllEnableFormField/user_feedback` |
| 客户反馈（旧） | `/cyxt/panshi/feedback/index` | `/cyxt/api/panshi/feedback/v2/list/field`、`/cyxt/api/panshi/feedback/v2/<productId>/field/options`、`/cyxt/api/panshi/psFeedback/v2/filter/get/<productId>` |
| 产品需求 | `/cyxt/panshi/productRemand/index` | `/cyxt/api/panshi/v2/productStory/list/field`、`/cyxt/api/panshi/configCenter/templateAttr/product/story/field`、`/cyxt/api/panshi/options/product/user` |
| 系统需求（新） | `/cyxt/panshi/demandStoryManageNew/index` | `/cyxt/api/dm/story/v1/page`、`/cyxt/api/dm/story/v1/groupView`、`/cyxt/api/panshi/v1/ccf/queryAllEnableFormField/system_requirement` |
| 系统需求（旧） | `/cyxt/panshi/storyManage/demandStoryPoolProduct` | `/cyxt/api/panshi/story/story/board/info`、`/cyxt/api/panshi/v1/ccf/queryAllEnableFormField/story` |
| 评审 | `/cyxt/panshi/devProductManage/reviewedRrecord?type=list-customer-feedback` | `/cyxt/api/panshi/v2/productStoryReview/reviewList` |
| 问题 | `/cyxt/panshi/problemBase/index` | `/cyxt/api/panshi/v1/problem/page/list`、`/cyxt/api/panshi/v1/problem/type/list` |
| 变更 | `/cyxt/panshi/changeManagement/index` | `/cyxt/api/panshi/v1/ccf/listAllField`、`/cyxt/api/panshi/v1/view/queryDetail`，需进入页面后确认分页接口 |

### 项目 / 研发管理

| 分类 | 页面路径 | 已发现接口线索 |
| --- | --- | --- |
| 计划 | `/cyxt/panshi/waterfall/ganttList` | `/cyxt/api/panshi/planGroup/planList`、`/cyxt/api/panshi/planItem/getRecentVisitPlans` |
| 系统需求（新） | `/cyxt/panshi/storyManageNew/index` | `/cyxt/api/dm/story/v1/page`、`/cyxt/api/dm/story/v1/groupView` |
| 系统需求（旧） | `/cyxt/panshi/storyManage/storyPoolProduct` | `/cyxt/api/panshi/story/story/board/info` |
| AI需求 | `/cyxt/panshi/artificialIntelligenceDemand/index` | `/cyxt/api/panshi/v4/story/config/all-field`、`/cyxt/api/panshi/v4/story/list/hand/status` |
| 迭代 | `/cyxt/panshi/dtManage/mainIteration` | 需页面监听确认分页接口 |
| 发布 | `/cyxt/panshi/publish/publish/index` | 需页面监听确认分页接口 |
| 交付 | `/cyxt/panshi/publish/publish/deliver` | 需页面监听确认分页接口 |
| 任务 | `/cyxt/panshi/taskManage/list` | 需页面监听确认分页接口；权限中存在 `VIEW_TASK`、`SEARCH_TASK` |
| 提测 | `/cyxt/panshi/staticdata/staticbuild` | 需页面监听确认分页接口 |
| 缺陷 | `/cyxt/panshi/bugManage/list` | 需页面监听确认分页接口 |
| 线上问题 | `/cyxt/panshi/problemIteration/problem` | `/cyxt/api/panshi/psOnlineproblem/page`、`/cyxt/api/panshi/psOnlineproblem/list/field` |
| 评审/记录 | `/cyxt/panshi/devProductManage/reviewedRrecordDevFlow?type=list-system` | 需页面监听确认分页接口 |
| 问题 | `/cyxt/panshi/problemBase/devFlowProblem` | `/cyxt/api/panshi/v1/problem/page/list` 相关 |
| 变更 | `/cyxt/panshi/waterfall/updateManage/index` | 需页面监听确认分页接口 |
| 度量/人员负载 | `/cyxt/panshi/waterfall/resources` | 需页面监听确认接口 |
| 工时 | `/cyxt/panshi/daily/iframeThird` | 可能为 iframe / 第三方系统 |
| 研发过程看板 | `/cyxt/panshi/processManagementReports` | 需页面监听确认接口 |

### 人员管理和文档

| 分类 | 页面路径 | 说明 |
| --- | --- | --- |
| 人员负载 | `/cyxt/panshi/waterfall/resources` | 与研发管理度量入口复用 |
| 文档库 | `/cyxt/panshi/staticdata/filemanagement` | 文件/文档数据，获取前需确认下载权限和接口 |

### 测试体系

测试菜单来自 `getAllowMenus`，不是全部 Panshi 工作项，但可在同一登录会话下访问：

- 概览：`/cyxt/tm/staging`
- 测试方案：`/cyxt/tm/planManage`
- 目标管理：`/cyxt/tm/qualityTarget`
- 测试计划：`/cyxt/tm/test-plan-design`
- 测试框架：`/cyxt/tm/testDesign`
- 测试用例：`/cyxt/tm/work`
- 评审中心：`/cyxt/tm/review-center`
- 执行计划：`/cyxt/tm/plan`
- 任务管理：`/cyxt/tm/TestManage`
- 测试报告：`/cyxt/tm/reportManage`
- 统计分析：`/cyxt/tm/kanban`
- 自动化测试：接口测试、移动云测、Web云测、性能测试、精准测试、车神测、测试资源等。

## 线上问题接口模板

字段：

```json
GET /cyxt/api/panshi/psOnlineproblem/list/field?productId=100255&isProcess=1
```

分页：

```json
POST /cyxt/api/panshi/psOnlineproblem/page?productId=100255
{
  "pageSearchFieldList": [
    {"fieldKey": "title", "fieldValue": "", "fieldOperator": "like", "fieldCategory": "1", "fieldType": "1"},
    {"fieldKey": "creator", "fieldValue": ["lxxu9"], "fieldOperator": "in", "fieldType": "5"}
  ],
  "productId": 100255,
  "desc": true,
  "fieldKeyList": ["由 list/field 或页面字段配置决定"],
  "limit": 100,
  "orderBy": "createAt",
  "start": 0
}
```

注意：`fieldValue` 对人员字段应使用数组，如 `["lxxu9"]`；单字符串曾返回未筛选全量，不能使用。

