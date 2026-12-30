import os

import requests


def call(token, method, path, **body):
    res = requests.request(
        method,
        os.environ["API_BASE_URL"] + path,
        headers={"Authorization": token},
        json=body or None,
        timeout=15,
    )
    res.raise_for_status()
    return res.json()
