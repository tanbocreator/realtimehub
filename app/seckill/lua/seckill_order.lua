-- seckill_order.lua（W6 Day5 修复 I-1）：闸门 + 入队合并为一个原子脚本
-- 闸门（查库存/判重/扣减/标记）与 XADD 在同一脚本内执行：
-- 客户端断连、超时或被取消时，脚本已在 Redis 服务端完整执行，
-- 不会出现"已扣库存但事件没入队"的中间状态。
--
-- 不设 MAXLEN：固定裁剪会删掉尚未投递的事件（订单静默丢失），
-- 改由消费者在 Pending 清空后按"最后投递 ID"安全裁剪（见 order_consumer.trim_stream）。
--
-- KEYS[1] = seckill:stock:{voucher_id}   库存（预热写入）
-- KEYS[2] = seckill:order:{voucher_id}   已购用户集合
-- KEYS[3] = stream.orders                订单事件流
-- ARGV[1] = user_id
-- ARGV[2] = order_id（雪花 ID，客户端生成后传入）
-- ARGV[3] = voucher_id
--
-- 返回：0 = 成功入队；-1 = 售罄；-2 = 已购买；-3 = 库存未预热/丢失（系统状态）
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
redis.call('XADD', KEYS[3], '*',
  'order_id', ARGV[2],
  'user_id', ARGV[1],
  'voucher_id', ARGV[3])
return 0
