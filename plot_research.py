#!/usr/bin/env python3
"""Plot measured watermark outcomes; reads the benchmark's saved summary."""
import argparse
import json
from pathlib import Path
import os
import tempfile
os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir())/'exampro-matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    args=parser.parse_args()
    summary=json.loads((args.directory/'summary.json').read_text())
    groups=['clean','degraded','negative']
    labels=[f'{g.title()}\n(n={summary[g]["samples"]})' for g in groups]
    correct=[summary[g]['correct_attributions'] for g in groups]
    wrong=[summary[g]['wrong_attributions'] for g in groups]
    rejected=[summary[g]['rejected'] for g in groups]
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':11})
    fig,ax=plt.subplots(figsize=(8,4.8),layout='constrained')
    ax.bar(labels,correct,label='Correct attribution',color='#21885c')
    ax.bar(labels,wrong,bottom=correct,label='Wrong attribution',color='#c74242')
    ax.bar(labels,rejected,bottom=[a+b for a,b in zip(correct,wrong)],label='Rejected / no match',color='#718197')
    ax.set_ylabel('Number of synthetic images')
    ax.set_title('Watermark v1: clean recovery does not imply camera robustness')
    ax.legend(frameon=False,loc='upper left')
    ax.spines[['top','right']].set_visible(False)
    fig.savefig(args.directory/'watermark_outcomes.png',dpi=200)
    fig.savefig(args.directory/'watermark_outcomes.svg')
    plt.close(fig)
    print(args.directory/'watermark_outcomes.png')


if __name__=='__main__':main()
