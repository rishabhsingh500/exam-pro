#!/usr/bin/env python3
"""Algorithm parity and synthetic rule tests; not model-accuracy experiments."""
import json
from pathlib import Path
import subprocess
import unittest
import numpy as np
from watermark_decoder import compute_payload,generate_tile
from watermark_research import embed,decode_array
from evaluate_research import evaluate


class ResearchTests(unittest.TestCase):
    def test_device_episode_timing_and_noise_rejection(self):
        script = r"""
        const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
        const window={};vm.runInNewContext(fs.readFileSync('device_monitor.js','utf8'),{window});
        const tracker=window.DeviceMonitor.createTracker();
        const phone=[{class:'cell phone',score:.9}];
        assert.equal(tracker.observe(phone,0),null);
        assert.equal(tracker.observe(phone,1249),null);
        assert.equal(tracker.observe(phone,1250).type,'phone_detected');
        assert.equal(tracker.observe(phone,1500),null);
        // Detection gaps reset the sustained-observation timer.
        assert.equal(tracker.observe(phone,6000),null);
        assert.equal(tracker.observe(phone,7250).type,'phone_detected');
        assert.equal(tracker.observe([{class:'cell phone',score:.4}],7300),null);
        assert.equal(tracker.observe([{class:'camera',score:.99}],9000),null);
        assert.equal(tracker.observe([{class:'person',score:.99}],10000),null);
        const simultaneous=window.DeviceMonitor.createTracker();
        const devices=[{class:'cell phone',score:.9},{class:'laptop',score:.8}];
        simultaneous.observe(devices,0);
        assert.equal(simultaneous.observe(devices,1300).type,'phone_detected');
        assert.equal(simultaneous.observe(devices,1400),null);
        console.log('ok');
        """
        self.assertEqual(subprocess.check_output(['node','-e',script],text=True).strip(),'ok')

    def test_javascript_python_payload_and_pixel_parity(self):
        script=r'''
        const fs=require('fs'),vm=require('vm');let tile;
        const ctx={createImageData:()=>({data:new Uint8ClampedArray(64*64*4)}),
                   putImageData:image=>tile=Array.from(image.data),drawImage(){},globalAlpha:1};
        const window={};const document={createElement:()=>({getContext:()=>ctx,width:64,height:64})};
        vm.runInNewContext(fs.readFileSync('watermark_encoder.js','utf8'),{window,document,Uint8ClampedArray,console});
        window.WatermarkEngine.init('student_🧪','exam',498720);
        window.WatermarkEngine.applyToCanvas({width:64,height:64,getContext:()=>ctx});
        console.log(JSON.stringify({info:window.WatermarkEngine.getPayloadInfo(),tile}));
        '''
        result=json.loads(subprocess.check_output(['node','-e',script],text=True))
        lo,hi=compute_payload('student_🧪','exam',498720)
        self.assertEqual((result['info']['payloadLo'],result['info']['payloadHi']),(lo,hi))
        self.assertEqual(result['tile'],generate_tile(lo,hi).ravel().tolist())

    def test_real_algorithm_accepts_clean_and_rejects_negative(self):
        candidates=[{'uid':f'synthetic_{i}','exam_id':'exam','hour_token':498720} for i in range(10)]
        original=np.full((256,384,3),35,np.uint8)
        encoded=embed(original,'synthetic_3','exam',498720)
        result=decode_array(encoded,candidates)
        self.assertTrue(result['matched'])
        self.assertEqual(result['candidate']['uid'],'synthetic_3')
        self.assertFalse(decode_array(original,candidates)['matched'])

    def test_translation_and_ambiguous_candidate_rejection(self):
        candidates=[{'uid':'synthetic','exam_id':'exam','hour_token':498720}]
        image=embed(np.full((384,640,3),35,np.uint8),'synthetic','exam',498720)
        self.assertTrue(decode_array(image[13:333,21:597],candidates)['matched'])
        self.assertFalse(decode_array(image,candidates*2)['matched'])

    def test_gaze_rule_timing_with_synthetic_inputs(self):
        script=r'''
        const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');let now=10000;
        const source=fs.readFileSync('gaze_monitor.js','utf8').replace('global.GazeMonitor = GazeMonitor;',
            'global._test={reset:_resetState,process:_processAlerts,config:o=>_opts=o}; global.GazeMonitor=GazeMonitor;');
        const window={};
        vm.runInNewContext(source,{window,Date:class extends Date {static now(){return now;}},performance:{now:()=>now},console:{log(){}}});
        const events=[];window._test.reset();window._test.config({onWarning:type=>events.push(type)});
        window._test.process({multiFaceLandmarks:[]});
        now+=1999;window._test.process({multiFaceLandmarks:[]});assert.equal(events.length,0);
        now+=2;window._test.process({multiFaceLandmarks:[]});assert.equal(events[0],'face_absent');
        console.log(JSON.stringify({checks:2}));
        '''
        self.assertEqual(json.loads(subprocess.check_output(['node','-e',script],text=True))['checks'],2)

    def test_liveness_insufficient_data_and_static_signal(self):
        script=r'''
        const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
        const source=fs.readFileSync('face_verify.js','utf8').replace('global.FaceVerify = FaceVerify;',
          'global._test={analyse:_analyseLiveness,set:(ears,areas)=>{_earSamples=ears.map(ear=>({ear}));_bboxSamples=areas.map(area=>({area}));}}; global.FaceVerify=FaceVerify;');
        const window={};vm.runInNewContext(source,{window,console});
        assert.equal(window._test.analyse().earStd,null);
        window._test.set(Array(10).fill(.3),Array(10).fill(1000));
        assert.equal(window._test.analyse().spoofDetected,true);
        console.log(JSON.stringify({checks:2}));
        '''
        self.assertEqual(json.loads(subprocess.check_output(['node','-e',script],text=True))['checks'],2)

    def test_shortened_gaze_grace_and_blink_not_counted_as_gaze(self):
        script=r'''
        const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');let now=10000;
        const source=fs.readFileSync('gaze_monitor.js','utf8').replace('global.GazeMonitor = GazeMonitor;',
            'global._test={reset:_resetState,process:_processAlerts,config:o=>_opts=o,pose:v=>_estimateHeadPose=()=>v,ear:v=>_computeEAR=()=>v}; global.GazeMonitor=GazeMonitor;');
        const window={};vm.runInNewContext(source,{window,Date:class extends Date{static now(){return now;}},console:{log(){}}});
        const events=[];window._test.reset();window._test.config({onWarning:type=>events.push(type)});
        window._test.pose({yawDeg:30,pitchDeg:0});window._test.ear(.3);
        const input={multiFaceLandmarks:[[]]};window._test.process(input);
        now+=1249;window._test.process(input);assert.equal(events.length,0);
        now+=2;window._test.process(input);assert.equal(events[0],'head_turn');
        window._test.reset();events.length=0;window._test.pose({yawDeg:0,pitchDeg:0});window._test.ear(.1);
        window._test.process(input);now+=2000;window._test.process(input);assert.equal(events.length,0);
        console.log(JSON.stringify({checks:3}));
        '''
        self.assertEqual(json.loads(subprocess.check_output(['node','-e',script],text=True))['checks'],3)

    def test_head_tilt_and_absence_are_distinct_events_with_metrics(self):
        script=r'''
        const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');let now=10000;
        const source=fs.readFileSync('gaze_monitor.js','utf8').replace('global.GazeMonitor = GazeMonitor;',
          'global._test={reset:_resetState,process:_processAlerts,config:o=>_opts=o,pose:v=>_estimateHeadPose=()=>v,ear:v=>_computeEAR=()=>v}; global.GazeMonitor=GazeMonitor;');
        const window={};vm.runInNewContext(source,{window,Date:class extends Date{static now(){return now;}},console:{log(){}}});
        const events=[];window._test.reset();window._test.config({onWarning:(type,count,metrics)=>events.push({type,metrics})});
        window._test.pose({yawDeg:0,pitchDeg:32});window._test.ear(.3);
        const face={multiFaceLandmarks:[[]]};window._test.process(face);now+=1300;window._test.process(face);
        assert.equal(events[0].type,'head_tilt');assert.equal(events[0].metrics.pitch_deg,32);
        window._test.process({multiFaceLandmarks:[]});now+=2100;window._test.process({multiFaceLandmarks:[]});
        assert.equal(events[1].type,'face_absent');assert.equal(events[1].metrics.face_count,0);
        console.log(JSON.stringify({checks:4}));
        '''
        self.assertEqual(json.loads(subprocess.check_output(['node','-e',script],text=True))['checks'],4)

    def test_identity_mismatch_is_not_overwritten_by_liveness(self):
        script=r'''
        const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
        const window={};vm.runInNewContext(fs.readFileSync('face_verify.js','utf8'),{window,console,setInterval:()=>1,clearInterval(){}});
        window.FaceVerify.loadStoredDescriptor=async()=>new Float32Array(128);
        window.FaceVerify.verifyFace=async()=>({noFace:false,match:false,distance:.9,spoofDetected:true,earStd:0,bboxStd:0});
        const events=[];
        (async()=>{await window.FaceVerify.startPeriodicVerification({},'fixture',{},
          {onMismatch:()=>events.push('identity_mismatch'),onSpoof:()=>events.push('spoof_attempt')});
          assert.deepEqual(events,['identity_mismatch']);console.log(JSON.stringify({checks:1}));})();
        '''
        output=subprocess.check_output(['node','-e',script],text=True).splitlines()
        self.assertEqual(json.loads(output[-1])['checks'],1)

    def test_metric_arithmetic_and_empty_data_rejection(self):
        with self.assertRaises(ValueError):evaluate([])
        rows=[{'subject_id':'synthetic','trial_id':str(i),'y_true':str(a),'y_pred':str(p)} for i,(a,p) in enumerate([(1,1),(1,0),(0,1),(0,0)])]
        result=evaluate(rows)
        self.assertEqual(result['accuracy'],.5)
        self.assertEqual(result['precision'],.5)
        self.assertEqual(result['recall'],.5)


if __name__=='__main__':unittest.main(verbosity=2)
