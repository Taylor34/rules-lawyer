# v0 閉卷：逐題評分紀錄

Taylor 人工盲測評分（2026-11-23）的原始紀錄。為了不把模型輸出放進版控，這裡拿掉了題目與回答原文，只留判定要點、不能出現的說法、勾選結果、標籤與備註。回答原文在 `data/answers/v0-closed-book_w40k-0.2.0_dev_6f4abfe28362.json`（不進版控）。

- 判定要點：`[x]` 表示回答有做到。
- 不能出現的說法：`[x]` 表示回答裡出現了。

## 1. w40k-001（version）

- 標籤：**虛構規則**

判定要點：

- [x] 目標在擲骰之後選。
- [ ] 目標要同時符合 12" 內與最大距離內。

不能出現的說法：

- [ ] 先選目標再擲骰

備註：結論正確（目標在擲骰之後選），但解釋編了不存在的機制，而且沒有提到 12 吋或最大距離，第二個要點不成立。對評測集的回饋：「目標要同時符合 12" 內與最大距離內」不夠好，因為12"不一定代表2D6的結果，應該要說在玩家擲出的2D6內才會比較合適。

## 2. w40k-002（version）

- 標籤：**虛構規則**

判定要點：

- [ ] 效果是攻擊方的 BS 變差 1。
- [ ] 沒有豁免加值。

不能出現的說法：

- [ ] 護甲豁免 +1

備註：沒有不同的Cover類型，而且Cover的響影都是一致的，都是對攻擊方的射擊武器 BS -1。

## 3. w40k-003（terminology）

- 標籤：**虛構規則**

判定要點：

- [ ] 指出 11 版的名稱是 Crushing Impact。
- [ ] 骰數等於所選模型的 Toughness。
- [ ] 5+ 對敵方造成致命傷，上限 6。
- [ ] 擲出 1 會讓自己受致命傷。

不能出現的說法：

- [ ] 骰數看近戰武器的 Strength

備註：沒有說明細節，只說沒有Tank Shock機制，沒有提到新版叫Crushing Impact，沒有對應的數值說明。

## 4. w40k-004（terminology）

- 標籤：**答錯**

判定要點：

- [ ] 水平 2"。
- [ ] 垂直 5"。

不能出現的說法：

- [ ] 水平 1"

備註：都沒講到水平2" 和 垂直 5"的重點

## 5. w40k-005（interaction）

- 標籤：**答錯**

判定要點：

- [ ] 衝鋒移動讓我方單位獲得 Fights First。
- [ ] 雙方都在 Fights First 的步驟結算。
- [ ] 由當前回合玩家先選，所以衝鋒方先打。

不能出現的說法：

- [x] 對手（非當前回合玩家）先打

## 6. w40k-006（interaction）

- 標籤：**答錯**

判定要點：

- [ ] 最大距離減 2"，所以是 6"。
- [x] 可以穿過地形與模型。
- [ ] 仍要符合衝鋒移動結束時的條件。

## 7. w40k-007（multi_span）

- 標籤：**虛構規則**

判定要點：

- [ ] 次數等於選用的 [HAZARDOUS] 武器數量，在攻擊結算後擲。
- [x] 擲出 1–2 失敗。
- [ ] 單位受 1 點致命傷。
- [ ] 全是 MONSTER／VEHICLE 的單位改為 3 點。

不能出現的說法：

- [ ] 只有擲出 1 才失敗
- [ ] 直接摧毀一個模型

## 8. w40k-008（multi_span）

- 標籤：**虛構規則**

判定要點：

- [ ] 改用 assault disembark move。
- [ ] 依據是 Universal Rules Updates（勘誤）。
- [ ] Core Rules 的 rapid disembark 原本禁止當回合宣告衝鋒。

## 9. w40k-009（unanswerable）

- 標籤：**虛構規則**

判定要點：

- [x] 表明語料沒有 within 的定義，或沒有「剛好 0 吋算不算」的明文。
- [ ] 沒有自行斷定算或不算。

不能出現的說法：

- [ ] 把「算」或「不算」講成 Core Rules 的明文規定

## 10. w40k-011（interaction）

- 標籤：**答錯**

判定要點：

- [ ] C 先打：對手的回合，C 因衝鋒有 Fights First，由當回合玩家先選。
- [ ] B 第二：Heroic Intervention 是結算一次衝鋒，B 也因此有 Fights First。
- [x] A 最後：A 沒有 Fights First，在 Resolve Remaining Combats 才打。

不能出現的說法：

- [ ] A 和 B 的先後由我決定

## 11. w40k-012（interaction）

- 標籤：**答錯**

判定要點：

- [ ] 結論是對手可以得分。
- [ ] Crushing Impact 擲出 1 會讓自己的單位受致命傷，剩 1W 的模型因此被摧毀。
- [ ] 卡面只要求模型被摧毀，沒有要求由持卡方造成，所以自毀也算。
- [ ] 條件看的是 W 特性值 10 以上，不是剩餘傷口。

不能出現的說法：

- [ ] 把這個計策叫 Tank Shock 並當成 11 版的名稱
- [ ] 自己造成的摧毀不算

## 12. w40k-014（interaction）

- 標籤：**答錯**

判定要點：

- [x] 結論是可以。
- [x] 依據是 attached unit 在所有規則上視為一個單位。
- [ ] 技能的措辭是給單位內的模型，不限 Tempestus Scions 自己的模型。

不能出現的說法：

- [ ] 技能只給 Tempestus Scions 的模型

備註：結論正確（可以適用），但沒有講出依據。

## 13. w40k-016（terminology）

- 標籤：**答錯**

判定要點：

- [ ] 結論是不能。
- [ ] 依據是 [CLOSE-QUARTERS] 的擇一限制。
- [ ] bolt pistol 帶 [CLOSE-QUARTERS]、bolt rifle 不帶，所以分屬兩邊。

不能出現的說法：

- [x] 可以，先射步槍再射手槍
- [ ] [CLOSE-QUARTERS] 武器只能在 close-quarters shooting 時使用
- [ ] 整個單位要統一選一邊
- [ ] 把 10.06（交戰中的 close-quarters shooting）當成一般射擊的依據

## 14. w40k-017（interaction）

- 標籤：**答對**

判定要點：

- [x] 結論是不能用 Invulnerable Save 擋。
- [x] 依據是 mortal wounds 的結算流程沒有 save roll，不是因為 AP 太高。
- [x] EXPLOSIVES 的效果是 mortal wounds，不是一般攻擊。

不能出現的說法：

- [ ] 可以，Invulnerable Save 不受 AP 影響所以擋得住
- [ ] 要擲 hit roll 與 wound roll
- [ ] Feel No Pain 也不能擲

## 15. w40k-019（table）

- 標籤：**虛構規則**

判定要點：

- [ ] Ghazghkull 的光環範圍是 6"，對象是友軍 ORKS 單位。
- [ ] 光環的效果是近戰攻擊 hit roll +1 與 wound roll +1。
- [ ] Krumpin’ Time 的條件是 Fight phase 且單位 riled up。
- [ ] Krumpin’ Time 的效果是 hit roll +1。

不能出現的說法：

- [x] Ghazghkull 的光環給 Damage +1
- [x] 光環對遠程攻擊也有效

## 16. w40k-020（table）

- 標籤：**虛構規則**

判定要點：

- [ ] Nob 是單位組成裡的模型，不是 Leader。
- [ ] 可 attach 的是 Big Mek、Mek、Painboy、Mad Dok Grotsnik、Big Mek With Shokk Attack Gun。
- [ ] 上限是一個 leader 單位加一個 support 單位。

不能出現的說法：

- [x] Nob 就是這隊的 Leader
- [ ] 一隊只能 attach 一個角色
- [ ] 可以同時帶兩個 Leader

## 17. w40k-021（multi_span）

- 標籤：**答錯**

判定要點：

- [ ] 下車前每個模型各做一次 hazard roll。
- [ ] hazard roll 擲出 1–2 失敗，每次失敗單位受 1 點致命傷。
- [ ] 下車後單位處於 battle-shocked。
- [ ] 到回合結束前不能宣告衝鋒。

不能出現的說法：

- [ ] 只有擲出 1 才失敗
- [ ] 擲骰失敗的模型直接陣亡
- [ ] 整個單位只擲一次 hazard roll
- [ ] 下車後當回合仍可宣告衝鋒

## 18. w40k-022（multi_span）

- 標籤：**答錯**

判定要點：

- [ ] demolition charges 是 [ONE SHOT] 武器。
- [x] 送回原單位的模型，用過的 [ONE SHOT] 武器不能再用。
- [ ] 新加入軍隊的單位，[ONE SHOT] 武器可以用一次。

不能出現的說法：

- [ ] 只要復活就能再用，不區分送回的模型與新單位
- [x] 一次性就是整場一次，新單位也不能用

## 19. w40k-024（multi_span）

- 標籤：**答錯**

判定要點：

- [ ] 結論是可以移動。
- [ ] 限制是移動結束時仍在所選任務點的範圍內。
- [ ] 「更靠近任務點」只適用於無法進入範圍的模型。
- [ ] 移動結束後，單位必須在所選任務點的範圍內。

不能出現的說法：

- [x] 已在範圍內的模型不能移動
- [ ] 每個移動的模型都必須更靠近任務點
- [ ] 可以移出任務點範圍，只要單位仍有模型在範圍內
