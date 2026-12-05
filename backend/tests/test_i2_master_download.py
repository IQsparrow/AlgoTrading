import pytest

from app.fno import master_files
from app.fno.master_files import download as real_download


def test_contract_download_refuses_redirect_to_http(monkeypatch):
    import httpx

    class Redirect(httpx.Response):
        pass

    response = httpx.Response(
        302,
        headers={"location": "http://files.example.com/master.csv"},
    )
    seen = []

    class Stream:
        def __init__(self, *args, **kwargs):
            seen.append((args, kwargs))

        def __enter__(self):
            return response

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(master_files.httpx, "stream", lambda *a, **k: Stream(*a, **k))
    with pytest.raises(master_files.DownloadFailed, match="redirected away"):
        real_download("https://files.example.com/start")
