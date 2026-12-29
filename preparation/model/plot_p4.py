"""Plot only previously validated paired city sums. kW to MW."""
import json
from pathlib import Path
import numpy as np
import polars as pl
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':11})
folder=Path(__file__).resolve().parent/'runs/p4-dws-v5/validated'
s=pl.read_csv(folder/'series.csv')
r=json.loads((folder/'metrics.json').read_text())
x=np.arange(96)
a,p,lo,hi=[s[k].to_numpy()/1000 for k in ['actual_kw','pred_kw','lower_kw','upper_kw']]
ink='#132F46';teal='#008678';blue='#265AD3';rust='#AF4B25';quiet='#486277'
fig=plt.figure(figsize=(13,7.5),dpi=150,facecolor='white')
fig.text(.075,.917,'全市充电负荷  ·  提前 15 分钟滚动预测',fontsize=21,weight='bold',color=ink)
fig.text(.075,.865,'2026 年 9 月 7 日     /     Swin-MoE v5     /     正式 DWS     /     每时段仅汇总有有效实测的网格',color=quiet)
fig.text(.958,.915,'全市 WAPE   %.3f%%'%(100*r['model']['city_WAPE']),color=blue,ha='right',fontsize=15,weight='bold')
ax=fig.add_axes([.078,.39,.88,.375]);bx=fig.add_axes([.078,.154,.88,.155])
for b in [ax,bx]:
    b.set_xlim(-.5,95.5);b.set_axisbelow(True)
    b.axvspan(67.5,79.5,color='#FFF0E2',zorder=0)
    b.grid(axis='y',color='#DFE8EE',lw=.8)
    b.spines[:].set_visible(False);b.tick_params(length=0,colors=quiet,pad=7,labelsize=10)
    b.set_xticks([*range(0,95,8),95],['%02d:00'%(i//4) for i in range(0,95,8)]+['23:45'])
ax.tick_params(labelbottom=False)
ax.set_ylabel('负荷（MW）',color=quiet)
ax.set_ylim(0,230)
ax.plot(x,a,color=ink,lw=2.1,label='实际负荷')
ax.plot(x,p,color=blue,lw=1.8,ls='--',label='预测负荷')
ax.fill_between(x,lo,hi,color='#9DC3FF',alpha=.52,label='验证残差 P05–P95 误差带')
ax.legend(loc='lower left',bbox_to_anchor=(0,1.02),ncol=3,frameon=False,borderaxespad=0,fontsize=10,labelcolor=ink)
ax.text(73.5,217,'故障窗口',ha='center',color=rust,fontsize=10)
j=int(abs(p-a).argmax())
ax.scatter([j],[a[j]],s=38,color=rust,zorder=5)
ax.annotate(f"{s['p96'][j]}  高估 {p[j]-a[j]:.2f} MW",xy=(j,a[j]),xytext=(51,176),
            arrowprops=dict(arrowstyle='->',color=rust),color=rust,fontsize=11,weight='bold')
bx.bar(x,p-a,width=.77,color=np.where(p>a,rust,teal))
bx.axhline(0,color=quiet,lw=.7);bx.set_ylim(-13,39);bx.set_yticks([-10,0,10,20,30])
bx.set_ylabel('误差（MW）',color=quiet)
bx.set_title('预测减实际     正值为高估，负值为低估',loc='left',color=ink,fontsize=11,pad=9)
fig.text(.078,.046,'网格 WAPE  %.2f%%     |     同格同时段均值基线  %.2f%%     |     有效样本  %s / 480,000     |     故障窗口  17:00–19:45'%(r['model']['WAPE']*100,r['grid_slot_mean']['WAPE']*100,format(r['scored'],',')),color=quiet,fontsize=10)
fig.savefig(folder/'city.png')
