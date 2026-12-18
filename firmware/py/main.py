"""Check the battery, start the web app, then rest the legs."""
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

try:
    from robot import webapp

    webapp.start()
    print("Wi-Fi:", webapp.wifi.name())
except Exception as e:
    print("web app failed:", e)

try:
    from robot import actions

    print("resting" if actions.rest() else "legs left as they are")
except Exception as e:
    print("rest failed:", e)
