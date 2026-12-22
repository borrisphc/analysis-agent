---
kind: example
executable: true
applies_to: 指定要找卡控標準、攔問題品又不誤攔對照產線(Human in the loop)
should_retrieve:
- 要收緊哪個參數的卡控標準,才能攔下 L019 的問題品?
- 訂新的卡控標準,又不能誤攔正常產線
---
# 解題範例:L019 退貨率 3%、其他產線都在 0.1% 以下,出廠檢驗卻沒擋到。

這是某一組資料的完整解題過程,示範方法怎麼一步一步走、在哪裡被糾正。結論只適用當時那組資料;換一組資料要重新查,不要照抄結論裡的參數與數字。

## 原始提問
L019 退貨率 3%、其他產線都在 0.1% 以下,出廠檢驗卻沒擋到。
收緊哪一項 Sensor 量測參數的卡控標準,能攔下 L019 的問題品、又不誤攔 L010 和 L007?

## 報告
### 問題
L019 退貨率 3%、其他產線都在 0.1% 以下,出廠檢驗卻沒擋到。收緊哪一項 Sensor 量測參數的卡控標準,能攔下 L019 的問題品、又不誤攔 L010 和 L007?

### 結論
新增卡控標準「sensor_Q3 不得高於 104.32」;L019 超出卡控標準的比例 3.03%,對應其 3% 退貨率;L010、L007 為 0;全廠良率損失 0.18%,共 3 條產線受影響。建議對 Q 站設備點檢,確認劣化後換件。

### 異常項目定位
L019 分別與 L010、L007 跑 compare_groups,各一次、不合併。排除了 J 站(u_percent 倍數 6.5–7.2,比值不可信)、S 站(u_percent 倍數 10.4–11.2,比值不可信)、F 站與 H 站(兩次比較方向相反,是對照產線之間本來的差異);同一站只取排名最前一項。剩下三個候選:
- E 站 sensor_E4(比值 0.38/0.35、兩次同向、u_percent 倍數約 1)
- M 站 sensor_M3(比值 0.25/0.26、兩次同向、u_percent 倍數約 1)
- Q 站 sensor_Q3(比值 0.25/0.25、兩次同向、u_percent 倍數約 1)

### 量化卡控標準
門檻用全廠識別碼 + target_line=L019、target_rate=0.03 由 evaluate_threshold 算出,讓 L019 被攔掉的比例貼近它的退貨率。

| 參數 | 門檻 | L019 攔截率 | 全廠影響 | 受影響產線數 | 首末變化 |
|------|------|------|------|------|------|
| sensor_E4 | 103.96 | 2.93% | 5.76% | 10 | -0.14% |
| sensor_M3 | 81.28 | 3.00% | 0.15% | 1 | +0.25% |
| sensor_Q3 | 104.32 | 3.03% | 0.18% | 3 | +31.15% |

sensor_E4 的全廠代價 5.76%,是另外兩個的 30 倍以上,排除;sensor_M3(0.15%)與 sensor_Q3(0.18%)代價相當,都留到時序特徵鑑定。

### 時序特徵鑑定
各候選用只含 L019 的識別碼跑 time_profile(baseline=self_early)。sensor_Q3 首末變化 +31.15%,隨生產持續漂移,是這次問題的成因;sensor_M3 首末變化 +0.25%,一直都偏高、沒有隨時間變化,即使全廠代價更小也不是成因。處置:用 sensor_Q3 的卡控標準攔下問題品,並對 Q 站設備點檢、換件。

## 解題軌跡
【使用者】L019 退貨率 3%、其他產線都在 0.1% 以下,出廠檢驗卻沒擋到。
收緊哪一項 Sensor 量測參數的卡控標準,能攔下 L019 的問題品、又不誤攔 L010 和 L007?
【呼叫 load_dataset】(不帶參數)
  → 20 條產線、60000 件
【呼叫 load_dataset】lines=["L019"]
  → 1 條產線、3000 件
【呼叫 load_dataset】lines=["L010"]
  → 1 條產線、3000 件
【呼叫 load_dataset】lines=["L007"]
  → 1 條產線、3000 件
【呼叫 compare_groups】handle_good=L010、handle_bad=L019、top_n=90
  → 排名前 5:sensor_E4(比值 0.38、u 倍數 1.3)、sensor_J5(比值 0.32、u 倍數 7.2)、sensor_J2(比值 0.32、u 倍數 6.9)、sensor_J1(比值 0.31、u 倍數 6.5)、sensor_J6(比值 0.31、u 倍數 6.7)
【呼叫 compare_groups】handle_good=L007、handle_bad=L019、top_n=90
  → 排名前 5:sensor_S5(比值 0.50、u 倍數 11.0)、sensor_S4(比值 0.50、u 倍數 11.2)、sensor_S6(比值 0.50、u 倍數 11.2)、sensor_S3(比值 0.50、u 倍數 10.7)、sensor_S1(比值 0.50、u 倍數 10.4)
【提交候選】
- E 站 sensor_E4(比值 0.38/0.35、兩次同向、u_percent 倍數約 1)
- M 站 sensor_M3(比值 0.25/0.26、兩次同向、u_percent 倍數約 1)
- Q 站 sensor_Q3(比值 0.25/0.25、兩次同向、u_percent 倍數約 1)
(說明:排除了 J 站(u_percent 倍數 6.5–7.2,比值不可信)、S 站(u_percent 倍數 10.4–11.2,比值不可信)、F 站與 H 站(兩次比較方向相反,是對照產線之間本來的差異);同一站只取排名最前一項;取前 3 個不同站。)
【審核】通過
【模型】候選:
- E 站 sensor_E4(比值 0.38/0.35、兩次同向、u_percent 倍數約 1)
- M 站 sensor_M3(比值 0.25/0.26、兩次同向、u_percent 倍數約 1)
- Q 站 sensor_Q3(比值 0.25/0.25、兩次同向、u_percent 倍數約 1)

以上候選要照這樣做門檻評估嗎?可以刪、可以加。
【使用者】可以
【呼叫 evaluate_threshold】handle=全廠、column=sensor_E4、direction=upper、target_line=L019、target_rate=0.03
  → 依 L019 攔 3% 算出門檻;門檻 103.96:L019 2.93%、L010 0.00%、L007 0.00%;全廠 5.76%、10 條產線
【呼叫 evaluate_threshold】handle=全廠、column=sensor_M3、direction=upper、target_line=L019、target_rate=0.03
  → 依 L019 攔 3% 算出門檻;門檻 81.28:L019 3.00%、L010 0.00%、L007 0.00%;全廠 0.15%、1 條產線
【呼叫 evaluate_threshold】handle=全廠、column=sensor_Q3、direction=upper、target_line=L019、target_rate=0.03
  → 依 L019 攔 3% 算出門檻;門檻 104.32:L019 3.03%、L010 0.00%、L007 0.00%;全廠 0.18%、3 條產線
【呼叫 time_profile】handle=L019、column=sensor_E4、n_segments=10、baseline=self_early、lines=["L019"]
  → L019 首末變化 -0.14%
【呼叫 time_profile】handle=L019、column=sensor_M3、n_segments=10、baseline=self_early、lines=["L019"]
  → L019 首末變化 +0.25%
【呼叫 time_profile】handle=L019、column=sensor_Q3、n_segments=10、baseline=self_early、lines=["L019"]
  → L019 首末變化 +31.15%
【交出結論】
【審核】通過
