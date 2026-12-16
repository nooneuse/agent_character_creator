# SPDX-License-Identifier: Apache-2.0
"""Coordinate history with normal Studio and CLI operations across processes."""
import os
from contextlib import contextmanager


@contextmanager
def project_access(store, project_id, *, exclusive=False):
    # Regular requests can still run concurrently. A checkpoint needs a quiet
    # project, including time spent in Blender before an asset is registered.
    if not store or not project_id:
        yield
        return
    try:
        root = store.project_dir(project_id)
    except ValueError:
        yield  # let the endpoint report its normal invalid-ID error
        return
    if not root.is_dir():
        yield
        return
    if os.name == "nt":
        import msvcrt
        with (root / ".project.lock").open("a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK if exclusive else msvcrt.LK_RLCK, 1)
            yield
        return
    import fcntl
    fd = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX | fcntl.LOCK_NB) if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)
