"""Optional research comparison against configured FetalCLIP prompts."""
import json
import hashlib
import os
from time import perf_counter
from functools import lru_cache
from pathlib import Path
from threading import Lock

from PIL import Image
import numpy as np

from .image_processing import normalise

_model_lock = Lock()


@lru_cache(maxsize=1)
def load_fetalclip(manifest):
    import open_clip
    import torch

    path = Path(manifest)
    spec = json.loads(path.read_text())
    if os.environ.get('ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH') != '1':
        raise ValueError('FetalCLIP requires noncommercial research configuration')
    weights = Path(os.environ.get('FETALCLIP_MODEL_PATH') or path.parent / spec['weights']).expanduser()
    with weights.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    if checksum != spec['sha256']:
        raise ValueError('FetalCLIP checkpoint checksum mismatch')
    prompts = spec['prompts']
    if not isinstance(prompts, dict) or len(prompts) < 2 or not spec['version']:
        raise ValueError('Configure at least two comparison prompts and a model version')
    with _model_lock:
        open_clip.factory._MODEL_CONFIGS['EchoScanFetalCLIP'] = json.loads(
            (path.parent / spec['config']).read_text()
        )
        model, _, transform = open_clip.create_model_and_transforms('EchoScanFetalCLIP')
        checkpoint = torch.load(weights, map_location='cpu', weights_only=True)
        state = checkpoint.get('state_dict', checkpoint)
        if state and all(key.startswith('module.') for key in state):
            state = {key.removeprefix('module.'): value for key, value in state.items()}
        model.load_state_dict(state, strict=True)
        model.eval()
        tokens = open_clip.get_tokenizer('EchoScanFetalCLIP')(list(prompts.values()))
        with torch.inference_mode():
            text = torch.nn.functional.normalize(model.encode_text(tokens), dim=-1)
    return model, transform, text, spec



def openclip_image(pixels):
    """Preserve ordinary 8-bit inputs; map higher bit depth grayscale to RGB."""
    if isinstance(pixels, Image.Image):
        return pixels.convert('RGB')
    array = np.asarray(pixels)
    if array.min() < 0 or array.max() > 255:
        array = normalise(array) * 255
    return Image.fromarray(array.astype(np.uint8)).convert('RGB')


def compare_prompts(pixels, manifest):
    import torch

    model, transform, text, spec = load_fetalclip(manifest)
    started = perf_counter()
    image = openclip_image(pixels)
    with torch.inference_mode():
        encoded = torch.nn.functional.normalize(model.encode_image(transform(image)[None]), dim=-1)
        similarities = (encoded @ text.T)[0]
    if not torch.isfinite(similarities).all():
        raise ValueError('Nonfinite similarity')
    return {'status': 'Research inference complete', 'version': spec['version'],
            'execution_ms': round((perf_counter() - started) * 1000, 2), 'clinical_verification': False,
            'classes': list(spec['prompts']), 'score_type': 'Cosine similarity with text prompts',
            'scores': dict(zip(spec['prompts'], similarities.tolist()))}
