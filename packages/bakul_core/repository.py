"""Compatibility module for :mod:`bakul_bijak.repository`."""

import sys

from bakul_bijak import repository

sys.modules[__name__] = repository
