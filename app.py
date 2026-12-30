import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

try:
    import winreg
except ImportError:
    winreg = None

# Validación amigable si faltan dependencias al correr directo desde VS Code / terminal
try:
    import vdf
    import webview
except ImportError as exc:
    missing_pkg = getattr(exc, "name", str(exc))
    print(f"\n[ERROR] Falta la librería '{missing_pkg}'.")
    print("Instala las dependencias ejecutando:")
    print("    pip install -r requirements.txt")
    print("o simplemente da doble clic en iniciar.bat\n")
    sys.exit(1)

mimetypes.add_type("image/webp", ".webp")

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    RESOURCE_DIR = BASE_DIR

UI_DIR = RESOURCE_DIR / "ui"
COVERS_DIR = BASE_DIR / "covers"
COVERS_CACHE_DIR = BASE_DIR / "covers_cache"
CATEGORIES_FILE = BASE_DIR / "categorias.json"

IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
SKIP_APPIDS = {"228980"}  # Steamworks Common Redistributables
SKIP_PREFIXES = ("proton ", "steam linux runtime")


def _ci_get(d: dict, key: str, default=None):
    # Búsqueda insensible a mayúsculas para claves VDF/ACF variables entre versiones de Steam
    key_l = key.lower()
    for k, v in d.items():
        if str(k).lower() == key_l:
            return v
    return default


def _sanitize_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", name).strip().lower()


def find_steam_path() -> Path | None:
    candidates: list[Path] = []
    if winreg is not None:
        reg_locations = [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ]
        for root, subkey, value_name in reg_locations:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, value_name)
                    if val:
                        candidates.append(Path(val))
            except OSError:
                pass

    candidates.extend([
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"C:\Program Files\Steam"),
    ])

    for path in candidates:
        if path.exists() and (path / "steamapps").is_dir():
            return path.resolve()
    return None


def get_library_folders(steam_path: Path) -> list[Path]:
    folders = {steam_path.resolve()}
    vdf_path = steam_path / "steamapps" / "libraryfolders.vdf"
    if vdf_path.is_file():
        try:
            with open(vdf_path, "r", encoding="utf-8", errors="ignore") as f:
                data = vdf.load(f)
            lib_data = _ci_get(data, "libraryfolders", {})
            if isinstance(lib_data, dict):
                for val in lib_data.values():
                    if isinstance(val, dict):
                        p = _ci_get(val, "path")
                        if p:
                            path_obj = Path(p)
                            if path_obj.is_dir():
                                folders.add(path_obj.resolve())
                    elif isinstance(val, str):
                        path_obj = Path(val)
                        if path_obj.is_dir():
                            folders.add(path_obj.resolve())
        except Exception:
            pass
    return list(folders)


def find_custom_cover(identifiers: list[str]) -> Path | None:
    if not COVERS_DIR.is_dir():
        return None
    for ident in identifiers:
        if not ident:
            continue
        for ext in IMG_EXTS:
            candidate = COVERS_DIR / f"{ident}{ext}"
            if candidate.is_file():
                return candidate
    return None


def find_steam_cover(steam_path: Path, appid: str, name: str) -> Path | None:
    # 1) Portada manual colocada por el usuario en covers/
    custom = find_custom_cover([appid, f"steam_{appid}", _sanitize_name(name)])
    if custom:
        return custom

    cache_dir = steam_path / "appcache" / "librarycache"
    if cache_dir.is_dir():
        # 2) Estructura plana clásica
        flat_patterns = [
            f"{appid}_library_600x900",
            f"{appid}_library_capsule",
            f"{appid}_header",
            f"{appid}_library_hero",
        ]
        for stem in flat_patterns:
            for ext in IMG_EXTS:
                p = cache_dir / f"{stem}{ext}"
                if p.is_file():
                    return p

        # 3) Estructura reciente en subcarpetas por AppID (incluye subcarpetas hash)
        subdir = cache_dir / appid
        if subdir.is_dir():
            ranked: list[tuple[int, Path]] = []
            for p in list(subdir.glob("*")) + list(subdir.glob("*/*")):
                if p.is_file() and p.suffix.lower() in IMG_EXTS:
                    n = p.name.lower()
                    if "600x900" in n:
                        score = 1
                    elif "library_capsule" in n:
                        score = 2
                    elif "capsule" in n and "header" not in n:
                        score = 3
                    elif "header" in n:
                        score = 4
                    elif "hero" in n and "blur" not in n:
                        score = 5
                    else:
                        continue
                    ranked.append((score, p))
            if ranked:
                ranked.sort(key=lambda item: item[0])
                return ranked[0][1]

    # 4) Respaldo previamente descargado en covers_cache/
    cached_local = COVERS_CACHE_DIR / f"{appid}.jpg"
    if cached_local.is_file() and cached_local.stat().st_size > 1000:
        return cached_local

    return None


def try_download_steam_cover(appid: str) -> Path | None:
    COVERS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    target = COVERS_CACHE_DIR / f"{appid}.jpg"
    urls = [
        f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/library_600x900.jpg",
        f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if resp.status == 200:
                    data = resp.read()
                    if len(data) > 1000:
                        target.write_bytes(data)
                        return target
        except Exception:
            continue
    return None


def find_nonsteam_cover(grid_dir: Path | None, u32: int, name: str) -> Path | None:
    custom = find_custom_cover([str(u32), f"nonsteam_{u32}", _sanitize_name(name)])
    if custom:
        return custom

    if grid_dir and grid_dir.is_dir():
        stems = [f"{u32}p", str(u32), f"{u32}_hero"]
        for stem in stems:
            for ext in IMG_EXTS:
                p = grid_dir / f"{stem}{ext}"
                if p.is_file():
                    return p
    return None


def scan_steam_games(steam_path: Path) -> dict[str, dict]:
    games: dict[str, dict] = {}

    # Juegos oficiales de Steam en todos los discos registrados
    for lib in get_library_folders(steam_path):
        steamapps = lib / "steamapps"
        if not steamapps.is_dir():
            continue
        for acf in steamapps.glob("appmanifest_*.acf"):
            try:
                with open(acf, "r", encoding="utf-8", errors="ignore") as f:
                    data = vdf.load(f)
                app_state = _ci_get(data, "AppState", {})
                if not isinstance(app_state, dict):
                    continue
                appid = str(_ci_get(app_state, "appid", "")).strip()
                name = str(_ci_get(app_state, "name", "")).strip()
                if not appid or not name or appid in SKIP_APPIDS:
                    continue
                if name.lower().startswith(SKIP_PREFIXES):
                    continue

                gid = f"steam_{appid}"
                cover_path = find_steam_cover(steam_path, appid, name)
                games[gid] = {
                    "id": gid,
                    "appid": appid,
                    "name": name,
                    "source": "steam",
                    "launch_uri": f"steam://rungameid/{appid}",
                    "cover_path": str(cover_path) if cover_path else None,
                    "exe": None,
                    "launch_options": None,
                    "start_dir": None,
                }
            except Exception:
                continue

    # Juegos NO-Steam agregados manualmente (shortcuts.vdf binario)
    userdata_dir = steam_path / "userdata"
    if userdata_dir.is_dir():
        shortcut_files = []
        for user_dir in userdata_dir.iterdir():
            if user_dir.is_dir() and user_dir.name.isdigit():
                sc = user_dir / "config" / "shortcuts.vdf"
                if sc.is_file():
                    shortcut_files.append((sc.stat().st_mtime, sc, user_dir / "config" / "grid"))
        shortcut_files.sort(key=lambda x: x[0], reverse=True)

        for _, sc_path, grid_dir in shortcut_files:
            try:
                with open(sc_path, "rb") as f:
                    data = vdf.binary_load(f)
                shortcuts = _ci_get(data, "shortcuts", {})
                if not isinstance(shortcuts, dict):
                    continue
                for entry in shortcuts.values():
                    if not isinstance(entry, dict):
                        continue
                    name = str(_ci_get(entry, "AppName", "") or "").strip()
                    exe = str(_ci_get(entry, "Exe", "") or "").strip()
                    if not name:
                        continue

                    raw_appid = _ci_get(entry, "appid", None)
                    if raw_appid is not None:
                        u32 = int(raw_appid) & 0xFFFFFFFF  # Convierte int32 con signo a uint32
                    else:
                        u32 = (zlib.crc32((exe + name).encode("utf-8")) | 0x80000000) & 0xFFFFFFFF

                    gid = f"nonsteam_{u32}"
                    if gid in games:
                        continue

                    # Formato de 64 bits requerido por steam://rungameid para conservar Steam Input
                    gameid_64 = (u32 << 32) | 0x02000000
                    cover_path = find_nonsteam_cover(grid_dir, u32, name)

                    games[gid] = {
                        "id": gid,
                        "appid": str(u32),
                        "name": name,
                        "source": "nonsteam",
                        "launch_uri": f"steam://rungameid/{gameid_64}",
                        "cover_path": str(cover_path) if cover_path else None,
                        "exe": exe,
                        "launch_options": str(_ci_get(entry, "LaunchOptions", "") or "").strip(),
                        "start_dir": str(_ci_get(entry, "StartDir", "") or "").strip(),
                    }
            except Exception:
                continue

    return games


class AppState:
    def __init__(self):
        COVERS_DIR.mkdir(parents=True, exist_ok=True)
        self.steam_path = find_steam_path()
        self.lock = threading.Lock()
        self.games: dict[str, dict] = {}
        self.failed_downloads: set[str] = set()
        self.categories: dict[str, str] = self._load_categories()
        self.refresh()

    def _load_categories(self) -> dict[str, str]:
        if CATEGORIES_FILE.is_file():
            try:
                data = json.loads(CATEGORIES_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items()}
            except Exception:
                pass
        return {}

    def _save_categories(self):
        # Escritura atómica para evitar corrupción si el proceso se cierra justo al guardar
        tmp = CATEGORIES_FILE.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self.categories, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, CATEGORIES_FILE)

    def refresh(self):
        if not self.steam_path:
            self.steam_path = find_steam_path()
        scanned = scan_steam_games(self.steam_path) if self.steam_path else {}
        with self.lock:
            self.games = scanned
            self.failed_downloads.clear()

    def set_category(self, game_id: str, category: str | None) -> dict[str, str]:
        with self.lock:
            if not category or category == "none":
                self.categories.pop(game_id, None)
            elif category in ("historia", "sin_historia", "ignorar"):
                self.categories[game_id] = category
            self._save_categories()
            return dict(self.categories)

    def public_payload(self) -> dict:
        with self.lock:
            items = []
            for g in sorted(self.games.values(), key=lambda x: x["name"].lower()):
                items.append({
                    "id": g["id"],
                    "appid": g["appid"],
                    "name": g["name"],
                    "source": g["source"],
                    "has_local_cover": bool(g["cover_path"]),
                })
            return {
                "games": items,
                "categories": dict(self.categories),
                "steam_found": self.steam_path is not None,
                "steam_path": str(self.steam_path) if self.steam_path else "",
            }

    def resolve_cover_bytes(self, game_id: str) -> tuple[bytes, str] | None:
        with self.lock:
            game = self.games.get(game_id)
            already_failed = game_id in self.failed_downloads
        if not game:
            return None

        path_str = game.get("cover_path")
        path = Path(path_str) if path_str else None

        # Si es juego oficial sin portada en caché local, intenta bajarla una vez por sesión
        if (not path or not path.is_file()) and game["source"] == "steam" and not already_failed:
            downloaded = try_download_steam_cover(game["appid"])
            if downloaded:
                path = downloaded
                with self.lock:
                    if game_id in self.games:
                        self.games[game_id]["cover_path"] = str(downloaded)
            else:
                with self.lock:
                    self.failed_downloads.add(game_id)

        if not path or not path.is_file():
            return None

        try:
            mime, _ = mimetypes.guess_type(str(path))
            return path.read_bytes(), (mime or "image/jpeg")
        except OSError:
            return None


def make_handler(state: AppState):
    class LocalHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            parsed = urlparse(self.path)
            route = parsed.path

            if route == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return

            if route in ("/", "/index.html"):
                index_file = UI_DIR / "index.html"
                if not index_file.is_file():
                    self.send_error(404, "ui/index.html no encontrado")
                    return
                body = index_file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if route.startswith("/cover/"):
                game_id = unquote(route[len("/cover/"):])
                result = state.resolve_cover_bytes(game_id)
                if not result:
                    self.send_response(404)
                    self.end_headers()
                    return
                data, mime = result
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "max-age=600")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self.send_error(404)

    return LocalHandler


class Api:
    # Atributos internos con prefijo "_" para que pywebview no intente serializarlos a JS
    def __init__(self, state: AppState, window_ref: dict):
        self._state = state
        self._window_ref = window_ref

    def get_data(self):
        return self._state.public_payload()

    def refresh(self):
        self._state.refresh()
        return self._state.public_payload()

    def set_category(self, game_id: str, category: str):
        cats = self._state.set_category(str(game_id), str(category))
        return {"ok": True, "categories": cats}

    def open_covers_folder(self):
        COVERS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(COVERS_DIR))
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def launch_game(self, game_id: str, close_after: bool = False):
        with self._state.lock:
            game = self._state.games.get(str(game_id))
        if not game:
            return {"ok": False, "error": "Juego no encontrado."}

        try:
            os.startfile(game["launch_uri"])
        except Exception as primary_err:
            # Plan B para juegos no-Steam si el protocolo steam:// llegara a fallar
            exe = (game.get("exe") or "").strip().strip('"')
            if exe and Path(exe).is_file():
                try:
                    cwd = (game.get("start_dir") or "").strip().strip('"')
                    opts = game.get("launch_options") or ""
                    cmd = f'"{exe}" {opts}'.strip()
                    subprocess.Popen(
                        cmd,
                        cwd=cwd if cwd and Path(cwd).is_dir() else None,
                        shell=True,
                    )
                except Exception as fallback_err:
                    return {"ok": False, "error": f"{primary_err} / {fallback_err}"}
            else:
                return {"ok": False, "error": str(primary_err)}

        if close_after and self._window_ref.get("window") is not None:
            def _close():
                try:
                    self._window_ref["window"].destroy()
                except Exception:
                    pass
            threading.Timer(0.35, _close).start()

        return {"ok": True}


def main():
    state = AppState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    window_ref: dict = {"window": None}
    api = Api(state, window_ref)

    window = webview.create_window(
        title="ROULETTE // STEAM",
        url=f"http://127.0.0.1:{port}/",
        js_api=api,
        width=1240,
        height=760,
        min_size=(960, 620),
        background_color="#06070c",
    )
    window_ref["window"] = window
    webview.start(debug=False)


if __name__ == "__main__":
    main()
