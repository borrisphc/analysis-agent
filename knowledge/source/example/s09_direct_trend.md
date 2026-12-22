---
kind: example
executable: true
applies_to: 查詢題:某參數在某產線有沒有隨時間變化
should_retrieve:
- 這個參數有沒有隨生產漂移?
---
# 解題範例:sensor_O6 在 L009 是不是越做越偏?

這是某一組資料的完整解題過程,示範方法怎麼一步一步走、在哪裡被糾正。結論只適用當時那組資料;換一組資料要重新查,不要照抄結論裡的參數與數字。

## 原始提問
sensor_O6 在 L009 是不是越做越偏?

## 答案
是。L009 的 sensor_O6 依生產順序切 10 段,第一段中位數 80.55,最後一段 108.99,首末變化 +35.31%;從第 2 段起連續 9 段高於第一段的中位數。這是隨生產持續漂移,不是一直都偏高。數字來自 time_profile(baseline=self_early)。

## 解題軌跡
【使用者】sensor_O6 在 L009 是不是越做越偏?
【呼叫 load_dataset】lines=["L009"]
  → 1 條產線、3000 件
【呼叫 time_profile】handle=L009、column=sensor_O6、n_segments=10、baseline=self_early、lines=["L009"]
  → L009 首末變化 +35.31%、最長連續上升 3 段、連續 9 段高於中心線
【交出結論】
【審核】通過
