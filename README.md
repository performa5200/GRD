# Ricoh GR DIGITAL (2.40) — T&O / SNAP 客製韌體與效能研究

本專案整理 Ricoh GR DIGITAL（韌體 2.40）客製化 **設定二 T&O（青橘電影色調）** 與 **SNAP 對焦距離試驗** 的研究紀錄、建置與離線驗證腳本、實機測試報告，以及目前最穩定快速的實機交付版 **`T&O SRAM R1`**。

## 目前推薦交付韌體（`firmware-for-sd/`）

| 檔案 | 說明 | 大小 | SHA-256 |
|---|---|---:|---|
| `firmware-for-sd/qrflect3` | **T&O SRAM R1 + SNAP R3**（實機驗證穩定、色調一致、5 次閃燈可拍） | 2,202,472 bytes | `e6e68b07af6d0deecf456f27355bf7da15905495c30030f0846519d6b83a0db8` |
| `firmware-for-sd/qrflect7` | 原廠 2.40 搭配檔（未修改） | 31,914 bytes | `1dd1a9d9cb2d5a8386b059722c01ac025f10dbe5f507c7cdb9f5d486f9c21c3f` |

寫入 SD 卡根目錄前請核對 `SHA256SUMS.txt`，並維持保護流程：**核對來源雜湊 → 備份卡上原檔 → 僅覆寫 `qrflect3` → `fsync` → 讀回雜湊核對**。

## 效能與結構研究結論（2026-12-02）

1. **On-Chip SRAM 執行（`T&O SRAM R1`，目前採用）**
   - 定位出 Ricoh 原廠 On-Chip SRAM 覆蓋區（`0x12200000`–`0x122014ff`，Slot 0，5,376 bytes，在一般靜態拍照時完全閒置，與 Slot 1 `ExtAf` `0x12201500` 不重疊，且全系統 5 個原生 SRAM 模組均未啟用 `SRAM Stack`）。
   - 透過原廠 Slot 0 Semaphore（`*0x1a924c`）與參考計數型硬體閘門（`0x0848ec` / `0x08492c`，控制 `0x12000020` bit 0 & 3），於 `master_adapter` 期間將 `table`（512B）＋ `row_core`（580B）＝ 1,092 bytes 複製至 `0x12200000` 執行，並在 Semaphore 忙碌或為 NULL 時自動退回原 ROM `plane_loop`。
   - **實機結果**：穩定性正常、色調與 DEFERRED R1 逐位元組一致，可拍前等待收斂至 **5 次 LED 閃燈**（優於 DEFERRED R1 的 5–8 次）。
2. **SRAM 分塊搬運（`T&O SRAM-TILE R1`，已測試未採用）**
   - 利用 `0x157bac` CPU `memcpy` 將 Y/C 以 1,632 bytes 分塊搬進 SRAM（`0x12200500` / `0x12200c00`）運算後寫回；實機穩定但增至 **6 次閃燈**，已回復至 `T&O SRAM R1`。
3. **其餘結構路線排除**
   - **原廠下游 CPU 融合**：拍攝下游剩餘 8 個 callee（`0x998c0`、`0x50018`、`0x98f34`、`0x166598`、`0x167370`、`0x166e10`、`0x69f64`、`0x40804`）全為硬體 ISP／CCD 暫存器與狀態設定，無隱藏 CPU 逐像素迴圈。
   - **CC2 硬體色彩替代**：`Driver\src\sdl_cc2_drv.c` 僅提供單色固定色度（`cfr/cfb`）與 I/Q 選色框，無依亮度 Y 分段的 64-bin 青橘偏移查表原語。
   - **硬體 DMA（`0x01ffec`）**：雖支援雙向 SDRAM↔SRAM 32B burst，但僅限 4 KB SRAM 視窗（`0x12200000..0x12200fff`）且每次呼叫皆採同步 IRQ＋RTOS Semaphore 等待，全圖需 >2.2 萬次中斷與排程切換，RTOS 開銷過高。
   - **已放棄項目**：設定一 `CLEAN`（9×9×9 LUT）曾導致實機死機，本專案不包含任何 `candidate-clean-*` 產物。

## 目錄結構

- `firmware-for-sd/`：已驗證的 `T&O SRAM R1` 可寫卡檔案（`qrflect3`、`qrflect7`）
- `scripts/`：韌體建置、Unicorn 離線模擬、原廠 Flash Validator、安全寫卡與 MakerNotes 讀取腳本
- `reports/`：`sram-r1`、`sram-tile-r1`、`deferred-r1` 的離線驗證、差異範圍、寫卡收據與實機照片統計
- `docs/`：前期交接說明與記憶體／快取／CC2／管線研究文件
