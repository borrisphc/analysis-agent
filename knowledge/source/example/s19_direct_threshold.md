---
kind: example
executable: true
applies_to: 查詢題:指定參數與門檻,問會攔多少
should_retrieve:
- 指定門檻下會攔掉多少?
---
# 解題範例:sensor_Q3 上限設 104.3 的話,L019 會被攔幾成?全廠呢?

這是某一組資料的完整解題過程,示範方法怎麼一步一步走、在哪裡被糾正。結論只適用當時那組資料;換一組資料要重新查,不要照抄結論裡的參數與數字。

## 原始提問
sensor_Q3 上限設 104.3 的話,L019 會被攔幾成?全廠呢?

## 答案
sensor_Q3 上限 104.3 時,L019 被攔下 3.10%(約 93 件),全廠整體攔截率 0.18%,共 3 條產線有產品被攔到(L004 0.50%、L009 0.07%)。數字來自 evaluate_threshold(handle=全廠、thresholds=[104.3]、lines=[L019])。

## 解題軌跡
【使用者】sensor_Q3 上限設 104.3 的話,L019 會被攔幾成?全廠呢?
【呼叫 load_dataset】(不帶參數)
  → 20 條產線、60000 件
【呼叫 evaluate_threshold】handle=全廠、column=sensor_Q3、direction=upper、thresholds=[104.3]、lines=["L019"]
  → 門檻 104.3:L019 3.10%;全廠 0.18%、3 條產線
【交出結論】
【審核】通過
