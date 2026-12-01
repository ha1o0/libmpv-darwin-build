#!/usr/bin/env python3
"""Pass the runner's existing proxy to the Node release action only."""

import os
from pathlib import Path
from urllib.request import getproxies


def proxy_outputs(proxies):
    # getproxies prefers explicit process settings, then the macOS system proxy.
    # No machine-specific proxy address is added to the build configuration.
    outputs = {name: proxies[key] for key, name in (
        ("http", "http_proxy"), ("https", "https_proxy"), ("no", "no_proxy")
    ) if proxies.get(key)}
    if any("\n" in value or "\r" in value for value in outputs.values()):
        raise ValueError("Proxy settings must be single-line values")
    return "".join(f"{name}={value}\n" for name, value in outputs.items())


if __name__ == "__main__":
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(proxy_outputs(getproxies()))
