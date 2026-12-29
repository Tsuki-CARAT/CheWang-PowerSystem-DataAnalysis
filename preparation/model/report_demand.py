"""Render the course comparison with the user's reference screenshot."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE/'runs/demand-v4'


def render():
    r = json.loads((OUT/'metrics.json').read_text())
    b = r['blind']
    a = np.genfromtxt(OUT/'blind_series.csv',delimiter=',',names=True,encoding='utf8')
    navy,green,grey,red = '#112f48','#008276','#54697d','#b83e32'
    plt.rcParams.update({'font.family':'Microsoft YaHei','font.size':11,'text.color':navy,
                         'axes.edgecolor':'#c9d6df','xtick.color':grey,'ytick.color':grey})
    fig = plt.figure(figsize=(13.5,8),facecolor='white')
    fig.text(.064,.918,'上海车桩网   /   充电负荷预测',fontsize=23,weight='bold')
    fig.text(.935,.926,'2026.09.07     ·     5,000 个网格     ·     96 个时段',ha='right',color=grey)
    fig.text(.065,.858,'零点发布全天预测     ·     同学截图与本次模型的有效配对数均为 462,735     ·     另有 17,265 个格点仅预测',color=grey)
    for j,(label,ref,v) in enumerate([
        ('网格 WAPE','41.94%',f"{b['model']['WAPE']:.2%}"),
        ('MAE  /  kW','8.79',f"{b['model']['MAE']:.2f}"),
        ('RMSE  /  kW','20.63',f"{b['model']['RMSE']:.2f}"),
        ('故障窗口外 WAPE','43.12%',f"{b['outside_fault']['WAPE']:.2%}"),
        ('全市曲线 WAPE','2.10%',f"{b['model']['city_WAPE']:.2%}")]):
        left = .066+j*.18
        fig.text(left,.784,label,color=grey)
        fig.text(left,.727,v,color=green,fontsize=20,weight='bold')
        fig.text(left,.687,'截图   '+ref,color=grey)
    fig.text(.065,.603,'全市配对负荷  /  MW',fontsize=14,weight='bold')
    ax = fig.add_axes([.07,.258,.86,.295])
    x = np.arange(96)/4
    ax.axvspan(17,20,color='#fbe6e2')
    ax.fill_between(x,a['lower_kw']/1000,a['upper_kw']/1000,color='#a1ded5',alpha=.7,label='验证残差 P05–P95')
    ax.plot(x,a['actual_kw']/1000,color=navy,lw=2,label='实测')
    ax.plot(x,a['pred_kw']/1000,color=green,lw=2,ls='--',label='全天盲预测')
    ax.legend(ncol=3,frameon=False,loc='lower right',bbox_to_anchor=(1,1.02))
    ax.set(xlim=(0,23.75),ylim=(0,270),xticks=np.arange(0,24,2))
    ax.set_xticklabels([f'{h:02}:00' for h in range(0,24,2)])
    ax.grid(axis='y',alpha=.2)
    ax.spines['right'].set_visible(False)
    ax.spines['top'].set_visible(False)
    ax.annotate('18:00 高估 34.74 MW',xy=(18,a['actual_kw'][72]/1000),xytext=(12.5,197),
                arrowprops=dict(arrowstyle='->',color=red),color=red)
    fig.text(.066,.16,'红色区域为 17:00–19:45 故障窗口。各时段只对有效配对的网格求和，缺测不补零。',color=red)
    fig.text(.066,.104,f"课程 P4   /   15 分钟滚动预测     网格 WAPE  {r['model']['WAPE']:.2%}      ·      MAE  {r['model']['MAE']:.2f} kW      ·      RMSE  {r['model']['RMSE']:.2f} kW",weight='bold')
    fig.text(.066,.054,'数据来自课程 ODS 车、桩、网 15 分钟表和 DIM 桩表。截图仅提供对比数值，未参与训练。',color=grey,fontsize=10)
    fig.savefig(HERE/'demand_report.png',dpi=155)


if __name__=='__main__':
    render()
