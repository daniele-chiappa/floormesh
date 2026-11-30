from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from floormesh.settings import Settings
from floormesh.storage.assets import (
    AssetNotFoundError,
    AssetStorage,
    FilesystemAssetStorage,
    S3AssetStorage,
    create_asset_storage,
    validate_key,
)
from tests.conftest import throwaway_bucket


@pytest.fixture(params=["filesystem", "s3"])
async def storage(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[AssetStorage]:
    """The same behaviour is expected from every backend."""
    if request.param == "filesystem":
        filesystem = FilesystemAssetStorage(tmp_path / "assets")
        await filesystem.open()
        yield filesystem
        await filesystem.close()
    else:
        async with throwaway_bucket() as s3:
            yield s3


async def test_put_get_and_overwrite(storage: AssetStorage) -> None:
    await storage.put("maps/demo/v1/a1.dxf", b"0\nSECTION\n", "application/dxf")
    await storage.put("maps/demo/v1/a1.dxf", bytes(range(256)))

    assert await storage.get("maps/demo/v1/a1.dxf") == bytes(range(256))
    assert await storage.exists("maps/demo/v1/a1.dxf")


async def test_missing_assets(storage: AssetStorage) -> None:
    with pytest.raises(AssetNotFoundError):
        await storage.get("maps/nope.svg")
    assert not await storage.exists("maps/nope.svg")
    await storage.delete("maps/nope.svg")  # deleting what is not there is fine


async def test_delete_and_list_by_prefix(storage: AssetStorage) -> None:
    for key in ("maps/a/v1/x.svg", "maps/a/v2/x.svg", "maps/b/v1/y.svg", "widgets/agv/icon.svg"):
        await storage.put(key, b"<svg/>")

    await storage.delete("maps/a/v1/x.svg")

    assert await storage.keys("maps/a/") == ["maps/a/v2/x.svg"]
    assert await storage.keys() == ["maps/a/v2/x.svg", "maps/b/v1/y.svg", "widgets/agv/icon.svg"]


@pytest.mark.parametrize(
    "key", ["", "/etc/passwd", "../secret", "maps/../x", "a//b", "a/./b", "x y"]
)
def test_unsafe_keys_are_rejected(key: str) -> None:
    with pytest.raises(ValueError, match="asset key"):
        validate_key(key)


async def test_filesystem_writes_leave_no_temporary_files(tmp_path: Path) -> None:
    storage = FilesystemAssetStorage(tmp_path)
    await storage.put("maps/a.svg", b"<svg/>")

    assert [p.name for p in (tmp_path / "maps").iterdir()] == ["a.svg"]
    assert await FilesystemAssetStorage(tmp_path / "missing").keys() == []


def test_settings_select_the_backend(tmp_path: Path) -> None:
    filesystem = create_asset_storage(Settings(assets_backend="filesystem", assets_path=tmp_path))
    s3 = create_asset_storage(
        Settings(assets_backend="s3", s3_endpoint="http://rustfs:9000", s3_bucket="b")
    )

    assert isinstance(filesystem, FilesystemAssetStorage)
    assert filesystem.root == tmp_path
    assert isinstance(s3, S3AssetStorage)
    assert s3.bucket == "b"


async def test_s3_client_must_be_opened() -> None:
    with pytest.raises(RuntimeError, match="not open"):
        await S3AssetStorage(bucket="b").get("x")
