"""Version 1 tiled-texture baseline. Scores are correlation, never probability or proof.

Only original-scale crops/screenshots are supported. Arbitrary camera geometry needs
separate validation and a stronger synchronized watermark before deployment.
"""
from functools import lru_cache
import math
import cv2
import numpy as np
from watermark_decoder import compute_payload, generate_tile, high_pass_filter, extract_watermark_tile

VERSION='tiled-texture-v1'
THRESHOLD=0.30
MIN_MARGIN=0.05


@lru_cache(maxsize=512)
def expected(uid,exam_id,hour):
    tile=generate_tile(*compute_payload(uid,exam_id,int(hour)))[:,:,1].astype(np.float64)
    tile-=tile.mean()
    return np.fft.fft2(tile),float(np.linalg.norm(tile))


def score_candidates(image,candidates):
    if image is None or image.ndim!=3 or min(image.shape[:2])<64 or max(image.shape[:2])>4096:
        raise ValueError('Use an image between 64 and 4096 pixels per side')
    extracted=extract_watermark_tile(high_pass_filter(image)).astype(np.float64)
    extracted-=extracted.mean()
    norm=float(np.linalg.norm(extracted))
    transformed=np.fft.fft2(extracted)
    scores=[]
    for candidate in candidates:
        reference,reference_norm=expected(candidate['uid'],candidate['exam_id'],int(candidate['hour_token']))
        correlations=np.fft.ifft2(transformed*np.conj(reference)).real
        peak=float(np.max(correlations)/(norm*reference_norm)) if norm*reference_norm>1e-9 else 0.0
        scores.append({**candidate,'ncc_score':peak})
    return sorted(scores,key=lambda x:x['ncc_score'],reverse=True)


def decode_array(image,candidates,threshold=THRESHOLD,minimum_margin=MIN_MARGIN):
    scores=score_candidates(image,candidates)
    if not scores:
        return {'status':'no_candidates','matched':False,'algorithm':VERSION}
    best=scores[0]
    runner=scores[1]['ncc_score'] if len(scores)>1 else 0.0
    margin=best['ncc_score']-runner
    matched=best['ncc_score']>=threshold and margin>=minimum_margin
    return {'status':'candidate_match' if matched else 'no_reliable_match','matched':matched,
            'algorithm':VERSION,'ncc_score':best['ncc_score'],'runner_up_score':runner,'margin':margin,
            'threshold':threshold,'minimum_margin':minimum_margin,
            'candidate':best if matched else None,
            'limitations':'Experimental original-scale texture matching. Uncalibrated threshold; human verification required.'}


def embed(base,uid,exam_id,hour):
    tile=generate_tile(*compute_payload(uid,exam_id,hour))[:,:,:3][:,:,::-1]
    h,w=base.shape[:2]
    tiled=np.tile(tile,(math.ceil(h/64),math.ceil(w/64),1))[:h,:w]
    # CSS background PNG stores 3% opacity as an 8-bit alpha channel.
    alpha=round(255*0.03)/255
    return np.clip(np.rint(base.astype(float)*(1-alpha)+tiled.astype(float)*alpha),0,255).astype(np.uint8)


def quality(original,encoded):
    a,b=original.astype(np.float64),encoded.astype(np.float64)
    mse=float(np.mean((a-b)**2))
    psnr=10*math.log10(255**2/mse) if mse else None
    # Local SSIM, 11x11 Gaussian window, measured on luminance.
    x=cv2.cvtColor(original,cv2.COLOR_BGR2GRAY).astype(float)
    y=cv2.cvtColor(encoded,cv2.COLOR_BGR2GRAY).astype(float)
    mu_x=cv2.GaussianBlur(x,(11,11),1.5);mu_y=cv2.GaussianBlur(y,(11,11),1.5)
    vx=cv2.GaussianBlur(x*x,(11,11),1.5)-mu_x*mu_x
    vy=cv2.GaussianBlur(y*y,(11,11),1.5)-mu_y*mu_y
    cov=cv2.GaussianBlur(x*y,(11,11),1.5)-mu_x*mu_y
    c1,c2=(.01*255)**2,(.03*255)**2
    ssim=float(np.mean(((2*mu_x*mu_y+c1)*(2*cov+c2))/((mu_x**2+mu_y**2+c1)*(vx+vy+c2))))
    return {'psnr_db':psnr,'ssim_luminance':ssim}
