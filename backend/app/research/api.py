import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import escape
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..planning_store import wire
from . import attribution, core, equity, sampling, service

VERSION = "research/1.0.0"
METRICS = {
    "summary":"完全退出且现金账本可核对的交易；金额、R各用独立有效分母，持平计入总样本",
    "equity":"收盘权益使用原始日度快照；份额使用外部转账前的有凭据估值",
    "drawdown":"以份额化净值和历史峰值计算；缺失估值不插值",
    "distribution":"使用冻结实际 R₀；分桶不截断极端值，分位使用线性插值",
    "rolling":"按退出时间排序，滚动20或50个有效R交易",
    "tail-contribution":"按已确认净盈亏排名，与正盈利总额及净盈亏分别比较",
    "attribution":"按入场时冻结参考资料及版本分组，异常或缺失归为未知",
    "pyramiding":"逐笔归因，卖出费用按 FIFO 分配，合计必须等于交易净盈亏",
    "execution-quality":"仅正式入账成交纳入偏差，实际成交价的滑点不会重复扣减",
    "sample-quality":"样本阶段、标准误、Wilson 95%及稳定性，非显著性结论",
    "bootstrap":"有放回重采样的均值百分位区间；固定种子",
    "monte-carlo":"以个别R和固定比例逐笔复利；负权益路径终止",
    "dataset":"逐笔冻结历史风险及重叠区间，附日度收益及风险敞口",
    "report":"同一数据修订和退出日／估值日窗口下的可追溯统计",
}
R_METRICS = {"distribution", "rolling", "bootstrap", "monte-carlo", "dataset"}


class Bootstrap(BaseModel):
    iterations: int = Field(default=10000,ge=100,le=20000)
    seed: int = 42
    method: Literal["iid","block"] = "iid"
    series: Literal["trade_r","daily_return"] = "trade_r"
    block: int = Field(default=5,ge=2,le=60)


class Simulation(BaseModel):
    initial: float = Field(default=60000,gt=0,le=1e12)
    trades: int = Field(default=100,ge=1,le=500)
    risk: float = Field(default=.005,gt=0,le=.2)
    paths: int = Field(default=1000,ge=1,le=5000)
    seed: int = 42
    method: Literal["shuffle","iid","block"] = "iid"
    block: int = Field(default=5,ge=2,le=60)
    threshold: float = Field(default=.2,gt=0,le=1)
    stress: float | None = Field(default=None,lt=0,ge=-10000)


def router(get_engine):
    api = APIRouter(prefix="/api")

    def arguments(account_id:int=1, account_kind:Literal["real","simulation","backtest","test"]|None=None,
                  start:date|None=None,end:date|None=None,strategy_version:str|None=None,
                  risk_profile_version:int|None=None,industry:str|None=None,tag:str|None=None):
        if start and end and start>end:
            raise HTTPException(422,"开始日期晚于结束日期")
        return dict(account_id=account_id,account_kind=account_kind,start=start.isoformat() if start else None,
                    end=end.isoformat() if end else None,strategy_version=strategy_version,
                    risk_profile_version=risk_profile_version,industry=industry,tag=tag)

    def account_data(filters):
        with Session(get_engine()) as db:
            data = service.read(db, filters["account_id"])
        if data is None or filters["account_kind"] and filters["account_kind"]!=data.kind:
            raise HTTPException(404,"当前数据库不包含所选账户或数据类别")
        return data

    def prepare(data, filters):
        trades = service.filter_trades(data.trades,filters)
        accepted, rs, reasons = core.subset(trades)
        identities = {trade["id"] for trade in trades}
        matched = [row for row in data.executions if row["trade_id"] in identities or
                   row["trade_id"] is None and not any(filters[k] for k in ("industry","strategy_version","risk_profile_version","tag"))
                   and (not filters["start"] or row.get("trade_date","")>=filters["start"])
                   and (not filters["end"] or row.get("trade_date","")<=filters["end"])]
        events = [row for row in data.events if row["trade_id"] in identities]
        return trades,accepted,rs,reasons,matched,events

    def curve_for(data, filters):
        curve = equity.equity_curve(data.snapshots,data.flows,data.opening)
        def in_range(day):
            return (not filters["start"] or day>=filters["start"]) and (not filters["end"] or day<=filters["end"])
        curve["points"] = [p for p in curve["points"] if in_range(p["day"])]
        curve["external_flows"] = [p for p in curve["external_flows"] if in_range(p["day"])]
        curve["cash_flows"] = [p for p in curve["cash_flows"] if in_range(p["day"])]
        return curve

    def dataset(rs,all_trades,executions,events,curve):
        output=[]
        ranges=[(t["id"], datetime.fromisoformat(t["opened_at"]),
                 datetime.fromisoformat(t["closed_at"]) if t.get("closed_at") else None) for t in all_trades]
        for trade,r in rs:
            attrs=trade["attributes"]
            risk=core.excursions(trade,r)
            entry, exit_at = datetime.fromisoformat(trade["opened_at"]), datetime.fromisoformat(trade["closed_at"])
            overlap=[identity for identity, start_at, stop_at in ranges if identity!=trade["id"]
                     and start_at<exit_at and (stop_at is None or stop_at>entry)]
            quality=attribution.execution_quality([e for e in executions if e["trade_id"]==trade["id"]],
                                                  [e for e in events if e["trade_id"]==trade["id"]],[trade])
            first=trade.get("first_plan") or {}
            flags=[label for condition,label in (
                (not risk["path_complete"],"收盘路径不完整"),(not first.get("initial_equity"),"入场权益缺失"),
                (not attrs["market_regime"],"缺少事前市场环境"),(bool(overlap),"持仓重叠")) if condition]
            output.append(dict(trade_id=trade["id"],account_id=1,strategy_version=attrs["strategy_version"],
                               risk_profile_version=attrs["risk_profile_version"],instrument_id=trade["symbol"],industry=attrs["industry"],
                               entry_time=trade["opened_at"],exit_time=trade["closed_at"],initial_risk=trade["frozen_r0"],
                               initial_equity=first.get("initial_equity"),net_pnl=trade["net_pnl"],r_multiple=r,
                               holding_days=trade["holding_sessions"] if trade.get("holding_sessions_complete") else None,
                               max_cost_risk=trade.get("max_cost_risk"),max_open_risk=trade.get("max_open_risk"),
                               mae_r=risk["mae_r"],mfe_r=risk["mfe_r"],add_count=trade.get("add_count"),
                               execution_quality=quality["compliance_rate"],market_regime=attrs["market_regime"],
                               market_regime_version=attrs["market_regime_version"],data_quality_flags=flags,overlapping_trade_ids=overlap))
        return dict(samples=output,daily_returns=curve["points"],usage="仅供凯利相关研究与后续样本外验证")

    def result(kind, filters, *, dimension="entry_strategy", risk_free=core.ZERO, annual=252, parameters=None):
        data = account_data(filters)
        trades,accepted,rs,reasons,executions,events = prepare(data,filters)
        total = len(accepted)
        warnings = ["样本数不足30笔，暂不据此调整交易风险"] if len(rs)<30 else []
        r_omitted=total-len(rs)
        if r_omitted:
            warnings.append(f"{r_omitted}笔缺少有效冻结R₀，金额样本可保留")
        if data.scope_excluded:
            reasons["账户来源冲突"] += data.scope_excluded
            warnings.append("检测到与账户类别不符的标记，账户曲线作废")
        if kind in R_METRICS:
            if r_omitted:
                reasons["冻结R₀无效或缺失"] += r_omitted
            total=len(rs)
        conditions={**filters,"account_kind":data.kind,
                    "trade_date_basis":"exit_shanghai","equity_date_basis":"daily_valuation_shanghai"}
        curve=None
        if kind in {"equity","drawdown","dataset","report"} or kind=="bootstrap" and parameters.series=="daily_return":
            curve=curve_for(data,filters)
            if any(filters[key] for key in ("industry","strategy_version","risk_profile_version","tag")):
                warnings.append("账户权益按账户和估值日期筛选；交易维度仅应用于交易指标")
        if kind in {"equity","drawdown"}:
            total=sum(p["complete"] if kind=="equity" else p["nav_complete"] for p in curve["points"])
            missing=len(curve["points"])-total
            reasons=core.Counter({"估值或净值缺失":missing}) if missing else core.Counter()
            if any(not row["nav_complete"] for row in curve["points"]):
                warnings.append("净值缺少可用估值或资金流前估值，未用上次价格填补")
        match kind:
            case "summary": measures=core.summary(accepted,rs)
            case "equity": measures=curve
            case "drawdown": measures=equity.drawdowns(curve["points"],annual,risk_free)
            case "distribution": measures=core.distribution(rs)
            case "rolling": measures=core.rolling(rs)
            case "tail-contribution":
                measures=core.tail(accepted,rs)
                warnings.append("以净盈亏为分母时，单笔贡献可以超过100%")
            case "attribution":
                measures=attribution.group_stats(accepted,rs,dimension)
                conditions["dimension"]=dimension
            case "pyramiding":
                measures=attribution.unit_attribution(accepted)|{
                    "groups":attribution.group_stats(accepted,rs,"add_count")["groups"],"group_trade_count":len(accepted)}
                total=len(measures["trades"])
                missing=len(measures["unreconciled_unit_trade_ids"])
                if missing:
                    reasons["Unit 归因无法与交易净盈亏核对"]+=missing
                    warnings.append("加仓次数分组保留金额可核对的交易；Unit 金额只展示守恒的子集")
            case "execution-quality":
                measures=attribution.execution_quality(executions,events,trades)
                total=len(measures["rows"])
                reasons=core.Counter({"成交待核对或已冲销":measures["nonbooked_count"]})
            case "sample-quality": measures=sampling.reliability([float(r) for _,r in rs],[float(t["net_pnl"]) for t in accepted])
            case "bootstrap":
                values=[float(r) for _,r in rs]
                if parameters.series=="daily_return":
                    values=[float(p["daily_return"]) for p in curve["points"] if p["daily_return"] is not None]
                    total=len(values)
                    reasons=core.Counter({"无连续日收益":len(curve["points"])-total})
                if len(values)*parameters.iterations > 4_000_000:
                    raise HTTPException(422,"计算量超出同步上限，请缩小范围或采样次数")
                if parameters.series=="daily_return" and parameters.method=="block" and any(
                    p["daily_return"] is None for p in curve["points"][1:]
                ):
                    measures={"status":"noncontiguous_series","interval":None}
                else:
                    measures=sampling.bootstrap(values,parameters.iterations,parameters.seed,parameters.method,parameters.block)
                conditions["resampling"]=parameters.model_dump()
                warnings.extend(["持仓重叠时优先使用日度收益时间分块重采样", "Bootstrap区间依赖历史样本与抽样假设"])
            case "monte-carlo":
                raise HTTPException(501,"P1 模拟入口未启用，等待 P0 验收")
            case "dataset": measures=dataset(rs,data.trades,executions,events,curve)
            case "report":
                ranked=sorted(accepted,key=lambda row:core.dec(row["net_pnl"]))
                def brief(t):
                    return {key:t.get(key) for key in ("id","symbol","closed_at","net_pnl")}
                headline=core.summary(accepted,rs)
                drawdown=equity.drawdowns(curve["points"])
                measures=dict(summary=headline,drawdown=drawdown,
                              equity=curve["points"], tail=core.tail(accepted,rs),
                              pyramiding=attribution.group_stats(accepted,rs,"add_count"),
                              execution_quality=attribution.execution_quality(executions,events,trades),
                              largest_win=brief(ranked[-1]) if ranked and core.dec(ranked[-1]["net_pnl"])>0 else None,
                              largest_loss=brief(ranked[0]) if ranked and core.dec(ranked[0]["net_pnl"])<0 else None,
                              headlines=[f"本期有 {headline['completed']} 笔账本可核对的已完成交易。",
                                         f"有效 R 样本 {headline['r_count']} 笔；数学期望 {headline['mean_r'] if headline['mean_r'] is not None else '未定义'}。",
                                         f"最大回撤 {drawdown['maximum'] if drawdown['maximum'] is not None else '无可用净值'}。"],
                              hypotheses=["后续样本检验长尾盈利是否稳定","用样本外数据核对加仓组的选择偏差"])
        return wire(dict(calculation_version=VERSION,data_revision=data.revision,as_of=data.as_of,
                         sample_count=total,excluded_count=sum(reasons.values()),
                         excluded_reasons={k:v for k,v in reasons.items() if v},filter_conditions=conditions,
                         metric_definition=METRICS[kind],data_completeness={"r_valid":len(rs),"money_valid":len(accepted),
                         "daily_points":len(data.snapshots),"scope":data.kind,**service.reliability_flags(accepted,rs)},
                         warnings=warnings,data=measures))

    @api.get("/statistics/{metric}")
    def statistics(metric: Literal["summary","equity","drawdown","distribution","rolling","tail-contribution","attribution","pyramiding","execution-quality"],
                   dimension:str="entry_strategy",risk_free:Decimal=Query(default=core.ZERO,ge=Decimal("-.99"),le=1),
                   annual:int=Query(default=252,ge=1,le=366),filters=Depends(arguments)):
        if dimension not in attribution.DIMENSIONS:
            raise HTTPException(422,"未知归因维度")
        return result(metric,filters,dimension=dimension,risk_free=risk_free,annual=annual)

    @api.get("/research/{metric}")
    def research(metric: Literal["sample-quality","dataset"],filters=Depends(arguments)):
        return result(metric,filters)

    @api.post("/research/bootstrap")
    def bootstrap(parameters:Bootstrap,filters=Depends(arguments)):
        return result("bootstrap",filters,parameters=parameters)

    @api.post("/research/monte-carlo")
    def monte_carlo(parameters:Simulation,filters=Depends(arguments)):
        return result("monte-carlo",filters,parameters=parameters)

    def period_filters(period, anchor, filters):
        if not anchor:
            as_of=account_data(filters).as_of
            if not as_of:
                return filters
            anchor=date.fromisoformat(service.local_day(as_of))
        if period=="weekly":
            start=anchor-timedelta(days=anchor.weekday())
            end=start+timedelta(days=6)
        else:
            start=anchor.replace(day=1)
            end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
        return {**filters,"start":max(filters["start"] or start.isoformat(),start.isoformat()),
                "end":min(filters["end"] or end.isoformat(),end.isoformat())}

    @api.get("/reports/{period}")
    def report(period:Literal["weekly","monthly","cumulative"],anchor:date|None=None,filters=Depends(arguments)):
        return result("report",period_filters(period,anchor,filters) if period!="cumulative" else filters)

    @api.get("/export")
    def export(format:Literal["csv","json","html"]="json",
               metric:Literal["summary","equity","dataset","report"]="report",
               period:Literal["weekly","monthly","cumulative"]="cumulative",anchor:date|None=None,filters=Depends(arguments)):
        payload=result(metric,period_filters(period,anchor,filters) if metric=="report" and period!="cumulative" else filters)
        if format=="json":
            return Response(json.dumps(payload,ensure_ascii=False),media_type="application/json",
                            headers={"Content-Disposition":"attachment; filename=tutle-research.json"})
        if format=="csv":
            out=io.StringIO()
            writer=csv.writer(out)
            writer.writerow(["field","value"])
            for key,value in payload.items():
                writer.writerow([key,json.dumps(value,ensure_ascii=False)])
            return Response("\ufeff"+out.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=tutle-research.csv"})
        headlines = payload["data"].get("headlines", [])
        rows = "".join("<li>"+escape(item)+"</li>" for item in headlines+payload["warnings"])
        scope = escape(payload["data_completeness"]["scope"])
        return HTMLResponse("<!doctype html><html lang='zh'><meta charset='utf-8'><title>TutleTrade 研究报告</title>"
                            "<style>body{margin:32px;font-family:system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>"
                            f"<h1>TutleTrade 研究报告</h1><p>账户类别 {scope} · 有效样本 {payload['sample_count']}</p>"
                            "<ul>"+rows+"</ul><h2>计算明细</h2><pre>"+escape(json.dumps(payload,ensure_ascii=False,indent=2))+"</pre></html>")
    return api
