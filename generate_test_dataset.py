#!/usr/bin/env python3
"""Reproducible synthetic watermark benchmark. Does not measure real camera accuracy."""
import argparse
import csv
import json
from pathlib import Path
import platform
import time
import cv2
import numpy as np
from watermark_research import VERSION, THRESHOLD, MIN_MARGIN, embed, decode_array, quality


def base_image():
    image=np.full((384,640,3),(35,30,25),np.uint8)
    cv2.putText(image,'ExamPro synthetic assessment',(24,50),cv2.FONT_HERSHEY_SIMPLEX,.7,(230,230,230),1,cv2.LINE_AA)
    for i,text in enumerate(['Q1. Which data structure uses FIFO?','A. Stack','B. Queue','C. Tree','D. Graph']):
        cv2.putText(image,text,(24,100+i*44),cv2.FONT_HERSHEY_SIMPLEX,.55,(210,210,210),1,cv2.LINE_AA)
    return image


def distort(image,angle,distance,lighting,rng):
    h,w=image.shape[:2]
    dx=int(w*.15*np.sin(np.deg2rad(angle)));dy=int(h*.10*np.sin(np.deg2rad(angle)))
    matrix=cv2.getPerspectiveTransform(np.float32([[0,0],[w,0],[w,h],[0,h]]),
             np.float32([[dx,dy],[w-dx,0],[w,h],[0,h-dy]]))
    result=cv2.warpPerspective(image,matrix,(w,h),borderValue=(20,20,20))
    # Distance is a blur proxy, not a physical camera-distance calibration.
    kernel={30:3,60:5,100:7}[distance]
    result=cv2.GaussianBlur(result,(kernel,kernel),0).astype(float)
    if lighting=='dim_glare':
        x,y=np.meshgrid(np.linspace(-1,1,w),np.linspace(-1,1,h))
        result=.65*result+np.exp(-(x*x+y*y)*1.5)[:,:,None]*35
    result=np.clip(result+rng.normal(0,2,result.shape),0,255).astype(np.uint8)
    ok,encoded=cv2.imencode('.jpg',result,[cv2.IMWRITE_JPEG_QUALITY,75])
    if not ok:raise RuntimeError('JPEG encoding failed')
    return cv2.imdecode(encoded,cv2.IMREAD_COLOR)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--students',type=int,default=50)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--output',type=Path,default=Path('experiment_results/watermark-v1'))
    parser.add_argument('--save-images',action='store_true')
    args=parser.parse_args()
    if not 2<=args.students<=100:parser.error('Use 2–100 synthetic identities')
    args.output.mkdir(parents=True,exist_ok=True)
    image_dir=args.output/'images'
    if args.save_images:image_dir.mkdir(exist_ok=True)
    rng=np.random.default_rng(args.seed)
    hour,exam_id=498720,'synthetic-watermark-v1'
    candidates=[{'uid':f'synthetic_{i:03d}','name':f'Synthetic identity {i:03d}',
                 'exam_id':exam_id,'hour_token':hour} for i in range(args.students)]
    (args.output/'candidates.json').write_text(json.dumps(candidates,indent=2))
    rows=[];qualities=[];started=time.perf_counter()
    original=base_image()
    def evaluate(image,candidate,group,angle=0,distance=0,lighting='none'):
        then=time.perf_counter();result=decode_array(image,candidates)
        predicted=(result.get('candidate') or {}).get('uid','')
        uid=candidate['uid'] if candidate else ''
        filename=f'{group}_{uid or len(rows)}_{angle}_{distance}_{lighting}.png'
        if args.save_images:cv2.imwrite(str(image_dir/filename),image)
        rows.append({'filename':filename,'group':group,'uid':uid,'angle_deg':angle,'distance_blur_proxy_cm':distance,
            'lighting':lighting,'predicted_uid':predicted,'matched':result['matched'],
            'correct':bool(uid and predicted==uid),'ncc':result.get('ncc_score',0),
            'margin':result.get('margin',0),'decode_ms':1000*(time.perf_counter()-then)})
    for i,candidate in enumerate(candidates):
        encoded=embed(original,candidate['uid'],exam_id,hour)
        qualities.append({'uid':candidate['uid'],**quality(original,encoded)})
        evaluate(encoded,candidate,'clean')
        for angle in [0,15,30]:
            for distance in [30,60,100]:
                for lighting in ['bright','dim_glare']:
                    evaluate(distort(encoded,angle,distance,lighting,rng),candidate,'degraded',angle,distance,lighting)
        evaluate(distort(original,[0,15,30][i%3],[30,60,100][i%3],['bright','dim_glare'][i%2],rng),None,'negative')
        if (i+1)%10==0:print(f'Evaluated {i+1}/{args.students} synthetic identities',flush=True)
    for filename,values in [('observations.csv',rows),('visual_quality.csv',qualities)]:
        with (args.output/filename).open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(values[0]));writer.writeheader();writer.writerows(values)
    def group_summary(group):
        values=[r for r in rows if r['group']==group]
        return {'samples':len(values),'accepted':sum(r['matched'] for r in values),
                'correct_attributions':sum(r['correct'] for r in values),
                'wrong_attributions':sum(r['matched'] and not r['correct'] for r in values),
                'rejected':sum(not r['matched'] for r in values)}
    summary={'algorithm':VERSION,'seed':args.seed,'identities':args.students,'threshold':THRESHOLD,'minimum_margin':MIN_MARGIN,
        'clean':group_summary('clean'),'degraded':group_summary('degraded'),'negative':group_summary('negative'),
        'mean_psnr_db':float(np.mean([r['psnr_db'] for r in qualities])),
        'mean_ssim_luminance':float(np.mean([r['ssim_luminance'] for r in qualities])),
        'mean_decode_ms':float(np.mean([r['decode_ms'] for r in rows])),
        'elapsed_seconds':time.perf_counter()-started,'python':platform.python_version(),'opencv':cv2.__version__,'numpy':np.__version__,
        'limitations':['Synthetic images only; no participants or physical camera captures.',
            'Fixed content, size and candidate population; thresholds not independently calibrated.',
            'Distance and lighting labels are simulation proxies.',
            'No payload decoding or BCH implemented; BER is not measured.',
            'No gaze, identity, spoof resistance or browser FPS accuracy measured.']}
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))


if __name__=='__main__':main()
