"""Desktop picker metadata and WASM host options, without importing Qt."""

import json


def fakepod_profile(root):
    # 'src' is also distributed with the packaged Windows desktop.
    data = json.loads((root / 'src/fakepod-s31-profile.json').read_text(encoding='utf-8'))
    return {
        'label': 'FakePod Nano Pro · ESP32-S31 · CO5300 · 460 × 460',
        'width': data['width'],
        'height': data['height'],
        'board': data['board'],
        'arch': data['arch'],
        'soc': data['soc'],
        'touch': data['maxTouchPoints'],
        'target': 'riscv',
    }


def bridge_profile_options(profile_key, profile):
    """S31 selects the canonical Host profile by ID, never a partial override."""
    if profile_key == 'fakepod-s31':
        return {'profile': profile_key}
    return {
        'maxTouchPoints': profile['touch'],
        'deviceProfile': {
            **{k: profile[k] for k in ('board', 'arch', 'soc')},
            'platform': 'simulator' if profile_key == 'custom' else 'desktop',
        },
        'missingFeatures': (
            ['accelerometer', 'gyroscope'] if profile_key == 'osptek-p4' else []
        ),
    }
