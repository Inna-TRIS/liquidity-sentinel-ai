"""Convenient local dashboard launcher."""

import argparse
import getpass
import os

from app.config import Settings
from app.ui.server import main as server_main


def main():
    parser = argparse.ArgumentParser(
        description="Liquidity Sentinel AI launcher"
    )

    parser.add_argument(
        "--enable-ai",
        action="store_true",
        help="Enable OpenRouter AI analysis",
    )

    args = parser.parse_args()

    try:
        settings = Settings.from_env()

        if not settings.coingecko_api_key:
            key = getpass.getpass(
                "Enter CoinGecko API key: "
            ).strip()

            if not key:
                print("CoinGecko API key required.")
                return 2

            os.environ["COINGECKO_API_KEY"] = key

        if args.enable_ai and not settings.openrouter_api_key:
            key = getpass.getpass(
                "Enter OpenRouter API key: "
            ).strip()

            if not key:
                print("OpenRouter API key required.")
                return 2

            os.environ["OPENROUTER_API_KEY"] = key

    except (KeyboardInterrupt, EOFError):
        print("\nLaunch cancelled.")
        return 2

    except Exception:
        print("Unable to load application settings.")
        return 2

    return server_main()


if __name__ == "__main__":
    raise SystemExit(main())
