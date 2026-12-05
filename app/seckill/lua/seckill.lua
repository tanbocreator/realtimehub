-- seckill.lua（W5；含审查修复：库存 key 缺失返回 -3，与真正售罄区分）
-- 原子执行四步：查库存 → 判断是否已购 → 扣库存 → 加入已购集合
-- Redis 执行脚本期间不会插入其他命令，因此四步不会被打断（不超卖）
--
-- KEYS[1] = seckill:stock:{voucher_id}   库存（预热写入）
-- KEYS[2] = seckill:order:{voucher_id}   已购用户集合
-- ARGV[1] = user_id
--
-- 返回：0 = 抢购成功；-1 = 售罄；-2 = 已购买；-3 = 库存未预热/丢失（系统状态）
local stock_raw = redis.call('GET', KEYS[1])
if stock_raw == false then
  return -3
end
local stock = tonumber(stock_raw)
if stock <= 0 then
  return -1
end
if redis.call('SISMEMBER', KEYS[2], ARGV[1]) == 1 then
  return -2
end
redis.call('DECR', KEYS[1])
redis.call('SADD', KEYS[2], ARGV[1])
return 0
