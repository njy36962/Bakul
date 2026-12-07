"""Publish a validated candidate or roll back to an existing retained release."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from bakul_bijak.config import Settings
from bakul_bijak.database import make_engine
from bakul_bijak.logging_config import configure_logging
from bakul_bijak.publication import publish_release, rollback_release


def main():
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--release", type=Path)
    choice.add_argument("--rollback", type=UUID)
    args = parser.parse_args()
    settings = Settings()
    engine = make_engine(settings.database_url)
    try:
        result = (
            rollback_release(engine, str(args.rollback))
            if args.rollback
            else publish_release(engine, args.release, settings)
        )
        print(json.dumps(result, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
