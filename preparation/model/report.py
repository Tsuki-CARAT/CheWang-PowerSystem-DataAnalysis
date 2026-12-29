"""Generate the model card and diagnostic figure from saved outputs."""
from pathlib import Path
import json
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
RUN = HERE/'runs'/'spatial-v3'


def main():
    r = json.loads((RUN/'metrics.json').read_text())
    hist = pd.read_json(RUN/'progress.jsonl',lines=True).dropna(subset=['validation'])
    s = pd.read_csv(RUN/'series.csv')
    plt.rcParams.update({'font.family':'Microsoft YaHei','font.size':11,'text.color':'#193550',
                         'axes.labelcolor':'#193550','ytick.color':'#416078','xtick.color':'#416078'})
    fig,(ax,b,c) = plt.subplots(3,1,figsize=(12,8),gridspec_kw=dict(height_ratios=[3,1,2]))
    fig.subplots_adjust(left=.1,right=.975,top=.86,bottom=.085,hspace=.55)
    fig.text(.1,.945,'上海有桩网格  /  提前 15 分钟的充电负荷预测',size=19,weight='bold')
    fig.text(.1,.902,'2026-09-07    每个时段仅汇总预测与实测均有效的网格。红色区域为 17:00 至 19:45 故障窗口。',color='#486579')
    for a in (ax,b,c):
        a.spines[:].set_visible(False)
        a.grid(axis='y',color='#e0e8f0')
        a.set_axisbelow(True)
        a.tick_params(length=0,pad=7)
    t = np.arange(96)/4
    for a in (ax,b):
        a.axvspan(17,20,color='#f5665d',alpha=.15)
        a.set_xlim(0,23.75)
        a.set_xticks(np.arange(0,24,2),[f'{h:02}:00' for h in range(0,24,2)])
    ax.plot(t,s.actual_kw/1000,color='#193550',lw=2,label='实测')
    ax.plot(t,s.pred_kw/1000,color='#00877d',lw=2,label='预测')
    ax.fill_between(t,s.lower_kw/1000,s.upper_kw/1000,color='#69c3b7',alpha=.35,label='验证残差 5%–95% 分位带')
    ax.set_ylim(0,255)
    ax.set_ylabel('负荷（MW）')
    ax.legend(frameon=False,ncols=3,loc='upper left')
    b.plot(t,s.n_scored,color='#486a93',lw=1.8)
    b.set_ylabel('可评分格数')
    b.set_ylim(min(3000,s.n_scored.min()-100),5100)
    c.plot(hist.epoch,hist.train,color='#486a93',label='训练损失')
    c.plot(hist.epoch,hist.validation,color='#00877d',label='综合验证损失')
    c.axvline(r['best_epoch'],ls='--',color='#b75a30',label=f"最佳权重 · 第 {r['best_epoch']} 轮")
    c.set_xlim(1,hist.epoch.max())
    c.set_xlabel('训练轮次')
    c.set_ylabel('损失')
    c.legend(frameon=True,framealpha=1,edgecolor='white',ncols=3,loc='upper right')
    fig.savefig(HERE/'forecast_report.png',dpi=145)
    plt.close(fig)
    def row(name,m):
        return f"| {name} | {m['n']:,} | {m['WAPE']:.2%} | {m['MAE']:.2f} | {m['RMSE']:.2f} |"
    lo,hi = r['error_band']['grid']
    card = f"""# 上海充电负荷预测模型 · {r['model_version']}

训练共 {int(hist.epoch.max())} 轮，按最低综合验证损失选取第 {r['best_epoch']} 轮。9 月 7 日逐时滚动预测，覆盖 5,000 个有桩网格和 96 个目标时段。模型 WAPE 比同样本的网格时段均值基线高 {(r['model']['WAPE']-r['grid_slot_mean']['WAPE'])*100:.2f} 个百分点，MAE 和 RMSE 也更高。当前以准确度为优先时，建议保留均值基线。

| 评估范围 | 有效格点 | WAPE | MAE（kW） | RMSE（kW） |
|---|---:|---:|---:|---:|
{row("验证集",r['validation'])}
{row("测试集，含故障窗口",r['model'])}
{row("测试集基线 grid_slot_mean",r['grid_slot_mean'])}
{row("仅 slot 69–80",r['fault']['model'])}
{row("其余时段",r['outside_fault']['model'])}
{row("对照，纳入有记录的非负异常目标",r['including_dirty_targets']['model'])}

![时段负荷、样本数与训练走势](forecast_report.png)

## 如何理解误差

- 共 {r['expected']:,} 个位置，有效预测 {r['available']:,} 个，面板中有非负实测 {r['valid_label']:,} 个，同时满足输入和标签质量要求的有 {r['scored']:,} 个。只在这些位置比较模型和基线。网格时段均值缺少训练样本时回退训练总体均值。
- WAPE 为网格时段绝对误差之和除以实测绝对值之和。图中配对总负荷会抵消部分正负误差，曲线贴合程度不能替代网格评估。故障时段样本数下降，不能把下跌全部解释为需求下降。
- 验证集实测减预测残差的 5% 和 95% 分位数为 {lo:.2f} 和 {hi:.2f} kW。分别加到单格预测后截断至非负，测试覆盖率为 {r['interval_coverage']:.2%}。汇总曲线另用验证期每时段配对总量残差校准。
- 测试仅覆盖一个周一，验证期为周末。课程资料的 51.77% 使用不同样本口径。实测结果用于趋势分析，自动告警仅供课程展示，不建议直接调度。四步递推与充电车数未做专项精度评估。

## 训练和复现

[数据预处理核验](数据预处理核验.md) · [执行命令](README.md) · [完整指标](runs/spatial-v3/metrics.json) · [配置](runs/spatial-v3/config.json)

9 月 1 日预热，2–4 日训练，5–6 日验证，7 日测试。单步输入为三侧 82 个字段及内部派生的 14 项历史和时间等特征。按真实网格坐标池化至 32×32，保留单格分支。下采样后使用 24 层 Swin、8×8 移位窗口、4 头、512 维、最大 DropPath 0.2，层 5/11/17/23 使用 4 专家选 2，128 维转置卷积解码。具体空间池化、负荷基准和辅助损失权重为本项目实现选择。原课件没有提供可复用权重。

Adam 学习率 0.001，每批 2 个全市时点，累积 2 批，BF16，种子 20260907。损失为负荷标准化残差 MSE，加上其余网侧、桩侧、车侧三项掩码 MSE 各乘 0.05，以及路由均衡损失乘 0.01。上限 100 轮，验证损失连续 10 轮未改善超过 0.000001 时停止。早期单行冒烟测试曾读取测试日，未作为正式权重或验证集使用。正式 v3 训练期间只加载前六日，选定权重后单独评分一次。
"""
    (HERE/'model_card.md').write_text(card,encoding='utf8')
    print(card[:500])


if __name__=='__main__':
    main()
