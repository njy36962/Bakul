"""Compatibility module for :mod:`bakul_bijak.publication`."""

import sys

from bakul_bijak import publication

sys.modules[__name__] = publication
