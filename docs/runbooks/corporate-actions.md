# 公司行为未入库

**触发**：结算出现 `unsettleable/corporate_action`，或价格单日跳变超过 30%。

**你要做的**：核对公司 8-K / IR 公告与行情供应商的公告；把拆股、分红等补进 `corporate_actions`；重跑受影响的结算（追加 `settlement_version`）。原始参考报价不改。
