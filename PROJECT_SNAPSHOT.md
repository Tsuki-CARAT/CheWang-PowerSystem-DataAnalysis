# 本地完整版本快照

> 该文记录 2026-12-28 的前端快照。最新本机运行目录、Agent 基线、正式 v5 及演示范围见[项目首页](README.md)和[本机联调](本机联调.md)。

分支为 `frontend/latest-complete-20261228`，基于团队 `main` 的 `04df3fb3c89f01bc0f6ee2ba947903c081d9aa1a`，保留团队原有后端、Agent、模型、实时流、接口文档和课程资料。

## 本次提交内容

- 最新前端位于 `preparation/dashboard/web`，包含总览、地图、历史、预测、实时和智能问数页面。
- 智能问数包含历史对话管理、回复上方的可折叠查询过程、文字回答、数据表格、重点分析、右侧结果缩放与隐藏。
- `01-数据` 保留全部 29 个课程文件，其中 25 个 CSV 通过 Git LFS 保存。数据分区覆盖 2026-09-01 至 2026-09-07。
- 当前运行使用的预览数据库位于 `preparation/dashboard/web/.cache/cpw.duckdb`，通过 Git LFS 保存，可直接启动本地预览。
- `data-integrity.json` 记录原始数据和预览数据库的字节数与 SHA-256。运行根目录的 `python verify-data.py` 可逐文件校验；Markdown 文本统一按 LF 换行校验，CSV 与数据库按原始字节校验。
- 页面截图、自动化测试、依赖声明、npm 锁文件、启动脚本及预览服务源码均包含在本分支。

## 下载与运行

需要安装 Git LFS。GitHub 网页中的 LFS 文件是指针展示，推荐使用 Git 克隆并拉取真实数据。

```powershell
git lfs install
git clone --branch frontend/latest-complete-20261228 https://github.com/Tsuki-CARAT/CheWang-PowerSystem-DataAnalysis.git
Set-Location CheWang-PowerSystem-DataAnalysis
git lfs pull
Set-Location preparation/dashboard/web
npm ci
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r preview/requirements.txt
node preview/start.mjs
```

预览地址为 http://127.0.0.1:8196/ 。已有预览数据库时无需再次运行数据导入。如需从原始数据重建，可按前端 README 设置 CPW_DATA 并运行 preview/prepare.py。

## 范围与限制

`node_modules`、Python 虚拟环境、编译产物、临时日志、测试临时截图与旧版源码缓存可由源码或依赖声明重新生成，没有提交。当前页面正式截图保存在前端 `screenshots` 下。预览数据库是临时目录中的明确例外，已纳入版本管理。

本地预览使用课程数据及规则查询。模型预测中的占位输出和团队 Agent、实时服务联调限制详见前端 README，不代表已完成生产集群部署。
