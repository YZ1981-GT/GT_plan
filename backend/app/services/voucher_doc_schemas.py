"""函证替代程序与凭证识别共用的单据字段结构。

从 ``routers/wp_render_strategies/_confirmation_alt_doc_ocr.py`` 原样抽出。
字段键与前端 ``alternativeDocMapping.ts`` 一致，不要在这里加抽凭专用列
（分录明细、附件张数、制单人）——那会改函证提示词，并让映射守卫对不上。
抽凭多出来的列由识别任务自己的输出结构承载。
"""

from __future__ import annotations

#: 单据类型 → 字段（键与前端 ``alternativeDocMapping.ts`` 的映射值一致，守卫读本文件比对）
DOCUMENT_SCHEMAS: dict[str, dict[str, str]] = {
    "bank_receipt": {
        "date": "回单 / 交易日期（YYYY-MM-DD）",
        "doc_no": "回单编号或交易流水号",
        "payer": "付款方（付款人）名称",
        "payee": "收款方（收款人）名称",
        "amount": "金额（数字）",
        "summary": "摘要 / 用途",
    },
    "invoice": {
        "date": "开票日期（YYYY-MM-DD）",
        "doc_no": "发票号码",
        "seller": "销售方名称",
        "buyer": "购买方名称",
        "amount": "价税合计金额（数字）",
        "product": "货物或应税劳务、服务名称",
    },
    "shipping": {
        "date": "单据日期（YYYY-MM-DD）",
        "doc_no": "单据编号（出库单 / 运输单 / 签收单 / 入库单 / 验收单号）",
        "product": "品名 / 资产名称",
        "spec": "规格型号",
        "unit": "计量单位",
        "qty": "数量（数字）",
        "amount": "单据载明或确认的金额（数字）",
        "keeper": "仓库保管员",
        "shipper": "发货人",
        "carrier": "运输公司 / 承运人",
        "address": "运输地址 / 收货地址",
        "signer": "签收人",
        "stamp_type": "盖章类型（公章 / 收货专用章 / 合同章等）",
        "stamp_entity": "盖章单位名称",
        "sign_info": "签字、签章信息摘要",
    },
    "statement": {
        "date": "对账单日期 / 截止日（YYYY-MM-DD）",
        "counterparty": "对方单位 / 开户机构名称",
        "variety": "证券或产品名称（持仓品种）",
        "qty": "持仓数量（数字）",
        "market_value": "市值（数字）",
        "counterparty_balance": "对方记录的余额（数字）",
        "own_balance": "本方（被审计单位）记录的余额（数字）",
        "trade_date": "交易确认 / 交割日期（YYYY-MM-DD）",
        "trade_qty": "成交数量（数字）",
        "trade_price": "成交价（数字）",
        "trade_amount": "成交金额（数字）",
        "fee": "手续费等交易费用（数字）",
        "net_amount": "净收入 / 净额（数字）",
    },
    "contract": {
        "date": "签订日期（YYYY-MM-DD）",
        "doc_no": "合同 / 协议 / 借据编号",
        "counterparty": "对方单位名称",
        "amount": "合同 / 协议金额（数字）",
        "term": "期限（借款期限 / 租赁期等）",
        "ratio": "比例（预收 / 预付 / 投资比例等，原文照录）",
        "terms": "主要条款摘要",
    },
    "voucher": {
        "date": "凭证日期（YYYY-MM-DD）",
        "doc_no": "凭证编号",
        "summary": "摘要 / 业务内容",
        "counter_account": "对方科目",
        "detail_account": "明细科目",
        "amount": "金额（数字）",
        "product": "品名",
        "qty": "数量（数字）",
    },
}

DOCUMENT_CONTEXTS: dict[str, str] = {
    "bank_receipt": "银行回单 / 回款单 / 电子回单",
    "invoice": "增值税发票 / 销售或采购发票",
    "shipping": "出库单、运输单、签收单、入库单、验收单等发运 / 物流单据",
    "statement": "证券账户对账单、持仓证明、交割单或往来对账单",
    "contract": "合同、协议、借据或抵押 / 担保 / 租赁合同",
    "voucher": "记账凭证",
}

#: 单据类型 → 附件缺省证据类型（请求带了 evidence_type 就用请求的）
DOCUMENT_EVIDENCE_TYPES: dict[str, str] = {
    "bank_receipt": "voucher",
    "invoice": "voucher",
    "shipping": "voucher",
    "statement": "support",
    "contract": "contract",
    "voucher": "voucher",
}

NUMERIC_FIELDS = frozenset({
    "amount", "qty", "market_value", "counterparty_balance", "own_balance",
    "trade_qty", "trade_price", "trade_amount", "fee", "net_amount",
})
