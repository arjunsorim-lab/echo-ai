"""Audit the public FH-3K release, without copying patient images into outputs."""
import argparse, hashlib, json
from collections import Counter, defaultdict
from pathlib import Path
from PIL import Image
import numpy as np

def audit(root):
    labels=defaultdict(list); images=defaultdict(list); classes={}
    for p in sorted((root/'Labels').rglob('*.json')):
        labels[hashlib.sha256(p.read_bytes()).hexdigest()].append(p)
    for d in sorted((root/'Labels').iterdir()):
        c=Counter()
        for p in d.glob('*.json'):
            c.update(s['label'] for s in json.loads(p.read_text())['shapes'])
        classes[d.name]=dict(c)
    for p in sorted((root/'images').rglob('*.png')):
        with Image.open(p) as im:
            a=np.asarray(im.convert('L'))
        h=hashlib.sha256(str(a.shape).encode()+a.tobytes()).hexdigest()
        images[h].append(p)
    conflict=Counter('|'.join(sorted({p.parent.name for p in v})) for v in images.values() if len({p.parent for p in v})>1)
    return {'source':'https://github.com/1024Strawberries/FH-3K/releases/tag/FH-3K-V1',
            'image_file_count':sum(map(len,images.values())), 'unique_grayscale_images':len(images),
            'annotation_file_count':sum(map(len,labels.values())), 'unique_annotation_files':len(labels),
            'annotation_hash_multiplicity':dict(Counter(map(len,labels.values()))),
            'annotation_labels_by_directory':classes,'cross_view_duplicate_groups':dict(conflict),
            'chamber_training_eligible':False,'landmark_training_eligible':False,
            'patient_grouping_verified':False,'note':'Only these released archives were audited; this does not assess the unreleased full dataset.'}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.write_text(json.dumps(audit(a.root),indent=2))
