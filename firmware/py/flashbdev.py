"""Block device for the root filesystem: the "sys" partition."""
from esp32 import Partition

bdev = Partition.find(Partition.TYPE_DATA, label="sys")
bdev = bdev[0] if bdev else None
