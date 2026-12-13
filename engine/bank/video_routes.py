"""Dispatch video requests using each Tone's own backend contract."""

from . import TONES


MODES = {tone: module.VIDEO_MODES for tone, module in TONES.items()
         if hasattr(module, "VIDEO_MODES")}


def input_mode(tone, image_in, video_in):
    modes = MODES[tone]
    if len(modes) == 1:
        return next(iter(modes))
    return TONES[tone].input_mode(image_in, video_in)


def route(tone, mode, backend, *, single_reference=False, cfg=None):
    if backend not in MODES[tone][mode]:
        return None
    return TONES[tone].video_route(mode, backend, single_reference=single_reference, cfg=cfg)


def public_spec(tone, backend, cfg=None):
    modes = MODES[tone]
    spec, _ = route(tone, next(iter(modes)), backend, cfg=cfg)
    if len(modes) > 1:
        TONES[tone].expand_public_spec(spec)
    spec["modes"] = list(modes)
    return spec
