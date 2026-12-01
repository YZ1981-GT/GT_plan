<!--
  公式语法说明 — FormulaEditDialog 右栏的静态帮助内容。

  spec: formula-management-enhancements · 从主弹窗抽出（避免行数门超限）
-->
<template>
  <div class="gt-fe-help">
    <div class="gt-fe-section-title">语法说明</div>
    <div class="gt-fe-help-content">
          <div class="gt-fe-help-group">📐 取数函数（点击左侧按钮弹窗选择）</div>
          <div class="gt-fe-help-tip">
            💡 公式结果自动写入<b>当前行</b>。例如在 BS-027（资产总计）行配置公式，计算结果就填入该行。
          </div>
          <div class="gt-fe-help-item">
            <code>TB('1001','期末余额')</code>
            <span>从试算表取某科目的期末余额</span>
          </div>
          <div class="gt-fe-help-item">
            <code>SUM_TB('10','审定数')</code>
            <span>按科目前缀汇总（如10开头的所有科目）</span>
          </div>
          <div class="gt-fe-help-item">
            <code>ROW('BS-001')</code>
            <span>引用同报表某一行的金额</span>
          </div>
          <div class="gt-fe-help-item">
            <code>REPORT('BS-002','期末')</code>
            <span>跨表引用其他报表行的金额</span>
          </div>
          <div class="gt-fe-help-item">
            <code>NOTE('五、1','合计','期末')</code>
            <span>引用附注表格的值：第一参是附注章节编号（不是标题），第二参是行名，第三参是列名或期间</span>
          </div>
          <div class="gt-fe-help-item">
            <code>WP('E1-1','审定数')</code>
            <span>引用底稿审定表数据</span>
          </div>
          <div class="gt-fe-help-item">
            <code>ADJ('6001','aje_net')</code>
            <span>取某科目审计调整净额（aje_net/rje_net）</span>
          </div>

          <div class="gt-fe-help-group">➕ 求和公式（当前行 = 公式结果）</div>
          <div class="gt-fe-help-item">
            <code>SUM_ROW('BS-002','BS-010')</code>
            <span>连续行求和：BS-002 到 BS-010 之间所有行</span>
          </div>
          <div class="gt-fe-help-item">
            <code>ROW('BS-002') + ROW('BS-011')</code>
            <span>指定行相加：逐个选择不连续的行</span>
          </div>
          <div class="gt-fe-help-item">
            <code>SUM_ROW('BS-002','BS-010') + ROW('BS-015')</code>
            <span>混合：连续段 + 单独行</span>
          </div>
          <div class="gt-fe-help-item">
            <code>SUM_ROW('BS-002','BS-010') + SUM_ROW('BS-020','BS-026')</code>
            <span>多段连续求和：两段连续行分别求和再相加</span>
          </div>
          <div class="gt-fe-help-item">
            <code>SUM_ROW('BS-002','BS-026') - ROW('BS-015')</code>
            <span>连续求和后减去某行（如扣除某项）</span>
          </div>

          <div class="gt-fe-help-group">🔍 逻辑校验</div>
          <div class="gt-fe-help-item">
            <code>ROW('BS-053') = ROW('BS-129')</code>
            <span>资产总计 应等于 负债和权益总计</span>
          </div>
          <div class="gt-fe-help-item">
            <code>ROW('BS-002') > 0</code>
            <span>货币资金 应大于 0</span>
          </div>
          <div class="gt-fe-help-item">
            <code>ROW('IS-040') >= ROW('IS-044')</code>
            <span>营业利润 应 ≥ 利润总额（含营业外）</span>
          </div>
          <div class="gt-fe-help-item">
            <code>IF(ROW('BS-002') > 0, '正常', '异常')</code>
            <span>条件判断：货币资金>0则正常，否则异常</span>
          </div>
          <div class="gt-fe-help-item">
            <code>IF(CHANGE_RATE('BS-008') > 0.3, '需说明', '正常')</code>
            <span>应收账款变动超30%需说明原因</span>
          </div>

          <div class="gt-fe-help-group">💡 合理性检查</div>
          <div class="gt-fe-help-item">
            <code>NOT_EMPTY('IS-002')</code>
            <span>营业收入 不能为空</span>
          </div>
          <div class="gt-fe-help-item">
            <code>NOT_ZERO('BS-002')</code>
            <span>货币资金 不能为零</span>
          </div>
          <div class="gt-fe-help-item">
            <code>CHANGE_RATE('BS-002') &lt; 0.5</code>
            <span>货币资金变动率 &lt; 50%（大额变动需说明）</span>
          </div>
          <div class="gt-fe-help-item">
            <code>REQUIRE_REASON('BS-002', 0.3)</code>
            <span>变动超30%时必须填写原因</span>
          </div>

          <div class="gt-fe-help-group">🔢 运算符</div>
          <div class="gt-fe-help-item">
            <code>+ - * /</code>
            <span>加减乘除四则运算</span>
          </div>
          <div class="gt-fe-help-item">
            <code>= != > &lt; >= &lt;=</code>
            <span>等于、不等于、大于、小于、大于等于、小于等于</span>
          </div>
          <div class="gt-fe-help-item">
            <code>IF(条件, 真值, 假值)</code>
            <span>条件判断：条件成立返回真值，否则返回假值</span>
          </div>
        </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'FormulaSyntaxHelp' })
</script>

<style scoped>
.gt-fe-section-title { font-size: 13px; font-weight: 600; margin-bottom: 8px; }
.gt-fe-help-content { font-size: 12px; line-height: 1.8; overflow-y: auto; }
.gt-fe-help-group { font-weight: 600; color: var(--gt-color-primary); margin: 10px 0 4px; }
.gt-fe-help-tip { color: var(--gt-color-text-secondary); padding: 6px 8px; background: var(--gt-bg-info); border-radius: 4px; margin-bottom: 6px; }
.gt-fe-help-item { display: flex; flex-direction: column; padding: 3px 0; border-bottom: 1px dashed var(--gt-color-border-extra-light); }
.gt-fe-help-item code { color: var(--gt-color-teal); font-family: Consolas, monospace; }
.gt-fe-help-item span { color: var(--gt-color-text-tertiary); font-size: 11px; }
</style>
