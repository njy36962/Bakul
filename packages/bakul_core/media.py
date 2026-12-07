"""Compatibility module for :mod:`bakul_bijak.media`."""

import sys

from bakul_bijak import media

if __name__ == "__main__":
    media.main()
else:
    sys.modules[__name__] = media
