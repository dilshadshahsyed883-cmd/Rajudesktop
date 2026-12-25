"""CPU-only adaptation of Clipivo_V2/_internal/v22/engine.py (user repository).
SCRFD detection and ArcFace reference similarity; no external requests.
"""
from pathlib import Path
import hashlib
import cv2
import numpy as np
TARGET=np.array([[38.2946,51.6963],[73.5318,51.5014],[56.0252,71.7366],[41.5493,92.2041],[70.7299,92.2041]],np.float32)
# Last two landmarks correspond to the ArcFace 112x112 template.
TARGET[3]=[41.5493,92.3655]
MODEL_FILES={
 'det_10g.onnx':(16923827,'5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91'),
 'w600k_r50.onnx':(174383860,'4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43')}
def verify(folder):
    for name,(size,digest) in MODEL_FILES.items():
        p=Path(folder)/name
        if not p.is_file(): raise FileNotFoundError(f'Missing {p}. Copy your existing models here.')
        if p.stat().st_size!=size: raise ValueError(f'Unexpected model size: {name}')
        with p.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=digest: raise ValueError(f'Model checksum mismatch: {name}')
def unit(v):
    v=np.asarray(v,dtype=np.float32).ravel(); n=np.linalg.norm(v)
    if not np.isfinite(n) or n<1e-8: raise ValueError('Invalid embedding')
    return v/n
class Engine:
    def __init__(self,folder,size=640):
        import onnxruntime as ort
        verify(folder); self.size=size; cv2.setNumThreads(1)
        opt=ort.SessionOptions(); opt.intra_op_num_threads=2;opt.inter_op_num_threads=1;opt.log_severity_level=3
        self.det=ort.InferenceSession(str(Path(folder)/'det_10g.onnx'),sess_options=opt,providers=['CPUExecutionProvider'])
        self.rec=ort.InferenceSession(str(Path(folder)/'w600k_r50.onnx'),sess_options=opt,providers=['CPUExecutionProvider'])
    def get(self,image):
        h,w=image.shape[:2]; s=self.size; scale=s/max(h,w); nh,nw=max(1,int(h*scale)),max(1,int(w*scale))
        canvas=np.zeros((s,s,3),np.uint8); canvas[:nh,:nw]=cv2.resize(image,(nw,nh))
        blob=cv2.dnn.blobFromImage(canvas,1/128.,(s,s),(127.5,)*3,swapRB=True)
        outputs=self.det.run(None,{self.det.get_inputs()[0].name:blob}); count=len(outputs)
        if count not in (9,15): raise ValueError('Expected SCRFD model with five landmarks')
        levels=count//3; strides=[8,16,32] if levels==3 else [8,16,32,64,128]; anchors=2 if levels==3 else 1
        boxes=[]; scores=[]; points=[]
        for i,st in enumerate(strides):
            sc=np.asarray(outputs[i]).reshape(-1); bd=np.asarray(outputs[i+levels]).reshape(-1,4)*st; pd=np.asarray(outputs[i+2*levels]).reshape(-1,5,2)*st
            centres=np.stack(np.mgrid[:s//st,:s//st][::-1],axis=-1).reshape(-1,2).astype(np.float32)*st; centres=np.repeat(centres,anchors,axis=0)
            idx=np.flatnonzero(sc>=.5); c=centres[idx]; d=bd[idx]
            boxes.extend(np.column_stack([c[:,0]-d[:,0],c[:,1]-d[:,1],c[:,0]+d[:,2],c[:,1]+d[:,3]])/scale); scores.extend(sc[idx]); points.extend((pd[idx]+c[:,None,:])/scale)
        if not boxes:return []
        boxes=np.asarray(boxes); xywh=boxes.copy(); xywh[:,2:]-=xywh[:,:2]
        keep=cv2.dnn.NMSBoxes(xywh.tolist(),[float(x) for x in scores],.5,.4)
        results=[]
        for i in np.asarray(keep).reshape(-1):
            x1,y1,x2,y2=boxes[i]; x1=max(0,int(x1)); y1=max(0,int(y1)); x2=min(w,int(np.ceil(x2))); y2=min(h,int(np.ceil(y2)))
            if min(x2-x1,y2-y1)<24:continue
            mat,_=cv2.estimateAffinePartial2D(np.asarray(points[i],np.float32),TARGET,method=cv2.LMEDS)
            if mat is None:continue
            aligned=cv2.warpAffine(image,mat,(112,112)); blob=cv2.dnn.blobFromImage(aligned,1/127.5,(112,112),(127.5,)*3,swapRB=True)
            emb=unit(self.rec.run(None,{self.rec.get_inputs()[0].name:blob})[0]); results.append(emb)
        return results
