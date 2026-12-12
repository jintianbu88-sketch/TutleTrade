const localMinute = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export function shanghaiInput(date = new Date()) {
  return localMinute.format(date).replace(' ', 'T')
}

export function shanghaiExecutionTime(local: string) {
  return local + (local.length === 16 ? ':00' : '') + '+08:00'
}

export function shanghaiDay(value: string) {
  return shanghaiInput(new Date(value)).slice(0, 10)
}

export const tradeLabels = { OPEN: '进行中', CLOSED: '已归档', RECONCILIATION_REQUIRED: '待核对' }
export const executionLabels = { BOOKED: '已入账', RECONCILIATION_REQUIRED: '待核对', SUPERSEDED: '已冲销' }
export const eventLabels: Record<string, string> = {
  STOP_TRIGGERED: '止损触发', STOP_BREACHED: '止损穿透', ADD_CANDIDATE: '加仓候选',
  ACTUAL_RISK_EXCEEDED: '实际风险超限', EXECUTION_RECONCILIATION: '成交待核对',
  EXIT_EXECUTION_BLOCKED: '卖出受限', INTRADAY_ORDER_UNKNOWN: '盘中顺序未知',
  MARKET_DATA_MISSING: '行情缺失', CORPORATE_ACTION_PENDING: '公司行为待处理',
  INITIAL_RISK_RECONCILIATION: '初始风险待核对', UNPLANNED_EXECUTION: '计划外成交',
  TRADING_RULES_UNVERIFIED_OR_BLOCKED: '交易规则待核验', BUY_LOT_RULE: '买入单位偏差',
  SELL_LOT_RULE: '卖出单位偏差', TICK_RULE: '价格步长偏差', ADD_RULE_VIOLATION: '加仓规则偏差',
  UNIT_LIMIT_EXCEEDED: 'Unit 数量超限', UNIT_SIZE_EXCEEDED: '加仓股数超限',
  PLAN_ALREADY_FILLED: '计划已成交', QUANTITY_DEVIATION: '成交数量偏差', CALENDAR_UNVERIFIED: '日历未核验',
}
