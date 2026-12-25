"""Install the programs Kiln uses when they are missing: FFmpeg, and Tesseract and seconv for OCR.

install.cmd and install.sh run this with Kiln's Python environment, so it finds the programs
the same way Kiln does. It asks before installing anything.
"""

import base64
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from kiln.ffmpeg.executables import locate_ffmpeg
from kiln.ocr.tools import (
    SECONV_NAME,
    find_seconv,
    find_tesseract,
    installed_languages,
    locate_ocr_tools,
    tessdata_directory,
    tesseract_language,
    user_seconv_directory,
    user_word_list_directory,
)

SECONV_RELEASE_URL = "https://api.github.com/repos/SubtitleEdit/subtitleedit/releases/latest"
TESSDATA_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/{language}.traineddata"
WORD_LIST_URL = (
    "https://raw.githubusercontent.com/SubtitleEdit/subtitleedit/main/Dictionaries/{name}"
)
SHARED_WORD_LISTS = ("names.xml",)
# Subtitle Edit has a spelling dictionary only for English, which catches a few more mistakes.
SPELLING_DICTIONARIES = {"eng": ("en_US.aff", "en_US.dic")}
_USER_AGENT = "kiln-installer"
_LANGUAGE_CODE = re.compile(r"^[a-z]{3}(_[a-z]+)?$")


@dataclass(frozen=True)
class PackageManager:
    name: str
    install_command: tuple[str, ...]
    ffmpeg: tuple[str, ...]
    tesseract: tuple[str, ...]
    one_package_per_command: bool = False
    needs_root: bool = True
    refresh_command: tuple[str, ...] = ()


PACKAGE_MANAGERS = (
    PackageManager(
        "winget",
        (
            "winget",
            "install",
            "--exact",
            "--accept-source-agreements",
            "--accept-package-agreements",
            "--id",
        ),
        ffmpeg=("Gyan.FFmpeg",),
        tesseract=("UB-Mannheim.TesseractOCR",),
        one_package_per_command=True,
        needs_root=False,
    ),
    PackageManager("brew", ("brew", "install"), ("ffmpeg",), ("tesseract",), needs_root=False),
    PackageManager(
        "apt-get",
        ("apt-get", "install", "-y"),
        ("ffmpeg",),
        ("tesseract-ocr",),
        refresh_command=("apt-get", "update"),
    ),
    PackageManager("dnf", ("dnf", "install", "-y"), ("ffmpeg-free",), ("tesseract",)),
    PackageManager(
        "pacman",
        ("pacman", "-S", "--needed", "--noconfirm"),
        ("ffmpeg",),
        ("tesseract", "tesseract-data-eng"),
    ),
)


def ask(question: str, default_yes: bool = True) -> bool:
    try:
        answer = input(f"{question} {'[Y/n]' if default_yes else '[y/N]'} ").strip().lower()
    except EOFError:
        return False
    return default_yes if not answer else answer.startswith("y")


def find_package_manager() -> PackageManager | None:
    return next((pm for pm in PACKAGE_MANAGERS if shutil.which(pm.name)), None)


def _as_root(command: list[str]) -> list[str]:
    if os.name == "nt" or os.geteuid() == 0:
        return command
    return ["sudo", *command]


def install_packages(manager: PackageManager, packages: tuple[str, ...]) -> bool:
    commands = (
        [[*manager.install_command, package] for package in packages]
        if manager.one_package_per_command
        else [[*manager.install_command, *packages]]
    )
    if manager.refresh_command:
        commands.insert(0, list(manager.refresh_command))
    for command in commands:
        if manager.needs_root:
            command = _as_root(command)
        print("Running:", " ".join(command), flush=True)
        if subprocess.run(command).returncode != 0:
            return False
    return True


def _download(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as file:
        shutil.copyfileobj(response, file)


def seconv_asset_name(system: str, machine: str) -> str | None:
    """The name of the seconv download for this computer in a Subtitle Edit release."""
    systems = {
        "Windows": ("Windows", "zip"),
        "Linux": ("Linux", "tar.gz"),
        "Darwin": ("macOS", "zip"),
    }
    machines = {"amd64": "x64", "x86_64": "x64", "arm64": "ARM64", "aarch64": "ARM64"}
    if system not in systems or machine.lower() not in machines:
        return None
    name, extension = systems[system]
    return f"SeConv-{name}-{machines[machine.lower()]}.{extension}"


def _extract(archive: Path, destination: Path) -> None:
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zip_file:
            zip_file.extractall(destination)
    else:
        with tarfile.open(archive) as tar_file:
            if hasattr(tarfile, "data_filter"):
                tar_file.extractall(destination, filter="data")
            else:
                tar_file.extractall(destination)


def install_seconv() -> bool:
    """Download seconv from Subtitle Edit's latest release into Kiln's per-user folder."""
    asset_name = seconv_asset_name(platform.system(), platform.machine())
    if asset_name is None:
        print(f"seconv has no download for {platform.system()} on {platform.machine()}.")
        return False
    try:
        request = urllib.request.Request(SECONV_RELEASE_URL, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(request, timeout=60) as response:
            release = json.load(response)
        url = next(
            asset["browser_download_url"]
            for asset in release["assets"]
            if asset["name"] == asset_name
        )
        with tempfile.TemporaryDirectory(prefix="kiln-seconv-") as folder:
            archive = Path(folder) / asset_name
            print(f"Downloading {asset_name} from Subtitle Edit {release['tag_name']}...")
            _download(url, archive)
            unpacked = Path(folder) / "unpacked"
            _extract(archive, unpacked)
            seconv = next(unpacked.rglob(SECONV_NAME))
            target = user_seconv_directory()
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(seconv.parent, target)
    except (
        OSError,
        urllib.error.URLError,
        KeyError,
        StopIteration,
        tarfile.TarError,
        zipfile.BadZipFile,
        json.JSONDecodeError,
    ) as exc:
        print(f"Could not install seconv: {exc}")
        return False
    (target / SECONV_NAME).chmod(0o755)
    print(f"Installed seconv in {target}")
    return True


def _powershell_quoted(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def elevated_copy_command(source: Path, destination: Path, verb: str = "RunAs") -> str:
    """A PowerShell command that copies a file in a new PowerShell started with ``verb``."""
    copy = f"Copy-Item -LiteralPath {_powershell_quoted(source)} "
    copy += f"-Destination {_powershell_quoted(destination)}"
    encoded = base64.b64encode(copy.encode("utf-16-le")).decode("ascii")
    verb_argument = f"-Verb {verb} " if verb else ""
    return (
        f"$p = Start-Process powershell {verb_argument}-Wait -PassThru -WindowStyle Hidden "
        f"-ArgumentList '-NoProfile -EncodedCommand {encoded}'; exit $p.ExitCode"
    )


def _copy_as_administrator(source: Path, destination: Path) -> bool:
    if os.name == "nt":
        command = elevated_copy_command(source, destination)
        return subprocess.run(["powershell", "-NoProfile", "-Command", command]).returncode == 0
    return subprocess.run(_as_root(["cp", str(source), str(destination)])).returncode == 0


def install_language(tesseract_path: str, language: str) -> bool:
    """Download Tesseract's data for ``language`` into the folder it reads from."""
    folder = tessdata_directory(tesseract_path)
    if folder is None:
        print("Could not find Tesseract's language folder.")
        return False
    destination = folder / f"{language}.traineddata"
    with tempfile.TemporaryDirectory(prefix="kiln-tessdata-") as temporary:
        download = Path(temporary) / destination.name
        try:
            _download(TESSDATA_URL.format(language=language), download)
        except urllib.error.HTTPError as exc:
            reason = "there is no such language" if exc.code == 404 else str(exc)
            print(f"Could not download {language}: {reason}.")
            return False
        except (OSError, urllib.error.URLError) as exc:
            print(f"Could not download {language}: {exc}")
            return False
        try:
            shutil.copyfile(download, destination)
        except PermissionError:
            print(f"Copying {language} into {folder} needs administrator rights.")
            if not _copy_as_administrator(download, destination):
                print(f"Could not install {language}.")
                return False
    print(f"Installed {language}.")
    return True


def tesseract_languages_from(answer: str) -> list[str]:
    """Tesseract's codes for the languages typed, which may be Matroska codes such as fre."""
    words = answer.lower().replace(",", " ").split()
    if words in (["n"], ["no"]):
        return []
    return [tesseract_language(word) for word in words]


def offer_languages(tesseract_path: str) -> None:
    languages = sorted(installed_languages(tesseract_path))
    print(f"Tesseract reads these languages: {', '.join(languages) or 'none'}.")
    try:
        answer = input(
            "Add languages for subtitles in other languages, as codes such as jpn fra deu spa,\n"
            "or press Enter to skip: "
        )
    except EOFError:
        return
    for language in tesseract_languages_from(answer):
        if language in languages:
            print(f"{language} is already installed.")
        elif not _LANGUAGE_CODE.match(language):
            print(f"{language} is not a Tesseract language code.")
        else:
            install_language(tesseract_path, language)


def word_list_names(language: str) -> list[str]:
    """Subtitle Edit's files that fix OCR mistakes in ``language``, a Tesseract code."""
    return [f"{language}_OCRFixReplaceList.xml", *SPELLING_DICTIONARIES.get(language, ())]


def missing_word_lists(languages: list[str], folder: Path) -> list[str]:
    names = [*SHARED_WORD_LISTS, *(name for lang in languages for name in word_list_names(lang))]
    return [name for name in names if not (folder / name).is_file()]


def install_word_lists(languages: list[str]) -> None:
    """Download the lists, skipping languages Subtitle Edit has none for."""
    folder = user_word_list_directory()
    folder.mkdir(parents=True, exist_ok=True)
    for name in missing_word_lists(languages, folder):
        try:
            _download(WORD_LIST_URL.format(name=name), folder / name)
        except urllib.error.HTTPError as exc:
            (folder / name).unlink(missing_ok=True)
            if exc.code != 404:
                print(f"Could not download {name}: {exc}")
        except (OSError, urllib.error.URLError) as exc:
            (folder / name).unlink(missing_ok=True)
            print(f"Could not download {name}: {exc}")
    print(f"OCR word lists: in {folder}")


def offer_word_lists(tesseract_path: str) -> None:
    languages = sorted(installed_languages(tesseract_path))
    if not missing_word_lists(languages, user_word_list_directory()):
        print("OCR word lists: found.")
        return
    print("OCR word lists: Subtitle Edit's lists fix common OCR mistakes, such as | for I.")
    if ask("Download them for the languages Tesseract reads?"):
        install_word_lists(languages)


def _install_with(manager: PackageManager | None, label: str, packages: tuple[str, ...]) -> None:
    if manager is None:
        print(f"Install {label} with your package manager, then run this installer again.")
    elif not install_packages(manager, packages):
        print(f"Could not install {label}. See the messages above.")


def set_up_ffmpeg(manager: PackageManager | None) -> None:
    if locate_ffmpeg():
        print("FFmpeg: found.")
        return
    print("FFmpeg: not found. Kiln needs it to convert videos.")
    if ask("Install FFmpeg now?"):
        _install_with(manager, "FFmpeg", manager.ffmpeg if manager else ())
        print("FFmpeg: found." if locate_ffmpeg() else "FFmpeg: still not found.")


def set_up_ocr(manager: PackageManager | None) -> None:
    missing = [
        name
        for name, found in (("Tesseract", find_tesseract(find_seconv())), ("seconv", find_seconv()))
        if not found
    ]
    if missing:
        names = " and ".join(missing)
        print(f"OCR: {names} not found. They read DVD and Blu-ray subtitles as text (optional).")
        if not ask(f"Install {names} now?"):
            return
        if "Tesseract" in missing:
            _install_with(manager, "Tesseract", manager.tesseract if manager else ())
        if "seconv" in missing:
            install_seconv()
    if (tools := locate_ocr_tools()) is None:
        print("OCR: still not set up.")
        return
    print("OCR: found seconv and Tesseract.")
    offer_languages(tools.tesseract_path)
    offer_word_lists(tools.tesseract_path)


def main() -> int:
    print()
    print("Checking the programs Kiln uses...")
    manager = find_package_manager()
    set_up_ffmpeg(manager)
    set_up_ocr(manager)
    return 0


if __name__ == "__main__":
    sys.exit(main())
