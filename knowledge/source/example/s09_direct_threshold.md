---
kind: example
executable: true
applies_to: 查詢題:指定參數與門檻,問會攔多少
should_retrieve:
- 指定門檻下會攔掉多少?
---
# 解題範例:如果 sensor_O6 卡在 109.6,L009 會擋掉多少件?

這是某一組資料的完整解題過程,示範方法怎麼一步一步走、在哪裡被糾正。結論只適用當時那組資料;換一組資料要重新查,不要照抄結論裡的參數與數字。

## 原始提問
如果 sensor_O6 卡在 109.6,L009 會擋掉多少件?

## 答案
sensor_O6 上限 109.6 時,L009 被攔下 8.03%(約 241 件),全廠整體攔截率 0.83%,共 7 條產線有產品被攔到,其中 L020 4.73%、L002 2.57% 被攔得最多。數字來自 evaluate_threshold(handle=全廠、thresholds=[109.6]、lines=[L009])。

## 解題軌跡
【使用者】如果 sensor_O6 卡在 109.6,L009 會擋掉多少件?
【呼叫 load_dataset】(不帶參數)
  → 20 條產線、60000 件
【呼叫 evaluate_threshold】handle=全廠、column=sensor_O6、direction=upper、thresholds=[109.6]、lines=["L009"]
  → 門檻 109.6:L009 8.03%;全廠 0.83%、7 條產線
【交出結論】
【審核】通過
