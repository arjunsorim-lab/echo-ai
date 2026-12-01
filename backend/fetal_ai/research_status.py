"""Read-only reports for the bundled research dashboard."""
import json
import os
from pathlib import Path

REPORTS = Path(__file__).parent / 'research'
MODEL_SETTINGS = {
    'FOCUS': 'ECHO_FETAL_FOCUS_MANIFEST',
    'FetalCLIP': 'ECHO_FETAL_CLIP_MANIFEST',
    'ResNet18': 'ECHO_FETAL_RESNET18_MANIFEST',
    'Chamber U-Net': 'ECHO_FETAL_CHAMBER_MODEL_MANIFEST',
    'Landmark model': 'ECHO_FETAL_LANDMARK_MANIFEST',
}


def model_evaluation():
    def report(name):
        try:
            return json.loads((REPORTS / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None

    models = {}
    for model, key in MODEL_SETTINGS.items():
        path = os.environ.get(key)
        status = 'Not configured'
        evaluation = 'No active evaluation'
        if path:
            try:
                manifest = Path(path).expanduser()
                config = json.loads(manifest.read_text())
                weights = config.get('weights') or config.get('checkpoint')
                if model == 'FetalCLIP':
                    weights = os.getenv('FETALCLIP_MODEL_PATH') or weights
                status = ('Checkpoint file available' if weights and (manifest.parent / weights).is_file()
                          else 'Checkpoint missing or unspecified')
                if (config.get('evaluation') or config.get('evaluation_report')
                        or config.get('independent_test_evaluation')):
                    evaluation = 'Evaluation reference declared; runtime checks apply'
                if model == 'FOCUS':
                    from .inference import focus_metrics
                    if focus_metrics(manifest, config):
                        evaluation = 'Matching held-out evaluation metadata'
                if model == 'ResNet18':
                    from .resnet18_inference import checked_manifest
                    if config.get('inference_enabled') is True:
                        try:
                            checked_manifest(manifest)
                            evaluation = 'Passed manifest and held-out evaluation checks'
                        except (OSError, ValueError, KeyError, TypeError):
                            status = 'Inference rejected by admission checks'
                if config.get('inference_enabled') is False or (
                        model == 'FetalCLIP' and os.getenv('ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH') != '1'):
                    status = 'Inference disabled'
            except (OSError, ValueError, TypeError, AttributeError):
                status = 'Manifest unavailable'
        if model == 'ResNet18' and status == 'Not configured':
            evaluation = 'Bundled file-slot pilot only'
        models[model] = {'availability': status, 'evaluation': evaluation}
    return {'slot_pilot': report('fcu_slot_report.json'), 'fh3k_audit': report('fh3k_audit.json'), 'models': models}
