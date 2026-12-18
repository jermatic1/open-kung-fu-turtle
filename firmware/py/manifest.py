"""Freeze robot/, boot.py and main.py.

Set TURTLE_PY_DIR if __file__ is unavailable.
"""
import os

# Same as the port's boards/manifest.py, except the port's _boot.py, flashbdev.py
# and inisetup.py are replaced by py/_boot.py and py/flashbdev.py (filesystem on "sys").
freeze("$(PORT_DIR)/modules", ("apa106.py", "espnow.py", "machine.py"))
include("$(MPY_DIR)/extmod/asyncio")
require("bundle-networking")
require("aioespnow")
require("dht")
require("ds18x20")
require("neopixel")
require("onewire")
require("umqtt.robust")
require("umqtt.simple")
require("upysh")

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    HERE = os.environ["TURTLE_PY_DIR"]

package("robot", base_path=HERE)

module("_boot.py", base_path=HERE)
module("flashbdev.py", base_path=HERE)
module("boot.py", base_path=HERE)
module("main.py", base_path=HERE)
