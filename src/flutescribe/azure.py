"""Shared by the optional Azure adapters. Nothing here is needed to run the project locally."""

import os
from urllib.parse import urlparse


def azure_endpoint(variable: str) -> str:
    """The service address from the environment. Only an https Azure address is accepted."""
    url = os.environ[variable].rstrip("/")
    parts = urlparse(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(
        ".cognitiveservices.azure.com"
    ):
        raise ValueError(f"{variable} must look like https://<name>.cognitiveservices.azure.com")
    return url
