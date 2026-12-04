# 非遗文化传承保护平台

非遗传承人、保护单位和专家协作管理非遗项目申报、传承人认定、技艺记录、文化活动组织和濒危等级评估，确保每项非遗技艺得到系统性记录与活态传承。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
│   ├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              19个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/business.py  跨模块查询（含换档上下文与首次申请恢复）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 非遗项目 | `heritage_item` | 项目档案 | 项目名称、所属类别、申报地区 |
| 传承人名录 | `inheritor` | 传承人 | 姓名、代表技艺、传承谱系 |
| 技艺实录 | `skill_record` | 记录影像 | 关联项目、记录日期、记录形式 |
| 传习所 | `workshop` | 传习场所 | 场所名称、依托单位、学员容量 |
| 授徒记录 | `training` | 授徒台账 | 师傅姓名、徒弟姓名、传授技艺 |
| 展演活动 | `exhibition` | 活动方案 | 活动名称、展演形式、举办时间 |
| 田野调查 | `survey` | 调查报告 | 调查地点、调查对象、发现内容、生效版本 |
| 证据换档回执 | `evidence_shift` | 换档回执 | 原件编号、新件编号、调查对象、更正原因、原件版本、新件版本 |
| 濒危评估 | `endangerment` | 评估档案 | 评估项目、濒危等级、评估依据、证据编号、采用证据版本 |
| 专项经费 | `funding` | 经费拨付 | 拨款项目、拨付金额、用途说明 |
| 专家评审 | `audit` | 评审意见 | 评审项目、评审专家、评审结论 |
| 文献档案 | `documentation` | 文献条目 | 文献标题、文献类型、索引编号 |
| 修复保护 | `restoration` | 修复记录 | 修复对象、病害描述、修复方案 |
| 文创开发 | `product_dev` | 产品档案 | 产品名称、融入技艺、设计稿号 |
| 民俗节庆 | `festival` | 节庆安排 | 节庆名称、举办地点、时间安排 |
| 数字档案 | `digital_archive` | 数字化 | 源文件、格式转换、分辨率 |
| 合作交流 | `cooperation` | 合作协议 | 合作方、合作内容、签署日期 |
| 知识产权 | `rights` | 产权登记 | 权利类型、登记号、权利人 |
| 年度报告 | `annual_report` | 年报档案 | 报告年度、完成事项、资金使用 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 证据换档与濒危评估复评

同一田野调查报告出现内容相反的修订版时，调查员通过「证据换档回执」办理证据状态切换：

1. 调查报告首次「提交报告」成为生效证据（`生效版本=v1`）；同调查对象后确认的修订版只登记为
   `修订候选-x`，不会顶掉旧证据。
2. 登记换档回执必须填写可定位的`原件编号`、`新件编号`和`更正原因`；原件/新件无法定位或
   不属于同一调查对象时拒收。
3. 回执处于草稿/待确认时旧证据继续有效；只有新调查已确认且回执执行「确认换档」，新件才成为
   生效证据，旧件版本改写为`已换档-<回执编号>`并留存可核对。
4. 同一份报告重复换档回到首次申请，不开第二份在途回执；同轮换档只开一份`待复评`事项，
   已结束（已确认/已撤回）的评定按原证据版本留存，不参与复评。
5. 濒危评估「评定等级」时登记实际采用的`证据编号`与`采用证据版本`；在途/已换档证据下，
   旧结论不得与新版调查混在一次确认里，须在`待复评`事项中按新版证据评定。
6. `待复评`是独立记录，其撤回只关闭复评，不会把原评定记成已废止。

辅助查询：

- `GET /api/business/evidence-shift/context?original_code=<原件编号>`：原件、同报告修订新件和
  仍在办理的评定。
- `GET /api/business/evidence-shift/first-application?original_code=<原件编号>`：恢复查询，
  回到首次换档申请。
