"""Compatibility module for :mod:`bakul_bijak.store_locations`."""

import sys

from bakul_bijak import store_locations

if __name__ == "__main__":
    store_locations.main()
else:
    sys.modules[__name__] = store_locations
