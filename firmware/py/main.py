"""Check the battery, start voice commands and the web app, then companion mode (unless disabled in its settings)."""
import robot

print("Open Kung Fu Turtle firmware", robot.version())

# First: an empty battery powers the robot straight back off.
try:
    from robot import power

    power.start()
    print("battery:", power.state())
    if power.woke_by_touch():
        from robot import buzzer

        buzzer.music("c5:2 e5:2 g5:4")
except Exception as e:
    print("battery watch failed:", e)

# Next, so the speech models are allocated before the Python heap grows.
try:
    from robot import voice

    voice.start()
    print("voice:", voice.status()["error"] or "listening")
except Exception as e:
    print("voice failed:", e)

try:
    from robot import webapp

    webapp.start()
    print("Wi-Fi:", webapp.wifi.name())
except Exception as e:
    print("web app failed:", e)

try:
    from robot import companion, settings

    if settings.get()["enabled"]:
        companion.start()
        print("companion mode on")
    else:
        print("companion mode off (POST /api/companion {\"enabled\": true} to start)")
except Exception as e:
    print("companion failed:", e)

try:
    from robot import actions

    print("resting" if actions.rest() else "legs left as they are")
except Exception as e:
    print("rest failed:", e)
