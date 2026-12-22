---
kind: example
executable: true
applies_to: 指定要找卡控標準、攔問題品又不誤攔對照產線(Human in the loop)
should_retrieve:
- 要收緊哪個參數的卡控標準,才能攔下 L009 的問題品?
- 訂新的卡控標準,又不能誤攔正常產線
---
# 解題範例:L009 退貨率 8%,其他產線都在 0.1% 以下,出廠檢驗卻全數通過。

這是某一組資料的完整解題過程,示範方法怎麼一步一步走、在哪裡被糾正。結論只適用當時那組資料;換一組資料要重新查,不要照抄結論裡的參數與數字。

## 原始提問
L009 退貨率 8%,其他產線都在 0.1% 以下,出廠檢驗卻全數通過。
要訂哪一個 Sensor 量測參數的新卡控標準,才能把 L009 的問題品擋下來,又不會誤攔 L005、L016?

## 報告
### 問題
L009 退貨率 8%,其他產線都在 0.1% 以下,出廠檢驗卻全數通過。要訂哪一個 Sensor 量測參數的新卡控標準,才能把 L009 的問題品擋下來,又不會誤攔 L005、L016?

### 結論
新增卡控標準「sensor_O6 不得高於 109.58」;L009 超出卡控標準的比例 8.07%,對應其 8% 退貨率;L005、L016 為 0;全廠良率損失 0.83%,共 7 條產線受影響。建議對 O 站設備點檢,確認劣化後換件。

### 異常項目定位
L009 分別與 L005、L016 跑 compare_groups,各一次、不合併。排除了 G 站(u_percent 倍數 3.6–6.4,比值不可信)、R 站與 J 站(u_percent 1.09–1.71,自身波動過大)、M 站、S 站與 C 站(兩次比較方向相反,是對照產線之間本來的差異);同一站只取排名最前一項。剩下三個候選:
- N 站 sensor_N5(比值 0.39/0.35、兩次同向、u_percent 倍數約 1)
- D 站 sensor_D1(比值 0.27/0.25、兩次同向、u_percent 倍數約 1)
- O 站 sensor_O6(比值 0.20/0.20、兩次同向、u_percent 倍數約 1)

### 量化卡控標準
門檻用全廠識別碼 + target_line=L009、target_rate=0.08 由 evaluate_threshold 算出,讓 L009 被攔掉的比例貼近它的退貨率。

| 參數 | 門檻 | L009 攔截率 | 全廠影響 | 受影響產線數 | 首末變化 |
|------|------|------|------|------|------|
| sensor_N5 | 105.39 | 8.03% | 9.07% | 11 | +0.18% |
| sensor_D1 | 68.69 | 8.07% | 0.40% | 1 | -0.55% |
| sensor_O6 | 109.58 | 8.07% | 0.83% | 7 | +35.31% |

sensor_N5 的全廠代價 9.07%,是另外兩個的 10 倍以上,排除;sensor_D1(0.40%)與 sensor_O6(0.83%)代價相當,都留到時序特徵鑑定。

### 時序特徵鑑定
各候選用只含 L009 的識別碼跑 time_profile(baseline=self_early)。sensor_O6 首末變化 +35.31%,隨生產持續漂移,是這次問題的成因;sensor_D1 首末變化 -0.55%,一直都偏高、沒有隨時間變化,即使全廠代價更小也不是成因。處置:用 sensor_O6 的卡控標準攔下問題品,並對 O 站設備點檢、換件。

## 解題軌跡
【使用者】L009 退貨率 8%,其他產線都在 0.1% 以下,出廠檢驗卻全數通過。
要訂哪一個 Sensor 量測參數的新卡控標準,才能把 L009 的問題品擋下來,又不會誤攔 L005、L016?
【呼叫 load_dataset】(不帶參數)
  → 20 條產線、60000 件
【呼叫 load_dataset】lines=["L009"]
  → 1 條產線、3000 件
【呼叫 load_dataset】lines=["L005"]
  → 1 條產線、3000 件
【呼叫 load_dataset】lines=["L016"]
  → 1 條產線、3000 件
【呼叫 compare_groups】handle_good=L005、handle_bad=L009、top_n=90
  → 排名前 5:sensor_N5(比值 0.39、u 倍數 0.9)、sensor_G5(比值 0.31、u 倍數 6.4)、sensor_G1(比值 0.31、u 倍數 6.1)、sensor_G3(比值 0.31、u 倍數 6.2)、sensor_G6(比值 0.30、u 倍數 5.8)
【呼叫 compare_groups】handle_good=L016、handle_bad=L009、top_n=90
  → 排名前 5:sensor_N5(比值 0.35、u 倍數 0.9)、sensor_N3(比值 0.25、u 倍數 1.0)、sensor_D1(比值 0.25、u 倍數 0.8)、sensor_N1(比值 0.25、u 倍數 1.0)、sensor_N4(比值 0.25、u 倍數 0.9)
【提交候選】
- N 站 sensor_N5(比值 0.39/0.35、兩次同向、u_percent 倍數約 1)
- D 站 sensor_D1(比值 0.27/0.25、兩次同向、u_percent 倍數約 1)
- O 站 sensor_O6(比值 0.20/0.20、兩次同向、u_percent 倍數約 1)
(說明:排除了 G 站(u_percent 倍數 3.6–6.4,比值不可信)、R 站與 J 站(u_percent 1.09–1.71,自身波動過大)、M 站、S 站與 C 站(兩次比較方向相反,是對照產線之間本來的差異);同一站只取排名最前一項;取前 3 個不同站。)
【審核】通過
【模型】候選:
- N 站 sensor_N5(比值 0.39/0.35、兩次同向、u_percent 倍數約 1)
- D 站 sensor_D1(比值 0.27/0.25、兩次同向、u_percent 倍數約 1)
- O 站 sensor_O6(比值 0.20/0.20、兩次同向、u_percent 倍數約 1)

以上候選要照這樣做門檻評估嗎?可以刪、可以加。
【使用者】可以
【呼叫 evaluate_threshold】handle=全廠、column=sensor_N5、direction=upper、target_line=L009、target_rate=0.08
  → 依 L009 攔 8% 算出門檻;門檻 105.39:L009 8.03%、L005 0.00%、L016 0.00%;全廠 9.07%、11 條產線
【呼叫 evaluate_threshold】handle=全廠、column=sensor_D1、direction=upper、target_line=L009、target_rate=0.08
  → 依 L009 攔 8% 算出門檻;門檻 68.69:L009 8.07%、L005 0.00%、L016 0.00%;全廠 0.40%、1 條產線
【呼叫 evaluate_threshold】handle=全廠、column=sensor_O6、direction=upper、target_line=L009、target_rate=0.08
  → 依 L009 攔 8% 算出門檻;門檻 109.58:L009 8.07%、L005 0.00%、L016 0.00%;全廠 0.83%、7 條產線
【呼叫 time_profile】handle=L009、column=sensor_N5、n_segments=10、baseline=self_early、lines=["L009"]
  → L009 首末變化 +0.18%
【呼叫 time_profile】handle=L009、column=sensor_D1、n_segments=10、baseline=self_early、lines=["L009"]
  → L009 首末變化 -0.55%
【呼叫 time_profile】handle=L009、column=sensor_O6、n_segments=10、baseline=self_early、lines=["L009"]
  → L009 首末變化 +35.31%
【交出結論】
【審核】通過
