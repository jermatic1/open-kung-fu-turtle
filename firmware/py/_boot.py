"""Mount littlefs at "/"; format the partition if it holds no valid filesystem. Never blocks."""
import gc
import vfs
from flashbdev import bdev

if bdev:
    try:
        vfs.mount(bdev, "/")
    except OSError:
        print("No valid filesystem on 'sys' partition; formatting as littlefs2")
        try:
            vfs.VfsLfs2.mkfs(bdev)
            vfs.mount(bdev, "/")
        except OSError as e:
            print("Filesystem setup failed:", e)

gc.collect()
