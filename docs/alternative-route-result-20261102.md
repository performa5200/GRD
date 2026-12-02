# 其他加速路線：本輪結論

## 可供實測的新候選：延後係數讀取

`deferred_coefficient_probe.py` 直接從 hash 鎖定的 OVERFLOWFOLD 核心調整控制流程。先完成色度範圍判斷，確定使用一般加法才讀取一般係數；若第三層判斷需要係數，讀取後的成功分支跳過共用入口的重複讀取。直接進入截斷處理的分支則只讀獨立 byte 係數。

這不是快取、改表內容或延後整張影像到背景。相同輸出，核心增加32 bytes；中性及邊界測試指令數不變，混合減少2.33%、隨機減少5.40%、極端色度減少9.52%。後者係數讀取減半。通過行核心、輸出韌體hook重載、原廠檔案validator與差異範圍檢查。詳見 candidate-tando-deferred-r1/README.md。實機改善未測。

## 原廠 JPEG 路徑

新匯出 `../native-jpeg-predictor-20261102.txt` 再次核對0x10f984：快速沿用參數成功時直接離開；失敗才進薄取樣及調整。舊照片已有快速路徑成功紀錄。維持尺寸／品質／大小驗收下，目前沒有已證明可刪除的普遍重做步驟。不能把每個stage counter視為一次全圖編碼。

## CC2 硬體替代路徑

新匯出 native-cc2-init/controls/feature/slope-owner-20261102.txt。

- 0x171e3c寫0x1201803c，驗證bits16..17的slope為0..2；0x90c4c只保留該slope選值並清低十位，0x91e78呼叫它時傳0。同一設定流程有ENH參數，不能把slope當成已確認的亮度到色度曲線。
- 0x1721c0寫0x1201807c，與前者相同結構offset但不同base；不能誤判為同一register互相覆蓋。
- 原始Thumb BL編碼掃描找到0x1719d0的候選呼叫0x168f28，附近原廠assert明示afRect；0x1719e8的候選呼叫0x1696b2附近明示aeRect。這說明CC2也含對焦／測光控制。這兩個caller在既有Ghidra沒有function，尚未完成完整控制流分析。
- 0x171a00/0x171b74/0x171cb4的signed I/Q欄位沒有在這次halfword對齊Thumb BL掃描找到直接呼叫。此範圍不涵蓋間接呼叫或ARM呼叫，不能斷言沒有使用。

硬體完全取代軟體仍缺「確切轉換公式、捕捉模式啟用路徑、參數恢復」三項證據；本輪不改這些register。只有名稱或欄位範圍不足以宣稱可保留現有效果並達到1秒。
