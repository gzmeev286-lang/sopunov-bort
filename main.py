"""Compatibility entrypoint: run the full Gift Garant bot from bot.py."""
import runpy

if __name__ == "__main__":
    runpy.run_module("bot", run_name="__main__")
