# SPDX-License-Identifier: Apache-2.0
"""Resolve release inputs and verify the model independently of VRM metadata."""
from contextlib import contextmanager
from hashlib import sha256
import json
from zipfile import ZipFile, BadZipFile

from server.project_store import _sha256_file
from server.services import InvalidInput
from server.services.avatar_reduction import BLEND, VRM, inventory
from server.services.vrm_diff import GROUPS, Model


def resolve(root, project, request):
    if "geometry" not in request:
        return root, {"kind": "master"}
    from server.services.rework import release_candidate
    trial = release_candidate(root, project, request["geometry"])
    return root / ".rework" / trial["workspace"] / "files", dict(kind="candidate", **trial)


@contextmanager
def unchanged(root, project, request, source):
    """Run after registration staging, immediately before the transaction swaps files."""
    if source["kind"] == "candidate":
        if resolve(root, project, request)[1] != source:
            raise InvalidInput("导出期间所选候选变化，请重新核对。")
    elif _sha256_file(root / BLEND) != source["files"][BLEND]:
        raise InvalidInput("导出期间母版变化，请重新核对。")
    yield


def verify_model(preview, output, count, report):
    # Only the recorded image substitutions may differ in resolved materials.
    images = {row["source_sha256"]: row["sha256"] for row in report["images"]}

    def compressed(value):
        if isinstance(value, list):
            return [compressed(v) for v in value]
        if isinstance(value, dict):
            return {k: images.get(v, v) if k == "image" and isinstance(v, str) else compressed(v)
                    for k, v in value.items()}
        return value

    before, final = Model(preview.read_bytes()), Model(output.read_bytes())
    parts = inventory(final)
    if inventory(before) != parts or sum(row["triangles"] for row in parts.values()) != count:
        raise InvalidInput("正式 VRM 分件或面数与选稿不符。")
    if before.bindings != final.bindings:
        raise InvalidInput("正式 VRM 蒙皮骨架或逆绑定矩阵与选稿不符。")
    for key, group in before.groups.items():
        expected = compressed(group) if key == "material" else group
        if expected != final.groups[key]:
            raise InvalidInput("正式 VRM 与选稿不符 · " + GROUPS[key])


def verify_release(directory, source, options, files, check, manifest):
    vrm, blend, thumb, _, _, bundle = files
    report = check["texture_compression"]
    if (report["options"] != options or report["after_bytes"] != vrm.stat().st_size
            or manifest["texture_compression"] != report or not check["thumbnail_embedded"]
            or check["geometry"] != source or manifest["geometry"] != source
            or manifest["verification"]["triangles"] != check["triangles"]):
        raise InvalidInput("正式成品的几何来源、缩略图或贴图策略与本次发布不符。")
    if source["kind"] == "candidate":
        if source["actual"] != check["triangles"]:
            raise InvalidInput("成品三角面数与所选候选不符。")
        verify_model(directory / VRM, vrm, source["actual"], report)
    try:
        with ZipFile(bundle) as archive:
            for path in (vrm, blend, thumb):
                digest = sha256()
                with archive.open(path.name) as item:
                    for block in iter(lambda: item.read(1024 * 1024), b""):
                        digest.update(block)
                if digest.hexdigest() != manifest["artifacts"][path.name]["sha256"]:
                    raise InvalidInput("压缩包内文件不一致 · " + path.name)
            # The external manifest also records the checksum of the completed ZIP.
            inside = json.loads(archive.read("release_manifest.json"))
            inside["artifacts"]["bundle.zip"] = manifest["artifacts"]["bundle.zip"]
            if inside != manifest or json.loads(archive.read("release_check.json")) != check:
                raise InvalidInput("压缩包内发布清单或验收报告不一致。")
    except (BadZipFile, KeyError) as exc:
        raise InvalidInput("正式发布包损坏或缺件。") from exc
