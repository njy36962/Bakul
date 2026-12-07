"""Compatibility module for :mod:`bakul_bijak.price_service`."""

import sys

from bakul_bijak import price_service

sys.modules[__name__] = price_service
