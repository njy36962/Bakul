"""Compatibility module for :mod:`bakul_bijak.logging_config`."""

import sys

from bakul_bijak import logging_config

sys.modules[__name__] = logging_config
