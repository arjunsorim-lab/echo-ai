"""Inference adapted from the supplied Echo_AI_FOCUS/echo_compare.py."""
import base64
import csv
import json
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch import nn
from .measurements import research_area_ratio

SIZE = 128
DEVICE = 'cpu'


def canvas(image, mask=False):
    """Resize without stretching. Keep the padding box for inverse transforms."""
    image = image.convert('L')
    w, h = image.size
    scale = SIZE / max(w,h)
    nw, nh = max(1,round(w*scale)), max(1,round(h*scale))
    x, y = (SIZE-nw)//2, (SIZE-nh)//2
    mode = Image.Resampling.NEAREST if mask else Image.Resampling.BILINEAR
    result = Image.new('L',(SIZE,SIZE))
    result.paste(image.resize((nw,nh),mode),(x,y))
    arr = np.asarray(result,dtype=np.float32)/255
    return (arr > .5).astype(np.float32) if mask else arr, (x,y,nw,nh)


def conv(a,b):
    return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.ReLU(),nn.Conv2d(b,b,3,padding=1),nn.ReLU())


class SmallUNet(nn.Module):
    """Two independent outputs; heart is contained within thorax, not exclusive."""
    def __init__(self):
        super().__init__()
        self.enc1=conv(1,12); self.enc2=conv(12,24); self.enc3=conv(24,48)
        self.pool=nn.MaxPool2d(2)
        self.middle=conv(48,64)
        self.up3=nn.ConvTranspose2d(64,48,2,2); self.dec3=conv(96,48)
        self.up2=nn.ConvTranspose2d(48,24,2,2); self.dec2=conv(48,24)
        self.up1=nn.ConvTranspose2d(24,12,2,2); self.dec1=conv(24,12)
        self.out=nn.Conv2d(12,2,1)
    def forward(self,x):
        a=self.enc1(x); b=self.enc2(self.pool(a)); c=self.enc3(self.pool(b))
        d=self.middle(self.pool(c))
        e=self.dec3(torch.cat([self.up3(d),c],1))
        f=self.dec2(torch.cat([self.up2(e),b],1))
        return self.out(self.dec1(torch.cat([self.up1(f),a],1)))


@lru_cache(maxsize=2)
def load_model(path):
    ckpt=torch.load(path,map_location=DEVICE,weights_only=True)
    if ckpt['size']!=SIZE or ckpt['channels']!=['heart','thorax'] or ckpt['dataset']!='FOCUS v1.0':
        raise ValueError('Not a compatible Echo AI research checkpoint')
    model=SmallUNet().to(DEVICE); model.load_state_dict(ckpt['state_dict']); return model.eval()


@torch.inference_mode()
def predict(model,im):
    arr,(x,y,w,h)=canvas(im)
    logits=model(torch.tensor(arr)[None,None].to(DEVICE))[0]
    masks=(logits.sigmoid().cpu().numpy()>=.5)[:,y:y+h,x:x+w]
    restored=[np.asarray(Image.fromarray(m.astype('uint8')*255).resize(im.size,Image.Resampling.NEAREST))>127 for m in masks]
    return restored


def focus_reference(bundle):
    bundle = Path(bundle).expanduser()
    with (bundle / 'example_output/focus_reference.csv').open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    values = np.array([float(row['cardiothoracic_area_percent']) for row in rows
                       if row['split'] == 'testing' and float(row['heart_outside_fraction']) <= .01])
    if len(values) < 2 or not np.isfinite(values).all() or not np.all((values > 0) & (values < 100)):
        raise ValueError('The FOCUS reference needs at least two valid test measurements.')
    counts, edges = np.histogram(values, bins=12)
    return {'mean': float(values.mean()), 'sample_sd': float(values.std(ddof=1)),
            'n': len(values), 'counts': counts.tolist(), 'edges': edges.tolist(),
            'box': np.percentile(values, [0, 25, 50, 75, 100]).tolist()}


def compare_panel(pixels, directory, pixel_spacing_xy=None):
    """Measure the selected crop and summarize the supplied held-out annotations."""
    bundle = Path(directory).expanduser()
    from .focus_preprocess import image_data_url, remove_margin_text
    original = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).convert('L')
    cleaned, text_cleanup = remove_margin_text(np.asarray(original))
    image = Image.fromarray(cleaned)
    model = load_model(bundle / 'focus_model.pt')
    heart, thorax = predict(model, image)
    cardiac, thoracic = (int(np.count_nonzero(mask)) for mask in (heart, thorax))
    flags = []
    if not 0 < cardiac < thoracic:
        flags.append('Empty or implausible masks.')
    if np.count_nonzero(heart & ~thorax) > cardiac * .01:
        flags.append('More than 1% of the predicted heart lies outside the thorax.')
    if any(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()
           for mask in (heart, thorax)):
        flags.append('A predicted cardiac or thoracic mask touches the panel edge and may be clipped.')

    reference = focus_reference(bundle)
    metrics = json.loads((bundle / 'example_output/model_metrics.json').read_text())

    # An interior pixel is surrounded on all four sides by the same mask.
    overlay = np.asarray(original.convert('RGB')).copy()
    for mask, color in ((thorax, (22, 184, 223)), (heart, (255, 180, 71))):
        pad = np.pad(mask, 1)
        interior = pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
        overlay[mask & ~interior] = color
    png = BytesIO()
    Image.fromarray(overlay).save(png, format='PNG')
    mask_preview = np.zeros((*heart.shape, 3), dtype=np.uint8)
    mask_preview[thorax] = (22, 184, 223)
    mask_preview[heart] = (255, 180, 71)
    model_input, _ = canvas(image)
    # A ratio is a dimensionless measurement, but it is still withheld when
    # the masks fail the panel-boundary or containment checks.
    outside_fraction = np.count_nonzero(heart & ~thorax) / max(cardiac, 1)
    research_ratio = research_area_ratio(cardiac, thoracic, outside_fraction)
    calibrated_areas = None
    if pixel_spacing_xy is not None:
        spacing = np.asarray(pixel_spacing_xy, dtype=np.float64)
        if spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
            raise ValueError('Valid positive pixel spacing is required for mm² areas')
        calibrated_areas = {
            'cardiac_area_mm2': float(cardiac * spacing[0] * spacing[1]),
            'thoracic_area_mm2': float(thoracic * spacing[0] * spacing[1]),
        }
    return {
        'status': 'Measurement withheld' if flags else 'Research inference complete',
        'version': 'Supplied FOCUS v1.0 SmallUNet', 'verified': False, 'flags': flags,
        'calibrated_areas': calibrated_areas,
        'cardiothoracic_area_ratio': None if flags else research_ratio,
        'research_candidate_ratio': None if flags else research_ratio,
        'developer_diagnostics': {
            'cardiac_area_pixels': cardiac,
            'thoracic_area_pixels': thoracic,
            'mask_shape': list(heart.shape),
            'heart_outside_fraction': float(outside_fraction),
        },
        'mask_relationship': 'within research tolerance' if not flags else 'review required',
        'overlay': 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode(),
        'diagnostics': {
            'original_panel': image_data_url(np.asarray(original)),
            'preprocessed_panel': image_data_url((model_input * 255).astype(np.uint8)),
            'predicted_mask': image_data_url(mask_preview, mode='RGB'),
            'overlay': 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode(),
            'text_cleanup': text_cleanup,
            'preprocessing': 'FOCUS grayscale, 128×128 aspect-preserving letterbox, pixel values [0,1]',
        },
        'reference': reference,
        'metrics': metrics,
    }
