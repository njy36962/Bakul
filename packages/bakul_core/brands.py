"""Compatibility module for :mod:`bakul_bijak.brands`."""

import sys

from bakul_bijak import brands

if __name__ == "__main__":
    brands.main()
else:
    sys.modules[__name__] = brands
