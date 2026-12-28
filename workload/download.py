"""Получение и проверка файлов вызовов."""

import fnmatch
import logging
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import requests

from .load import Dataset, check_schema

URL = (
    "https://github.com/Azure/AzurePublicDataset/releases/download/dataset-functions-2019/"
    "azurefunctions_dataset2019_azurefunctions-dataset2019.tar.xz"
)
PREFIX = "invocations_per_function_md.anon.d"
logger = logging.getLogger(__name__)


def fetch(directory: Path, yes: bool) -> Path | None:
    try:
        with requests.head(URL, allow_redirects=True, timeout=30) as response:
            response.raise_for_status()
            size = response.headers.get("Content-Length")
        print(f"Размер архива: {size + ' байт' if size else 'сервер не сообщил'}", flush=True)
        if not yes and input("Скачать архив? [да/N] ").strip().lower() not in {"да", "y", "yes"}:
            return None
        directory.mkdir(parents=True, exist_ok=True)
        dest = directory / URL.split("/")[-1]
        with TemporaryDirectory(dir=directory) as tmp:
            part = Path(tmp) / dest.name
            with requests.get(URL, stream=True, timeout=120) as response, part.open("wb") as out:
                response.raise_for_status()
                for block in response.iter_content(1024 * 1024):
                    out.write(block)
            if size and part.stat().st_size != int(size):
                raise ValueError("Размер архива отличается от ответа HEAD")
            part.replace(dest)
        return dest
    except requests.RequestException as exc:
        raise ValueError(
            f"Сбой загрузки ({type(exc).__name__}). Скачайте {URL} вручную в {directory} "
            "и укажите --archive ПУТЬ"
        ) from exc


def unpack(archive: Path, dataset: Dataset) -> list[Path]:
    directory = dataset.raw_dir
    directory.mkdir(parents=True, exist_ok=True)
    names = [f"{PREFIX}{day:02d}.csv" for day in range(1, dataset.days + 1)]
    found = set()
    with TemporaryDirectory(dir=directory) as tmp:
        with tarfile.open(archive, "r|xz", bufsize=1024 * 1024) as tar:
            for member in tar:
                name = Path(member.name).name
                if not fnmatch.fnmatchcase(name, PREFIX + "*.csv"):
                    continue
                logger.info("В архиве: %s", member.name)
                if name not in names or not member.isfile():
                    raise ValueError(f"Неожиданный файл суток: {member.name}")
                if name in found:
                    raise ValueError(f"Повтор файла суток: {name}")
                path = Path(tmp) / name
                with tar.extractfile(member) as source, path.open("wb") as out:
                    shutil.copyfileobj(source, out, length=1024 * 1024)
                check_schema(path, dataset)
                found.add(name)
        if len(found) != dataset.days:
            missing = ", ".join(sorted(set(names) - found))
            raise ValueError(
                f"Ожидалось {dataset.days} файлов, найдено {len(found)}. Нет: {missing}"
            )
        for name in names:
            (Path(tmp) / name).replace(directory / name)
    return [directory / name for name in names]
