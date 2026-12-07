# W7 Day 3 学习笔记：GitHub Actions CI

> 记录于 2026-12-07。目标：每次 push 自动在干净环境里跑迁移 + 全量测试，README 上挂绿勾。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 工作流 | ✅ `.github/workflows/ci.yml`：Redis/MySQL 服务容器 + Alembic 迁移 + pytest |
| 首跑排障 | ✅ pytest 退出码 4：console script 不含 cwd，`conftest` 无法 `import app` → `pytest.ini` 加 `pythonpath = .` |
| 测试隔离修复 | ✅ `test_config` 增加 `monkeypatch.delenv("JWT_SECRET")`，避免 CI 注入的密钥干扰"默认密钥必拒"用例 |
| CI 结果 | ✅ run #3 **success**，耗时约 74 秒：https://github.com/tanbocreator/realtimehub/actions/runs/47767831175 |
| 全量测试 | ✅ **95 passed**（本地与 CI 一致） |

**提交：** `ci: run alembic and pytest on github actions`、`fix: let pytest console script import app via pythonpath`

## 二、工作流结构

```yaml
services:
  redis:  redis:7     # 6379:6379  + redis-cli ping 健康检查
  mysql:  mysql:8.0   # 3307:3306  + mysqladmin ping 健康检查
env:
  DATABASE_URL: mysql+aiomysql://app:apppass@127.0.0.1:3307/realtimehub
  REDIS_HOST / REDIS_PORT / JWT_SECRET / SNOWFLAKE_MACHINE_ID
steps:
  checkout → setup-python 3.11（pip 缓存）
  → pip install -r requirements-dev.txt
  → alembic upgrade head      # 空库建表，验证迁移链
  → pytest tests/ -q --tb=short
```

关键点：

- **从空库开始**：CI 的 MySQL 是全新服务容器，迁移链必须能建出全部 11 张表；这比"本机已有表"更严格。
- **服务容器健康检查**：GitHub 等 health 通过才跑步骤，避免 MySQL 没就绪导致随机失败。
- **依赖缓存**：`cache-dependency-path: requirements-dev.txt` 按依赖文件哈希缓存 pip 包。

## 三、首跑失败与排障（重点）

### 现象

- 「Install dependencies」「Run migrations」都成功；
- 「Run tests」失败，注解只显示 `Process completed with exit code 4`；
- 公开仓库**不登录看不到 Actions 日志**（API 也 403），因此先在本机复刻环境。

### 根因

pytest 退出码 4 = **用法错误**，不是测试失败。用全新 venv 复刻 CI（`/tmp/ci-venv` + 空库 `realtimehub_ci`）后看到真正的错误：

```text
ImportError while loading conftest '/home/tanbo/realtimehub/tests/conftest.py'
tests/conftest.py:15: in <module>
    from app.core.config import settings
E   ModuleNotFoundError: No module named 'app'
```

原因：`pytest` 是 console script，`sys.path[0]` 是脚本所在目录（venv/bin），**不包含当前工作目录**；而 `conftest.py` 需要从仓库根导入 `app` 包。本地一直用 `python -m pytest`，它会把 cwd 加进 `sys.path`，所以从未暴露。

### 修复

新增 `pytest.ini`：

```ini
[pytest]
pythonpath = .
testpaths = tests
```

`pythonpath = .` 是 pytest 内置选项（7.0+），显式把仓库根加入导入路径，`pytest` 和 `python -m pytest` 两种跑法都成立。

### 附带修复

`tests/test_config.py` 的"非 dev 环境必须拒绝默认 JWT 密钥"用例，在 CI 里会被环境变量 `JWT_SECRET` 影响（测试想验证"默认值"，但环境变量优先）。加 `monkeypatch.delenv("JWT_SECRET", raising=False)` 做隔离。

### 诊断工程化

给工作流加了失败兜底：

```yaml
- name: Publish pytest failure summary
  if: failure()
  run: tail -n 120 /tmp/pytest.log >> "$GITHUB_STEP_SUMMARY"
```

以后失败时，日志尾部会出现在 job summary，排查更快。

## 四、验收

```text
GitHub Actions run #3 → success（约 74s）
本地：pytest tests/ -q → 95 passed
空库：alembic upgrade head → 11 张表；pytest → 95 passed（全新 venv 复现）
```

## 五、面试一句话

> CI 用 GitHub Actions 的服务容器起 Redis 和 MySQL，从空库跑 Alembic 迁移再跑全量 pytest；曾遇到 pytest console script 不把仓库根加入 sys.path 导致 `import app` 失败（退出码 4），通过 `pytest.ini` 的 `pythonpath = .` 修复。
