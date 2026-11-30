"""Request bodies that may be JSON or YAML, and raw uploads, with size limits."""

import json
from typing import Any, Final

import yaml
from fastapi import HTTPException, Request, status

from floormesh.yamlio import load_yaml

MAX_DOCUMENT_BYTES: Final = 1024 * 1024


async def read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"body larger than {limit} bytes")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, f"body larger than {limit} bytes"
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def read_document(request: Request) -> Any:
    """A JSON body, or YAML when the content type says so (`application/yaml`, `text/yaml`)."""
    raw = await read_body(request, MAX_DOCUMENT_BYTES)
    content_type = request.headers.get("content-type", "")
    try:
        if "yaml" in content_type:
            return load_yaml(raw.decode("utf-8"))
        return json.loads(raw)
    except (ValueError, yaml.YAMLError) as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"unreadable document: {error}"
        ) from None
