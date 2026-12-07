"""Compatibility module for :mod:`bakul_bijak.database`."""

import sys

from bakul_bijak import database

sys.modules[__name__] = database
