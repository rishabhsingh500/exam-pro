#!/usr/bin/env python3
"""Calculate metrics from recorded binary trials. Empty templates never produce results."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean
from math import sqrt


def wilson_interval(successes, count):
    if not count:
        return None
    z=1.959963984540054
    proportion=successes/count
    denominator=1+z*z/count
    centre=(proportion+z*z/(2*count))/denominator
    radius=z*sqrt(proportion*(1-proportion)/count+z*z/(4*count*count))/denominator
    return [max(0,centre-radius),min(1,centre+radius)]


def evaluate(rows):
    if not rows:
        raise ValueError('No measured trials supplied; collect data before reporting accuracy')
    pairs=[];latencies=[];fps=[]
    seen=set()
    for row in rows:
        key=(row['subject_id'],row['trial_id'])
        if key in seen:raise ValueError('Duplicate subject/trial ID')
        seen.add(key)
        actual,predicted=row['y_true'],row['y_pred']
        if actual not in ('0','1') or predicted not in ('0','1'):
            raise ValueError('y_true and y_pred must be 0 or 1')
        pairs.append((int(actual),int(predicted)))
        for field,values in [('latency_ms',latencies),('fps',fps)]:
            if row.get(field):
                value=float(row[field])
                if not 0<=value<float('inf'):raise ValueError('Invalid nonnegative performance measurement')
                values.append(value)
    tp=sum(a==1 and p==1 for a,p in pairs);tn=sum(a==0 and p==0 for a,p in pairs)
    fp=sum(a==0 and p==1 for a,p in pairs);fn=sum(a==1 and p==0 for a,p in pairs)
    ratio=lambda a,b:a/b if b else None
    return {'trials':len(pairs),'subjects':len({r['subject_id'] for r in rows}),
            'tp':tp,'tn':tn,'fp':fp,'fn':fn,'accuracy':ratio(tp+tn,len(pairs)),
            'precision':ratio(tp,tp+fp),'recall':ratio(tp,tp+fn),'f1':ratio(2*tp,2*tp+fp+fn),
            'false_positive_rate':ratio(fp,fp+tn),'false_negative_rate':ratio(fn,fn+tp),
            'accuracy_wilson_95':wilson_interval(tp+tn,len(pairs)),
            'recall_wilson_95':wilson_interval(tp,tp+fn),
            'false_positive_rate_wilson_95':wilson_interval(fp,fp+tn),
            'mean_latency_ms':mean(latencies) if latencies else None,'mean_fps':mean(fps) if fps else None}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv',type=Path)
    parser.add_argument('--task',choices=['gaze','identity','spoof','device'],required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:
        with args.csv.open(newline='') as stream:result=evaluate(list(csv.DictReader(stream)))
    except (ValueError,KeyError) as error:parser.error(str(error))
    result['task']=args.task
    result['positive_definition']={'gaze':'looking away / annotated violation', 'identity':'genuine same person', 'spoof':'presentation attack','device':'a supported prohibited device visible in the webcam frame'}[args.task]
    if args.task=='identity':
        result['false_acceptance_rate']=result['false_positive_rate'];result['false_rejection_rate']=result['false_negative_rate']
    if args.task=='spoof':result['spoof_detection_rate']=result['recall']
    result['limitations']='Wilson intervals assume independent trials. Correlated trials from the same participant require subject-level analysis; sampling bias is not covered.'
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))


if __name__=='__main__':main()
