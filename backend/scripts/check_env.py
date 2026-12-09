"""Report which settings are present, without ever printing their values.

    python scripts/check_env.py            # everything
    python scripts/check_env.py --for collect analyze
"""

import _bootstrap  # noqa: F401

import argparse
import sys

from settings import settings

REQUIRED = {
    "collect": ["youtube_api_key", "apify_token", "author_hash_salt"],
    "analyze": [
        "anthropic_api_key", "extract_model",
        "price_in_per_mtok_sonnet", "price_out_per_mtok_sonnet",
        "price_cache_read_per_mtok_sonnet", "price_cache_write_per_mtok_sonnet",
        "price_in_per_mtok_haiku", "price_out_per_mtok_haiku",
        "price_cache_read_per_mtok_haiku", "price_cache_write_per_mtok_haiku",
    ],
    "chat": ["anthropic_api_key", "chat_model"],
}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--for", dest="groups", nargs="*", choices=sorted(REQUIRED), default=sorted(REQUIRED))
    args = parser.parse_args()

    exit_code = 0
    for group in args.groups:
        missing = settings.missing(*REQUIRED[group])
        if missing:
            exit_code = 1
            print(f"[{group}] MISSING: {', '.join(missing)}")
        else:
            print(f"[{group}] ok ({len(REQUIRED[group])} settings present)")
    print(f"db_path={settings.db_path} demo_mode={settings.demo_mode}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
