# -*- coding: utf-8 -*-
"""平台知识评测集：度量「本地模型对审计平台的懂行程度」。

设计（2026-12-20）：
- 题目全部来自平台真实复盘教训 / 操作铁律 / 术语表，答案钉死在题库，不写模糊判分。
- 判分三态：key 完全命中（关键标识符子串匹配）/ partial（沾边）/ miss。
- 用法：
    python backend/scripts/analyze/eval_platform_knowledge.py                # 全部题目
    python backend/scripts/analyze/eval_platform_knowledge.py --subject D1  # 只跑某科
    python backend/scripts/analyze/eval_platform_knowledge.py --limit 5     # 抽样冒烟
- 出题默认走本地推理网关 llama-swap（http 127.0.0.1:8100/v1，Key 读 D:/llm/api-key.txt，不入库），--model 可换。
- 结果写 JSON（backend/scripts/analyze/eval_results/eval_<ts>.json）供换模型/改配置前后对比。
- 评测只读：不发库、不发网（推理网关除外），可随时重跑。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "eval_results"
GATEWAY = "http://127.0.0.1:8100/v1/chat/completions"
API_KEY_FILE = Path(r"D:\llm\api-key.txt")  # llama-swap apiKeys 的来源文件，不入库不提交


def _load_api_key() -> str:
    if API_KEY_FILE.exists():
        k = API_KEY_FILE.read_text(encoding="utf-8").strip()
        if k:
            return k
    return "sk-local"

# ---------------------------------------------------------------------------
# 题库：每题 = 领域 / 问题 / 答案必须命中的关键标识符（≥1 全中即 key）
#   keys:    全部命中才算 key；任一命中算 partial 的基础
#   ban:     出现即 miss 的词（常见错误口径）
# ---------------------------------------------------------------------------

QUESTIONS = [
    # --- 迁移与数据库 ---
    {
        "subject": "migration",
        "q": "审计平台要新增一列，迁移文件怎么取号？（后端 migrations/V*.sql 的版本号规则，含撞号处置）",
        "keys": [["MigrationRunner"], ["最大", "+1", "最大版本"], ["撞号"]],
        "ban": ["alembic"],
        "note": "正确：运行时迁移非 alembic；取号 = max(磁盘含未跟踪, 共享库已应用)+1；撞号改未推送一侧",
    },
    {
        "subject": "migration",
        "q": "为什么开发服务器热重载后新加的 V*.sql 迁移没有落到本地库？",
        "keys": [["GT_BOOTSTRAP_DONE|reload.*跳过|reload 出的 worker|watch.*不|只监视"], ["MigrationRunner|启动|lifespan|startup"]],
        "ban": [],
        "note": "正确：run_uvicorn 启动时跑一次迁移后设 GT_BOOTSTRAP_DONE=1，reload 出的 worker 跳过",
    },
    {
        "subject": "migration",
        "q": "PG 里 ALTER TYPE ADD VALUE 后立刻用新值会报错吗？为什么？",
        "keys": [["事务"], ["不可事务内即用"]],
        "ban": [],
        "note": "正确：PG 的 ALTER TYPE ADD VALUE 不可在事务内即用新值",
    },
    {
        "subject": "migration",
        "q": "新写迁移时 CREATE TABLE 和 ALTER TABLE 必须带什么子句？为什么？",
        "keys": [["IF NOT EXISTS"], ["重复", "字母序"]],
        "ban": [],
        "note": "正确：按 version 数字去重，撞名字母序靠后者静默丢失",
    },
    # --- 权限与鉴权 ---
    {
        "subject": "auth",
        "q": "require_project_access('review') 放行哪些角色？和 edit 级的区别是什么？",
        "keys": [["质控", "EQCR"], ["review", "及以上"]],
        "ban": [],
        "note": "正确：review 放行 review 及以上（经理/合伙人）+EQCR+admin；edit 级放行编制类",
    },
    {
        "subject": "auth",
        "q": "鉴权测试只测「未登录 401」为什么不够？平台吃过什么亏？",
        "keys": [["只测 401|401 全绿"], ["Phase8|Phase 8|IDOR|横向越权|角色矩阵|403", "签不了|该放行|真能用|角色降级|降级"]],
        "ban": [],
        "note": "正确：Phase 8 曾全挂 edit 且只测 401 全绿，合伙人签不了字；必须测该放行的角色真能用",
    },
    {
        "subject": "auth",
        "q": "附注写操作走哪个鉴权门禁？它和 require_project_access 的关系？",
        "keys": [["require_note_edit_permission"], ["note:edit"]],
        "ban": [],
        "note": "正确：附注写走 require_note_edit_permission（review 及以上+EQCR 只读+note:edit 能力）",
    },
    # --- 试算表与回写 ---
    {
        "subject": "tb",
        "q": "审定数写入 trial_balance 走什么路径？为什么禁在 watch/onMounted 里调？",
        "keys": [["publish-to-tb"], ["二次确认"]],
        "ban": ["PUT trial-balance/writeback"],
        "note": "正确：唯一 POST /workpapers/{wpId}/audit-determination/publish-to-tb，必经二次确认；禁生命周期回调",
    },
    {
        "subject": "tb",
        "q": "trial_balance 的 v1 和 v2 口径区别？（借正贷负 vs 正数口径）",
        "keys": [["tb_balance", "v1"], ["trial_balance", "v2", "正数"]],
        "ban": [],
        "note": "正确：tb_balance=v1 借正贷负（前端方向列用），trial_balance=v2 正数口径",
    },
    {
        "subject": "tb",
        "q": "get_active_filter 是什么？为什么禁止裸写 TbX.is_deleted == False？",
        "keys": [["四表", "统一入口"], ["ledger_datasets", "status"]],
        "ban": [],
        "note": "正确：四表查询统一入口；可见性靠 status（staged/active/superseded）非 is_deleted",
    },
    {
        "subject": "tb",
        "q": "get_active_filter 的 fail-open 路径失败时对事务有什么影响？写入方该怎么防？",
        "keys": [["rollback", "整事务"], ["strict=True"]],
        "ban": [],
        "note": "正确：fail-open 失败 db.rollback() 整事务回滚，会撤销调用方已 flush 的写入；查询传 strict=True",
    },
    # --- 公式中心 ---
    {
        "subject": "formula",
        "q": "公式元数据的单一来源是什么？前端标签改了怎么同步到后端？",
        "keys": [["formula_meta|formula_meta/*.json|d1.json|json"], ["gen|生成器"], ["--write|--check|重新生成|覆写|重新生成 JSON"]],
        "ban": ["D1_CATALOG"],
        "note": "正确：backend/data/formula_meta/*.json 单一来源；前端 JSDoc 标签改后跑 gen --write，--check 防漂移",
    },
    {
        "subject": "formula",
        "q": "REALTIME 绑定和 Tier A BINDINGS 的区别？什么条件下 REALTIME 可以转正？",
        "keys": [["前端现算|页面现算|不落库|暂不落库|只服务即时展示"], ["写入方|后端落库|Tier A 显式绑定|补.*绑定|落库转正"]],
        "ban": [],
        "note": "正确：REALTIME=前端现算暂不落库（须中文理由）；两侧数据都在后端可取时建写入方转正",
    },
    {
        "subject": "formula",
        "q": "勾稽条目（*_extra_checks）的三态语义是什么？为什么宁缺勿造？",
        "keys": [["通过", "失败"], ["not_executed", "不产出"]],
        "ban": [],
        "note": "正确：通过/失败/数据不足不产出三态；造数会污染审计留痕",
    },
    {
        "subject": "formula",
        "q": "consistency_gate 的 blocking 白名单怎么定？为什么「恒 0 的白名单=没门禁」？",
        "keys": [["真库演练"], ["金额型", "跨表"]],
        "ban": [],
        "note": "正确：须真库演练校准；恒 0 说明判据没接对或数据链不通，拦截从未生效过",
    },
    {
        "subject": "formula",
        "q": "公式推送（formula_push）的写入方取数用什么模式？为什么要 strict？",
        "keys": [["strict"]],
        "ban": [],
        "note": "正确：写入方取数一律 strict，防 fail-open 静默造数",
    },
    {
        "subject": "formula",
        "q": "「宁缺勿造」在公式中心的具体含义？D1 实例清单值来源留空是什么行为？",
        "keys": [["留空|不写|不记|不产|合法态|非缺陷"], ["不造数|不填 0|不产出|not_executed|估算|占位"]],
        "ban": [],
        "note": "正确：取不到值就留空/不产出条目，绝不造数或填 0（用户接受 D1 实例清单留空）",
    },
    # --- 前端 ---
    {
        "subject": "frontend",
        "q": "前端唯一路径是什么？仓库根有没有 frontend/ 目录？",
        "keys": [["audit-platform/frontend"]],
        "ban": [],
        "note": "正确：audit-platform/frontend/；仓库根无 frontend/（7 月误提交副本已删）",
    },
    {
        "subject": "frontend",
        "q": "http 和 api（apiProxy）解构的区别？什么时候要 .data？",
        "keys": [["api", "业务数据"], ["http", ".data"]],
        "ban": [],
        "note": "正确：api.get/post 返业务数据直接用；http.get/post 返完整响应体需 .data",
    },
    {
        "subject": "frontend",
        "q": "同页两个组件几乎同时发同一个 GET，平台 http 层会发生什么？怎么防？",
        "keys": [["去重", "dedupe", "取消"], ["_dedupe: false", "single-flight"]],
        "ban": [],
        "note": "正确：GET 去重会取消先发请求，被取消方 catch 当失败；须 _dedupe:false 或 single-flight",
    },
    {
        "subject": "frontend",
        "q": "内网地址（http://192.168.20.60:3030）为什么 navigator.locks / crypto.randomUUID 不可用？前端要怎么写？",
        "keys": [["安全上下文|secure context|issecurecontext|securecontext"], ["回退|降级|能力探测|fallback|newuuid"]],
        "ban": [],
        "note": "正确：非 HTTPS 非安全上下文，浏览器不给 locks/UUID/clipboard；须有回退（utils/uuid.newUuid）",
    },
    {
        "subject": "frontend",
        "q": "vitest 的 beforeEach(() => spy.mockReset()) 为什么是错的？",
        "keys": [["表达式体", "返回值"], ["花括号", "teardown"]],
        "ban": [],
        "note": "正确：表达式体把 spy 当返回值交给 vitest，被当 teardown 每例后再调一次；一律写花括号",
    },
    # --- 测试与守卫 ---
    {
        "subject": "testing",
        "q": "变异测试（mutation）后用 git checkout -- 还原有什么坑？正确做法？",
        "keys": [["连带|同文件|本批|一起还原|未提交改动|合法代码|误伤"], ["备份|sha256|finally|worktree|暂存版|index"]],
        "ban": [],
        "note": "正确：checkout -- 会把同文件本批未提交改动一起回退；应先备份/sha256 核对或用变异工具 finally",
    },
    {
        "subject": "testing",
        "q": "守卫测试的故障注入为什么不能替换被测生产函数本身？",
        "keys": [["替身|拷贝|mock|桩|副本|测 mock|假绿|恒绿"], ["下一层|下层|依赖边界|输入边界|数据.*边界|现行路径|生产函数|真实生产路径|真实输入"]],
        "ban": [],
        "note": "正确：换成测试里的拷贝=守卫验证拷贝非生产路径；故障注在被测函数下一层并断言现行路径 is 生产函数",
    },
    {
        "subject": "testing",
        "q": "跑大批既有 pytest 前为什么要检查哪些用例连真库？怎么识别？",
        "keys": [["共享库|audit_platform|真库|污染|假红|假绿|静默 skip"], ["create_async_engine|from app.main import|DATABASE_URL|conftest|db fixture"]],
        "ban": [],
        "note": "正确：既有测试会写共享 PG 库（logs 表等）；选集认 create_async_engine(app_settings.DATABASE_URL) 与 from app.main import app",
    },
    {
        "subject": "testing",
        "q": "hypothesis PBT 的 max_examples 平台规定设多少？为什么？",
        "keys": [["5"], ["降速", "自检", "时长", "CI"]],
        "ban": [],
        "note": "正确：max_examples 5（用户 2026-06 明确降速，禁默认 100）",
    },
    {
        "subject": "testing",
        "q": "fh_snap_ 前缀的快照库守卫为什么在新建 TEMPLATE 快照库上跑会假红？",
        "keys": [["历史快照", "数据形态"], ["当年", "固定库"]],
        "ban": [],
        "note": "正确：这些守卫钉死当年快照库的数据形态（gold 行/行名唯一性等），换新库跑=制造假红",
    },
    # --- 流程与提交 ---
    {
        "subject": "workflow",
        "q": "git push 前必做什么？pre-push 钩子对版本标签有什么要求？",
        "keys": [["fetch"], ["v1.0", "版本号"], ["主要变动"]],
        "ban": [],
        "note": "正确：push 前必 fetch --prune 同步；推送必须标 v1.0.N 版本号+主要变动（push_version.py 自动做）",
    },
    {
        "subject": "workflow",
        "q": "什么时候必须先写 spec 三件套再动手？（改动规模阈值）",
        "keys": [["500 行|超 500|500+"], ["3+|3 个及以上|三件|三个及以上|3 个以上"], ["跨前后端"]],
        "ban": [],
        "note": "正确：>500 行文件 / 3+ 组件 / 跨前后端 = 先写 spec",
    },
    {
        "subject": "workflow",
        "q": "tasks.md 标 completed 的铁律是什么？外部依赖做不了怎么标？",
        "keys": [["假绿"], ["实际", "证据"]],
        "ban": [],
        "note": "正确：必须有实际代码+测试通过证据；外部依赖标 [ ]* 并写「代码已改但未实测」",
    },
    {
        "subject": "workflow",
        "q": "一次性脚本和临时产物放哪里？哪些前缀用完即删？",
        "keys": [["tmp_"]],
        "ban": ["C:"],
        "note": "正确：tmp_<任务名>/ 目录（gitignore），一次性脚本 _ 前缀用完即删；不放仓库外",
    },
    {
        "subject": "workflow",
        "q": "发现一处反模式后平台要求的动作是什么？（触类旁通）",
        "keys": [["grep|codegraph|搜.*同类|同形态"], ["全仓|全部调用方|同形态|同类|一次修完|修根因"]],
        "ban": [],
        "note": "正确：立即 grep 全仓找同类一次修完",
    },
    {
        "subject": "workflow",
        "q": "合并跨阶段签名变更（sync↔async / 删公开方法）时必须做什么？",
        "keys": [["grep", "调用方"], ["全仓"]],
        "ban": [],
        "note": "正确：全仓 grep 调用点同步改；单阶段 mock 测试全绿不代表跨阶段不断裂",
    },
    # --- 平台机制 ---
    {
        "subject": "platform",
        "q": "router_registry 是干什么的？新建 router 不注册会怎样？",
        "keys": [["404"], ["注册"]],
        "ban": [],
        "note": "正确：router_registry 分组注册；不注册前端 404（FastAPI 不热加载 router 改后要重启）",
    },
    {
        "subject": "platform",
        "q": "service 层的事务约定是什么？谁负责 commit？",
        "keys": [["flush"], ["router", "commit"]],
        "ban": ["service 层 commit"],
        "note": "正确：service 只 flush 不 commit；跨 service 编排的 router 端点统一 commit 保原子",
    },
    {
        "subject": "platform",
        "q": "EventBus 的 publish 和 broadcast_raw 区别？WORKPAPER_SAVED 触发什么？",
        "keys": [["handlers", "SSE"], ["一致性检查", "联动"]],
        "ban": [],
        "note": "正确：publish=EventPayload 走 handlers+SSE；broadcast_raw=纯 SSE；WORKPAPER_SAVED 触发一致性检查+循环联动",
    },
    {
        "subject": "platform",
        "q": "文档级 LLM 对话（doc-level-ai-chat）的对话历史存哪里？旧的 get_or_create_session 有什么并发缺陷？",
        "keys": [["DB|数据库|doc_chat_persistence"], ["check-then-insert|check-then-create|先查后建|并发"]],
        "ban": ["内存字典"],
        "note": "正确：DB 持久化（doc_chat_persistence）；旧实现 SELECT→INSERT 有并发双行缺陷（已被重设计）",
    },
    {
        "subject": "platform",
        "q": "AI 生成内容写回底稿/附注必须经过什么流程？（平台铁律）",
        "keys": [["确认流", "确认"], ["采纳"]],
        "ban": ["直接写入"],
        "note": "正确：AI 内容必经确认流（adopt 采纳回写，AIContentMustBeConfirmedRule）",
    },
    {
        "subject": "platform",
        "q": "ACNR 的 addr_id 为什么能「不因 sheet 改名而变」？它的构成是什么？",
        "keys": [["wp_code", "sheet_code", "coordinate_key"], ["稳定主键"]],
        "ban": [],
        "note": "正确：addr_id={wp_code}/{sheet_code}/{coordinate_key} 是 ACNR 稳定主键，与显示名解耦",
    },
    {
        "subject": "platform",
        "q": "审计循环代号 A~S 分别代表什么？（说出至少 5 个）",
        "keys": [["A", "报表"], ["D", "销售"], ["E", "货币资金"], ["H", "固定资产"]],
        "ban": [],
        "note": "正确：A报表/调整 B控制了解 C控制测试 D销售收入 E货币资金 F采购存货 G投资 H固定资产 I无形资产 J职工薪酬 K管理 L筹资 M股东权益 N税费 S专项",
    },
]


# ---------------------------------------------------------------------------
# 出题：走本地推理网关 llama-swap；--steering 注入 glossary 模拟 Kiro 真实会话
# ---------------------------------------------------------------------------

STEERING_FILES = [
    Path(r"D:\GT_plan\.kiro\steering\glossary.md"),  # Kiro 固定加载（always）的术语表
]


def build_steering_block() -> str:
    """拼装 steering 注入块——与 Kiro 会话实际注入的 always 级 steering 等价。"""
    parts = []
    for f in STEERING_FILES:
        if f.exists():
            parts.append(f.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


def ask_model(question: str, model: str, system: str, timeout: int = 120) -> str:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
        "temperature": 0.2,
        "max_tokens": 1024,
    }).encode("utf-8")
    req = urllib.request.Request(GATEWAY, data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {_load_api_key()}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    msg = data["choices"][0]["message"]
    # 偶发内容全落 reasoning_content 而 content 为空（finish=stop）——回退取推理文本
    return msg.get("content") or msg.get("reasoning_content") or ""


def grade(answer: str, item: dict) -> str:
    """三态判分：key 全中 / 任一命中 partial / 全不中 miss；ban 命中直接 miss。

    ban 词带否定前缀（非X / 不是X / 无X / 不是 X）不算命中——「非 alembic」是正确用法。
    """
    a = answer.lower()
    NEG_SUFFIX = re.compile(r"(非|不是|无|没|不|禁|勿|止|免|弃|切勿|莫|休|别|而非|放|填|写|用|接|做|采|录|发|跑|走|带)\s*$")
    for b in item.get("ban", []):
        for m in re.finditer(re.escape(b.lower()), a):
            prefix = a[max(0, m.start() - 6): m.start()]
            # 否定/禁止用法不算踩雷（「非 alembic」「禁止填 0」「不放仓库外」都是正确表述）
            if NEG_SUFFIX.search(prefix):
                continue
            return "miss"
    for group in item["keys"]:
        # group 内全 AND；成员支持 "a|b|c" 备选语法（任一命中即该成员通过）
        if all(any(alt.lower() in a for alt in k.split("|")) for k in group):
            return "key"
    if any(alt.lower() in a for group in item["keys"] for k in group for alt in k.split("|")):
        return "partial"
    return "miss"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", help="只跑某领域（如 migration/formula/tb）")
    ap.add_argument("--limit", type=int, help="只跑前 N 题（冒烟）")
    ap.add_argument("--model", default="qwen4-35b-a3b")
    ap.add_argument("--gateway", default=GATEWAY)
    ap.add_argument("--steering", action="store_true",
                    help="注入 glossary（Kiro 会话真实条件）；不加=裸模型，两者得分差=steering 飞轮价值")
    args = ap.parse_args()

    pool = [x for x in QUESTIONS if not args.subject or x["subject"] == args.subject]
    if args.limit:
        pool = pool[: args.limit]
    if not pool:
        sys.exit("没有匹配的题目")

    system = (
        "你是审计工作平台（FastAPI + Vue3 + PostgreSQL，审计底稿/公式中心/试算表）的资深工程师。"
        "回答平台机制问题，中文，直接给结论与关键标识符（表名/函数名/配置键），不超过 200 字。"
    )
    if args.steering:
        block = build_steering_block()
        if block:
            system = system + "\n\n# 平台术语与机制速查（来自项目 steering，答题时以其为准）\n\n" + block
        tag = "steering"
    else:
        tag = "bare"
    results = []
    for i, item in enumerate(pool, 1):
        t0 = time.time()
        try:
            ans = ask_model(item["q"], args.model, system, timeout=180)
            verdict = grade(ans, item)
        except Exception as e:  # noqa: BLE001
            ans, verdict = f"<error: {e}>", "error"
        dt = time.time() - t0
        results.append({**{k: item[k] for k in ("subject", "q", "note")}, "verdict": verdict,
                        "latency_s": round(dt, 1), "answer": ans})
        print(f"[{i}/{len(pool)}] {verdict.upper():7s} {dt:5.1f}s  {item['q'][:40]}")

    OUT_DIR.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = OUT_DIR / f"eval_{args.model.replace('/', '_')}_{tag}_{stamp}.json"
    out.write_text(json.dumps({
        "model": args.model, "mode": tag, "total": len(results),
        "key": sum(r["verdict"] == "key" for r in results),
        "partial": sum(r["verdict"] == "partial" for r in results),
        "miss": sum(r["verdict"] in ("miss", "error") for r in results),
        "results": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    kc = sum(r["verdict"] == "key" for r in results)
    print(f"\nkey {kc}/{len(results)}（{kc / len(results):.0%}）  结果已写 {out}")


if __name__ == "__main__":
    main()
