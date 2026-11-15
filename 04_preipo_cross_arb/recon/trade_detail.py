# -*- coding: utf-8 -*-
"""新版本上线以来的交易明细分析。"""
import re, statistics as st
from datetime import datetime, timezone, timedelta

CST = timezone(timedelta(hours=8))
LOG = '/tmp/trade.log'
FULL = '/opt/nautilus_cluster/ant_arb/ant_arb.err'

TS = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3}')
GATE = re.compile(r'开仓门禁满足！偏离中枢 ([+-][\d.]+)bps >= 自适应门槛 (\d+)bps.*?跨所价差 ([+-][\d.]+)bps')
PLAN = re.compile(r'\[配平\] S=([\d.]+)B 折价 ([+-][\d.]+)bps ratio ([\d.]+) \| 开 HL ([\d.]+)股\(\$([\d.]+)\) / OKX ([\d.]+)张\(\$([\d.]+)\)')
HL1 = re.compile(r'\[Leg 1 成交\] HL 成功买入 ([\d.]+) 股 @ \$([\d.]+)')
HL2 = re.compile(r'\[Leg 2 成交\] OKX 对冲成功')
TSSTOP = re.compile(r'\[时间止损\] 持仓 ([\d.]+)h 超过 ([\d.]+)h, ROI ([+-][\d.]+)%')

rows = []
for ln in open(LOG, errors='replace'):
    m = TS.match(ln)
    if not m:
        continue
    t = datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')
    rec = {'t': t, 'raw': ln.rstrip()}
    for key, rx in (('gate', GATE), ('plan', PLAN), ('hl1', HL1), ('tsstop', TSSTOP)):
        mm = rx.search(ln)
        rec[key] = mm.groups() if mm else None
    rec['leg2'] = bool(HL2.search(ln))
    rec['hold_since'] = '持仓起点' in ln
    rows.append(rec)

print("=" * 100)
print("1) 开仓 (配平 + 双腿成交) 明细")
print("=" * 100)
opens = []
i = 0
pending_gate = None
pending_plan = None
while i < len(rows):
    r = rows[i]
    if r['gate']:
        pending_gate = r
    elif r['plan']:
        pending_plan = r
    elif r['hl1']:
        opens.append({'gate': pending_gate, 'plan': pending_plan, 'hl1': r})
        pending_gate = pending_plan = None
    i += 1

print(f"  成功开仓 {len(opens)} 次\n")
print(f"  {'时间':<20}{'偏离bps':>9}{'门槛':>6}{'跨所bps':>10}{'HL股':>8}{'HL$':>8}{'OKX张':>9}{'OKX$':>8}")
print("  " + "-" * 92)
for o in opens:
    g = o['gate']['gate'] if o['gate'] else ('?', '?', '?')
    p = o['plan']['plan'] if o['plan'] else ('?', '?', '?', '?', '?', '?', '?')
    h = o['hl1']['hl1']
    print(f"  {o['hl1']['t'].strftime('%m-%d %H:%M:%S'):<20}{g[0]:>9}{g[1]:>6}{g[2]:>10}"
          f"{p[3]:>8}{p[4]:>8}{p[5]:>9}{p[6]:>8}   (HL成交 {h[0]}股@${h[1]})")

print()
print("=" * 100)
print("2) 时间止损触发 (含重复触发)")
print("=" * 100)
tss = [r for r in rows if r['tsstop']]
print(f"  触发次数 {len(tss)}")
if tss:
    hrs = [float(r['tsstop'][0]) for r in tss]
    rois = [float(r['tsstop'][2]) for r in tss]
    print(f"  持仓时长: min {min(hrs):.2f}h  max {max(hrs):.2f}h")
    print(f"  记录ROI:  min {min(rois):+.2f}%  max {max(rois):+.2f}%  中位 {st.median(rois):+.2f}%")
    print(f"  首次 {tss[0]['t']}  末次 {tss[-1]['t']}")
    # 连续性: 同一轮 vs 多轮
    buckets = {}
    for r in tss:
        k = r['t'].strftime('%m-%d %H')
        buckets.setdefault(k, []).append(r)
    print(f"  按小时分布:")
    for k in sorted(buckets):
        print(f"    {k}: {len(buckets[k])} 次")

print()
print("=" * 100)
print("3) 关键异常检测")
print("=" * 100)
# 3.1 加仓次数 vs 完整开仓次数
gates = [r for r in rows if r['gate']]
print(f"  开仓门禁满足触发: {len(gates)} 次")
print(f"  实际双腿成交:     {len(opens)} 次")
print(f"  => 门禁触发但未成交: {len(gates)-len(opens)} 次")
# 3.2 _hold_since 重置次数
hs = [r for r in rows if r['hold_since']]
print(f"  [持仓起点] 记录次数: {len(hs)} 次  (每次开仓都重置时间止损计时)")
if len(hs) > 1:
    gaps = [(hs[i+1]['t']-hs[i]['t']).total_seconds()/3600 for i in range(len(hs)-1)]
    print(f"    间隔(小时): {['%.2f' % g for g in gaps]}")
# 3.3 双腿平仓完成
closes = [r for r in rows if '双腿平仓完成' in r['raw']]
print(f"  双腿平仓完成: {len(closes)} 次")
# 3.4 止盈
tp = [r for r in rows if '止盈' in r['raw']]
print(f"  止盈触发: {len(tp)} 次")

print()
print("=" * 100)
print("4) 从完整日志补充: 平仓/失败相关")
print("=" * 100)
try:
    import subprocess
    out = subprocess.run(
        ['awk', '$0>="2026-11-14 22:45:52"', FULL],
        capture_output=True, text=True, timeout=300).stdout
    keys = ['双腿平仓完成', '平仓失败', '平仓成功', '平仓异常', '未撮合', '被拒',
            '残量', '孤儿', '紧急回滚', '触发综合净利润止盈', '减仓', '熔断',
            '持仓起点', '时间止损', 'Leg 1 成交', 'Leg 2 成交', '开仓门禁满足',
            '主调度异常', 'ERROR', 'CRITICAL']
    print(f"  {'事件':<24}{'次数':>8}")
    for k in keys:
        n = out.count(k)
        if n:
            print(f"  {k:<24}{n:>8}")
    # 找第一条 ERROR/CRITICAL 的内容
    for ln in out.split('\n'):
        if ('[ERROR]' in ln or '[CRITICAL]' in ln) and '时间止损' not in ln:
            print(f"\n  首条异常: {ln[:220]}")
            break
    # 全部 CRITICAL 去重
    crits = {}
    for ln in out.split('\n'):
        if '[CRITICAL]' in ln:
            key = ln.split('] ', 1)[-1][:60]
            crits[key] = crits.get(key, 0) + 1
    if crits:
        print("\n  CRITICAL 分类:")
        for k, v in sorted(crits.items(), key=lambda x: -x[1])[:8]:
            print(f"    {v:>6}  {k}")
except Exception as e:
    print("  读取完整日志失败:", e)
