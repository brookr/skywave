"""Mission modules. Each one lists the feature ids (kit/features.yaml) its code delivers.

tools/check.py reads MANIFESTS: a feature marked built in kit/features.yaml must be claimed here,
and every id claimed here must exist there.
"""
from . import m01_sky

MANIFESTS = [m01_sky.MANIFEST]
