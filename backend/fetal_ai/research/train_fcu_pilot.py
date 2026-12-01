"""Research pilot: folder-file slots, NOT verified anatomical labels."""
import argparse, json, random
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
from torchvision.models import resnet18

def pixel_tensor(path):
    with Image.open(path) as im:
        # Fixed central crop excludes machine headers and much of the UI.
        # It is not a guarantee of de-identification.
        w,h=im.size
        im=im.crop((round(w*.12), round(h*.15), round(w*.82), round(h*.88)))
        im=ImageOps.fit(im.convert("L"), (96,96))
        a=np.array(im, dtype=np.float32)/255.
    return torch.from_numpy(a).unsqueeze(0).repeat(3,1,1)

def run(root, output, epochs):
    torch.manual_seed(17)
    torch.set_num_threads(4)
    folders=sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("A"))
    assert len(folders)==30
    random.Random(17).shuffle(folders)
    splits=[folders[:20],folders[20:25],folders[25:]]
    def dataset(groups):
        items=[(p, int(p.stem)-1) for folder in groups for p in sorted(folder.iterdir()) if p.suffix.lower()==".jpg"]
        assert len(items)==5*len(groups)
        return TensorDataset(torch.stack([pixel_tensor(p) for p,y in items]),torch.tensor([y for p,y in items]))
    train,val,test=map(dataset,splits)
    net=resnet18(weights=None,num_classes=5)
    opt=torch.optim.AdamW(net.parameters(),lr=.001)
    loss=nn.CrossEntropyLoss()
    def evaluate(ds):
        net.eval()
        with torch.inference_mode():
            logits=net(ds.tensors[0])
            y=ds.tensors[1]; pred=logits.argmax(1)
        return float((pred==y).float().mean()), y.tolist(),pred.tolist()
    best=-1; history=[]; best_state=None
    for epoch in range(epochs):
        net.train(); total=0
        for x,y in DataLoader(train,batch_size=10,shuffle=True):
            if random.random()<.5: x=x.flip(-1)
            opt.zero_grad(); l=loss(net(x),y);l.backward();opt.step();total+=l.item()*len(x)
        va,_,_=evaluate(val)
        history.append({"epoch":epoch+1,"train_loss":total/len(train),"validation_slot_accuracy":va})
        if va>best:
            best=va;best_state={k:v.detach().clone() for k,v in net.state_dict().items()}
        print(history[-1],flush=True)
    net.load_state_dict(best_state)
    acc,y,pred=evaluate(test)
    matrix=np.zeros((5,5),dtype=int)
    for a,b in zip(y,pred): matrix[a,b]+=1
    output.mkdir(exist_ok=True,parents=True)
    report={"task":"Predict numbered FCU image file slots; anatomy mapping unverified","anatomical_inference_enabled":False,
            "split_unit":"sample folder; patient independence not established","split_counts":[len(g) for g in splits],
            "image_counts":[len(train),len(val),len(test)],"classes":["slot_"+str(i) for i in range(1,6)],
            "dataset_doi":"10.5281/zenodo.18757737","dataset_md5":"77a29aba443b5c618a9953b079b822c1",
            "history":history,"best_validation_slot_accuracy":best,"held_out_slot_accuracy":acc,"confusion_matrix":matrix.tolist(),
            "limitations":["No expert view labels","No verified patient grouping","Small test set","Machine overlays may remain","Not a clinical or anatomical validation"]}
    torch.save({"state_dict":{k:(v.half() if v.is_floating_point() else v) for k,v in best_state.items()},"metadata":report},output/"fcu_slot_pilot.pt")
    (output/"fcu_slot_report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("dataset",type=Path);p.add_argument("--output",type=Path,default=Path("pilot"));p.add_argument("--epochs",type=int,default=5);a=p.parse_args();random.seed(17);run(a.dataset,a.output,a.epochs)
