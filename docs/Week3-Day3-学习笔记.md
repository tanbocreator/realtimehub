# W3 Day 3 学习笔记：防穿透（空值缓存）

> 记录于 2026-12-04。目标：查一个不存在的 id 时，不再每次都打到数据库——把"不存在"也缓存起来（空串，短 TTL 60s）。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 新增测试 | ✅ `test_missing_shop_caches_empty_string_and_skips_db`（先红后绿） |
| 空值缓存 | ✅ 不存在的 shop 写入 `shop:cache:{id} = ""`，TTL 60s |
| 命中空值分支 | ✅ `cached == ""` 直接返回 None，不再查库 |
| 测试 | ✅ 2 passed（缓存基础 + 防穿透） |

**提交：** `fix: cache empty value for missing shop to prevent penetration`

## 二、核心概念：缓存穿透

**现象**：请求一个数据库里**不存在**的 id（比如恶意刷 `id=-1` 或递增不存在 id）——
缓存永远 miss（因为没有值可缓存），每次请求都穿透到数据库。量大时数据库被打崩。

**错误修法 vs 正确修法**：
- ❌ 不缓存 NULL：永远穿
- ❌ 把 NULL 当成正常 JSON：需要特殊判断、语义混乱
- ✅ **空值缓存**：把 `""`（空字符串）以短 TTL（60s）写入缓存；读的时候先判断空串 → 直接返回"不存在"

**为什么是短 TTL？** 空值是"临时结论"——如果之后数据库里真的插入了这条记录，最长 60s 后缓存过期即可恢复，不会长期挡住真实数据。

## 三、代码要点

```python
cached = await redis.get(key)
if cached is not None:
    if cached == "":        # 空值缓存命中 → 直接判定不存在
        return None
    return json.loads(cached)

shop = await db.get(Shop, shop_id)
if shop is None:
    await redis.set(key, "", ex=60)   # 防穿透：缓存"不存在"
    return None
```

## 四、验证

```bash
# 连打 10 次不存在的 id，观察 MySQL 不会持续被查（测试断言 db.calls 不增长）
.venv/bin/python -m pytest tests/test_cache.py::test_missing_shop_caches_empty_string_and_skips_db -v
# PASS：首次回源 1 次 → 第二次不再查库
```

## 五、自测清单

- [ ] 缓存穿透是什么？不加防护会怎样？
- [ ] 空值缓存为什么用空字符串而不是 JSON "null"？
- [ ] 空值 TTL 为什么短（60s）而不是 3600s？
- [ ] 第一次请求不存在 id 时，数据库被查几次？第二次呢？

## 六、明日预告（Day 4 · 防击穿）

热点 key 刚过期的一瞬间，几十个并发请求同时回源重建缓存。办法：`SET shop:lock:{id} NX EX 10` 互斥锁——只放一个请求查库，其余等 50ms 重试读缓存。测试：20 并发只查库 1 次。
