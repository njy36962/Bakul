"""Compatibility module for :mod:`bakul_bijak.basket`."""

import sys

from bakul_bijak import basket

sys.modules[__name__] = basket
