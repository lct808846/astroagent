"""v78 图像存储后端。

三种模式，由 ASTROAGENT_IMAGE_STORE 选择：
  local    —— 存本机，路径规则与 catalog_store 一致（摘要前两位分目录）
  s3       —— MinIO / S3，将来 TB 级主力（需安装 boto3）
  external —— 只登记不搬运：文件留在 NAS 或远程 URL，入库不复制，不占本机磁盘

元数据表结构三种模式完全相同，切换时不需要迁移数据。
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Iterator

DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")

DEFAULT_MAX_BYTES = 2 * 1024 * 1024 * 1024   # 单文件 2 GiB
DEFAULT_QUOTA_BYTES = 200 * 1024 * 1024      # local 模式总配额，演示期 200 MiB
CHUNK = 1024 * 1024


class BlobError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class BlobRef:
    """一条图像文件的位置记录，三种模式共用。"""
    mode: str          # local | s3 | external
    locator: str       # local: 摘要；s3: key；external: 原始路径或 URL
    size: int
    sha256: str = ""   # external 模式允许为空（未校验）


class BlobStore:
    def put(self, src: BinaryIO, digest: str, size: int) -> BlobRef: ...
    def open(self, ref: BlobRef) -> BinaryIO: ...
    def read(self, ref: BlobRef) -> bytes: ...
    def delete(self, ref: BlobRef) -> None: ...
    def usage(self) -> int: ...


class LocalBlobStore(BlobStore):
    """本机存储。路径规则与 catalog_store.put_original 保持一致。"""

    def __init__(self, root: Path, quota: int | None = None) -> None:
        self.root = Path(root)
        self.quota = DEFAULT_QUOTA_BYTES if quota is None else quota

    def _path(self, digest: str) -> Path:
        if not DIGEST_RE.match(digest):
            raise BlobError("blob_digest_invalid", "文件摘要格式不正确。")
        return self.root / digest[:2] / digest

    def usage(self) -> int:
        total = 0
        if self.root.exists():
            for p in self.root.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
        return total

    def put(self, src: BinaryIO, digest: str, size: int) -> BlobRef:
        target = self._path(digest)
        if target.exists() and target.stat().st_size == size:
            return BlobRef("local", digest, size, digest)
        if self.quota > 0 and self.usage() + size > self.quota:
            raise BlobError(
                "blob_quota_exceeded",
                f"本机图像存储已达配额（{self.quota // (1024 * 1024)} MiB）。"
                "请改用对象存储或登记模式，或调整 ASTROAGENT_IMAGE_QUOTA_BYTES。",
            )
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as fh:
            tmp = Path(fh.name)
            try:
                while True:
                    chunk = src.read(CHUNK)
                    if not chunk:
                        break
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            except BaseException:
                fh.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        return BlobRef("local", digest, size, digest)

    def open(self, ref: BlobRef) -> BinaryIO:
        try:
            return self._path(ref.locator).open("rb")
        except OSError as exc:
            raise BlobError("blob_unavailable", "暂时无法读取图像文件。") from exc

    def read(self, ref: BlobRef) -> bytes:
        with self.open(ref) as fh:
            return fh.read()

    def delete(self, ref: BlobRef) -> None:
        self._path(ref.locator).unlink(missing_ok=True)


class ExternalBlobStore(BlobStore):
    """登记模式：文件留在原处，系统不复制、不删除。

    TB 级数据的主要承载方式。locator 为允许的根目录下的绝对路径。
    """

    def __init__(self, allowed_roots: list[Path]) -> None:
        self.allowed_roots = [Path(p).resolve() for p in allowed_roots if str(p).strip()]

    def _check(self, locator: str) -> Path:
        p = Path(locator).resolve()
        if not self.allowed_roots:
            raise BlobError("blob_external_disabled",
                            "未配置允许的外部目录（ASTROAGENT_IMAGE_EXTERNAL_ROOTS）。")
        if not any(p == r or r in p.parents for r in self.allowed_roots):
            raise BlobError("blob_external_forbidden", "该路径不在允许的外部目录范围内。")
        return p

    def put(self, src: BinaryIO, digest: str, size: int) -> BlobRef:
        raise BlobError("blob_external_readonly", "登记模式不接受上传，请改为登记已有文件路径。")

    def register(self, locator: str, sha256: str = "") -> BlobRef:
        p = self._check(locator)
        if not p.is_file():
            raise BlobError("blob_not_found", "指定的外部文件不存在。")
        return BlobRef("external", str(p), p.stat().st_size, sha256)

    def open(self, ref: BlobRef) -> BinaryIO:
        try:
            return self._check(ref.locator).open("rb")
        except BlobError:
            raise
        except OSError as exc:
            raise BlobError("blob_unavailable", "暂时无法读取外部图像文件。") from exc

    def read(self, ref: BlobRef) -> bytes:
        with self.open(ref) as fh:
            return fh.read()

    def delete(self, ref: BlobRef) -> None:
        return  # 登记模式不删除原始文件

    def usage(self) -> int:
        return 0  # 不占本机空间


class S3BlobStore(BlobStore):
    """MinIO / S3。延迟导入 boto3，未安装时给出明确提示。"""

    def __init__(self, bucket: str, prefix: str = "images/", **kw) -> None:
        try:
            import boto3  # noqa: F401
        except ImportError as exc:
            raise BlobError("blob_s3_unavailable",
                            "未安装 boto3，无法使用对象存储模式。") from exc
        import boto3
        self.bucket, self.prefix = bucket, prefix
        self.client = boto3.client("s3", **kw)

    def _key(self, digest: str) -> str:
        if not DIGEST_RE.match(digest):
            raise BlobError("blob_digest_invalid", "文件摘要格式不正确。")
        return f"{self.prefix}{digest[:2]}/{digest}"

    def put(self, src: BinaryIO, digest: str, size: int) -> BlobRef:
        key = self._key(digest)
        self.client.upload_fileobj(src, self.bucket, key)
        return BlobRef("s3", key, size, digest)

    def open(self, ref: BlobRef) -> BinaryIO:
        import io
        buf = io.BytesIO()
        self.client.download_fileobj(self.bucket, ref.locator, buf)
        buf.seek(0)
        return buf

    def read(self, ref: BlobRef) -> bytes:
        with self.open(ref) as fh:
            return fh.read()

    def delete(self, ref: BlobRef) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=ref.locator)

    def usage(self) -> int:
        return 0


def build_store(data_dir: str | Path | None = None) -> BlobStore:
    """按环境变量选择存储后端。默认 local。"""
    mode = (os.environ.get("ASTROAGENT_IMAGE_STORE") or "local").strip().lower()
    if mode == "s3":
        bucket = os.environ.get("ASTROAGENT_IMAGE_S3_BUCKET", "")
        if not bucket:
            raise BlobError("blob_s3_unconfigured", "未设置 ASTROAGENT_IMAGE_S3_BUCKET。")
        kw = {}
        ep = os.environ.get("ASTROAGENT_IMAGE_S3_ENDPOINT", "")
        if ep:
            kw["endpoint_url"] = ep
        return S3BlobStore(bucket, os.environ.get("ASTROAGENT_IMAGE_S3_PREFIX", "images/"), **kw)
    if mode == "external":
        roots = [p for p in os.environ.get("ASTROAGENT_IMAGE_EXTERNAL_ROOTS", "").split(":") if p]
        return ExternalBlobStore([Path(p) for p in roots])
    base = Path(data_dir or os.environ.get("ASTROAGENT_DATA_DIR") or ".astroagent")
    root = Path(os.environ.get("ASTROAGENT_IMAGE_DIR") or (base / "images"))
    return LocalBlobStore(root, _env_int("ASTROAGENT_IMAGE_QUOTA_BYTES", DEFAULT_QUOTA_BYTES))


def max_upload_bytes() -> int:
    return _env_int("ASTROAGENT_IMAGE_MAX_BYTES", DEFAULT_MAX_BYTES)


def disk_free(path: str | Path) -> int:
    try:
        return shutil.disk_usage(str(path)).free
    except OSError:
        return 0
