---
kind: example
executable: true
applies_to: 查詢題:某參數在某產線有沒有隨時間變化
should_retrieve:
- 這個參數有沒有隨生產漂移?
---
# 解題範例:L019 的 sensor_Q3 有沒有隨生產往上飄?

這是某一組資料的完整解題過程,示範方法怎麼一步一步走、在哪裡被糾正。結論只適用當時那組資料;換一組資料要重新查,不要照抄結論裡的參數與數字。

## 原始提問
L019 的 sensor_Q3 有沒有隨生產往上飄?

## 答案
有。L019 的 sensor_Q3 依生產順序切 10 段,第一段中位數 74.92,最後一段 98.26,首末變化 +31.15%,最長連續上升 5 段。這是隨生產持續漂移,不是一直都偏高。數字來自 time_profile(baseline=self_early)。

## 解題軌跡
【使用者】L019 的 sensor_Q3 有沒有隨生產往上飄?
【呼叫 load_dataset】lines=["L019"]
  → 1 條產線、3000 件
【呼叫 time_profile】handle=L019、column=sensor_Q3、n_segments=10、baseline=self_early、lines=["L019"]
  → L019 首末變化 +31.15%、最長連續上升 5 段、連續 6 段高於中心線
【交出結論】
【審核】通過
