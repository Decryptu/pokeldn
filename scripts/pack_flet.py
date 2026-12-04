#!/usr/bin/env python3
"""Run Flet's packer while preserving the macOS viewer's file-picker permissions."""
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def viewer_entitlements() -> bytes:
    """The entitlements of the viewer FLET_VIEW_PATH names, before Flet re-signs a copy without them."""
    app, = Path(os.environ["FLET_VIEW_PATH"]).glob("*.app")
    result = subprocess.run(["codesign", "--display", "--entitlements", "-", "--xml", str(app)],
                            capture_output=True, check=True)
    if not plistlib.loads(result.stdout or plistlib.dumps({})).get("com.apple.security.files.user-selected.read-write"):
        raise SystemExit("The Flet macOS viewer lacks its file-picker entitlement.")
    return result.stdout


def sign_app_bundle(app_path: str) -> None:
    # Flet 1.1.4 macos_utils.sign_app_bundle re-signs without entitlements; the file picker
    # requires user-selected.read-write (docs/gui.md).
    # Flet's update_flet_view_icon leaves only our .icns; the window's Dock icon reads the catalog first.
    car = os.environ.get("POKELDN_ICON_CAR")
    if car:
        shutil.copy2(car, Path(app_path) / "Contents/Resources/Assets.car")
        info_path = Path(app_path) / "Contents/Info.plist"
        info_path.write_bytes(plistlib.dumps({**plistlib.loads(info_path.read_bytes()), "CFBundleIconName": "AppIcon"}))
    with tempfile.TemporaryDirectory(prefix="pokeldn-sign-") as folder:
        path = Path(folder) / "entitlements.plist"
        path.write_bytes(ENTITLEMENTS)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", "--entitlements", str(path), app_path],
                       check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app_path], check=True)


def write_client_archive(src_dir: str, arcname: str, archive_path: str) -> None:
    # xz under Flet's .tar.gz name, 30 percent smaller than gzip; gui/flet_client.py lets Flet open it.
    from flet_cli.__pyinstaller.utils import normalize_tar_entry
    with tarfile.open(archive_path, "w:xz") as archive:
        archive.add(src_dir, arcname=arcname, filter=normalize_tar_entry)


if __name__ == "__main__":
    if sys.platform == "darwin":
        from flet_cli.__pyinstaller import macos_utils, utils
        ENTITLEMENTS = viewer_entitlements()
        macos_utils.sign_app_bundle = sign_app_bundle
        utils.write_client_archive = write_client_archive
    from flet_cli.cli import main
    main()
