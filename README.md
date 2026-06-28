# AI Trading Console

一个基于 **FastAPI + React** 的 AI 合约交易控制台。系统从 Binance USDT-M Futures 获取账户与行情快照，把结构化市场数据交给 DeepSeek 生成多币种交易决策，再经过本地风控网关执行或 dry-run 记录，最后在 React 看板中展示账户曲线、持仓、模型输出、执行审计和运行状态。

> 合约交易风险极高。默认请保持 `DRY_RUN=true` 和 `BINANCE_TESTNET=true`，确认完整流程、止损止盈、权限和资金限制都正常后，再考虑实盘。

## 当前工作流

1. **配置加载**
   - `backend/app/config.py` 从 `.env` 读取 DeepSeek、Binance、风控、交易标的和 Web 端口配置。

2. **账户快照**
   - `backend/app/market/binance.py` 拉取 USDT 余额、可用余额、当前持仓和未实现盈亏。
   - 未配置 Binance Key 时使用空账户快照，方便只验证 UI 和提示词。

3. **行情快照**
   - 后端为每个 `SYMBOLS` 标的获取价格、24h 变化、K 线、资金费率、未平仓量、盘口深度等数据。
   - `backend/app/market/indicators.py` 计算 EMA、RSI、MACD、ATR 等指标。

4. **Prompt 构建**
   - `system_prompt.txt` 提供基础交易规则。
   - `backend/app/ai/prompt.py` 追加项目执行约束，并把账户、行情、最近决策、风控上下文拼成 DeepSeek 用户提示词。

5. **AI 决策**
   - `backend/app/ai/deepseek.py` 调用 DeepSeek，并要求返回 JSON。
   - 输出包含 `decisions`、`portfolio_summary`、`position_reports`。

6. **本地风控**
   - `backend/app/risk/guard.py` 对杠杆、单笔保证金占比、总保证金占比、止损止盈必填项、最大持仓数等规则做二次校验。

7. **执行或 dry-run**
   - `backend/app/exec/executor.py` 处理 LONG、SHORT、CLOSE、HOLD。
   - `DRY_RUN=true` 时只写审计记录，不真实下单。

8. **审计落盘**
   - `backend/app/storage.py` 写入 `data/rounds.jsonl`、`data/decisions.jsonl`、`data/equity.jsonl`、`data/state.json`。

9. **API 与调度**
   - `GET /api/state` 返回前端需要的账户、权益曲线、决策、执行记录和循环状态。
   - `POST /api/run-once` 手动触发一轮决策。
   - `--auto-start-loop` 开启定时自动运行，间隔由 `LOOP_INTERVAL_SECONDS` 控制。

10. **React 看板**
    - `frontend/src/App.tsx` 展示账户曲线、持仓、MODELCHAT、交易记录、决策审计和执行审计。
    - 开发模式下 Vite 代理 `/api` 到 FastAPI；生产模式下 FastAPI 托管 `frontend/dist`。

## 项目结构

```text
backend/
  app/
    ai/          DeepSeek 调用与 prompt 构建
    exec/        执行器：下单、平仓、止损止盈
    market/      Binance 数据与技术指标
    risk/        本地风控网关
    main.py      FastAPI 入口、API、调度、静态前端托管
    loop.py      单轮交易决策工作流
    storage.py   JSONL/JSON 审计存储
  scripts/
    preview_prompt.py
frontend/
  src/           React 控制台
scripts/         Windows 开发启停和数据重置脚本
system_prompt.txt
requirements.txt
```

## 快速开始

```powershell
# 1) 安装 Python 依赖
python -m pip install -r requirements.txt

# 2) 安装 React 依赖
npm --prefix frontend install

# 3) 创建本地配置
Copy-Item .env.example .env

# 4) 分别启动后端与前端开发服务
npm run api
npm run web:react
```

打开 [http://localhost:5173](http://localhost:5173)。Vite 会把 `/api` 代理到 [http://localhost:8787](http://localhost:8787)。

## 常用命令

```powershell
npm run api              # 启动 FastAPI
npm run api:auto         # 启动 FastAPI，并自动按间隔运行决策循环
npm run web:react        # 启动 React/Vite 开发服务
npm run build:react      # 构建 React 静态资源
npm run web              # FastAPI 托管已构建的 React
npm run web:auto         # FastAPI 托管 React，并自动运行决策循环
npm run stack            # 后端 + 前端后台启动，日志写入 logs/
npm run stack:auto       # 后端 + 前端后台启动，并自动运行决策循环
npm run stop:stack       # 停止 8787/5173 端口上的服务
npm run reset:trades     # 归档旧交易数据并重置 data/
npm run preview-prompt   # 生成当前 prompt 预览
```

## 生产式本地运行

```powershell
npm --prefix frontend run build
npm run web
```

然后打开 [http://localhost:8787](http://localhost:8787)。

## Docker 运行

先准备本地配置：

```powershell
Copy-Item .env.example .env
```

然后按需填写 `.env`。默认建议保持 `DRY_RUN=true` 和 `BINANCE_TESTNET=true`。

构建镜像：

```powershell
docker build -t ai-trading-console .
```

直接运行容器：

```powershell
docker run --rm -p 8787:8787 --env-file .env -v ${PWD}/data:/app/data -v ${PWD}/logs:/app/logs ai-trading-console
```

或者使用 Compose：

```powershell
docker compose up --build
```

打开 [http://localhost:8787](http://localhost:8787)。Compose 默认不会自动开启交易循环；如需容器启动后自动循环，可在 [docker-compose.yml](D:/lamoneshop/ai-trader/docker-compose.yml) 中启用注释里的 `command`。

## API

- `GET /api/state`：返回 `rounds`、`equity`、`decisions`、`account`、`loop`、`config`。
- `POST /api/run-once`：异步触发一轮 AI 决策工作流。

## 配置要点

- `DEEPSEEK_API_KEY`：DeepSeek API Key。
- `BINANCE_API_KEY` / `BINANCE_API_SECRET`：Binance Futures API Key。
- `DRY_RUN=true`：不真实下单，只记录决策与执行计划。
- `BINANCE_TESTNET=true`：使用 Binance Futures Testnet。
- `SYMBOLS`：逗号分隔的 Binance USDT-M Futures symbol。
- `MAX_SINGLE_MARGIN_PERCENT`：单笔保证金上限。
- `MAX_TOTAL_MARGIN_PERCENT`：总保证金上限。
- `LEVERAGE_MIN` / `LEVERAGE_MAX`：允许的杠杆范围。

## 重构说明

项目已收敛为单一 FastAPI + React 架构。旧 TypeScript/Fastify 后端实现已经移除，根目录 `package.json` 仅保留跨栈脚本入口；后端业务逻辑全部位于 `backend/`，前端业务逻辑全部位于 `frontend/`。
