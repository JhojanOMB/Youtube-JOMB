# updater.py
import webbrowser
import requests
from consts import GITHUB_REPO
from utils import is_newer_version


def get_github_latest_release(repo=GITHUB_REPO, token=None, timeout=10):
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Youtube-JOMB-Updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
        if response.status_code == 200:
            return response.json()
    except requests.RequestException:
        return None
    return None


def check_updates(local_version, repo=GITHUB_REPO, token=None, timeout=10):
    """Devuelve un dict de estado sin tocar widgets de Qt."""
    release = get_github_latest_release(repo=repo, token=token, timeout=timeout)
    if not release:
        return {
            "status": "error",
            "message": "No se pudo revisar actualizaciones. Revisa tu conexión e inténtalo más tarde.",
        }

    tag_name = release.get("tag_name") or release.get("name") or ""
    remote_version = tag_name.lstrip("vV").strip() or "0.0.0"
    release_url = release.get("html_url") or f"https://github.com/{repo}/releases"

    if is_newer_version(remote_version, local_version):
        return {
            "status": "update_available",
            "current": local_version,
            "latest": remote_version,
            "url": release_url,
            "message": f"Actualización disponible: {remote_version}",
        }

    return {
        "status": "up_to_date",
        "current": local_version,
        "latest": remote_version,
        "url": release_url,
        "message": f"Versión actual: {local_version}",
    }


def open_release_page(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass
