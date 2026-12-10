"""
Bulb connection test.
Run:  python test_bulb.py
It asks for the bulb's IP, then checks if the bulb answers and tries to turn it red.
"""
import json
import socket
import time

PORT = 38899
ip = input("Bulb IP address: ").strip().strip('"')

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(2)


def ask(payload):
    s.sendto(json.dumps(payload).encode(), (ip, PORT))
    try:
        data, _ = s.recvfrom(2048)
        return data.decode(errors="replace")
    except socket.timeout:
        return None


print("\n1) Asking the bulb for its status...")
reply = ask({"method": "getPilot", "params": {}})
if reply is None:
    print("   NO REPLY. The bulb didn't answer. See the checklist from Claude.")
else:
    print("   Bulb answered:", reply)

print("\n2) Trying to turn it RED...")
reply = ask({"method": "setPilot",
             "params": {"state": True, "r": 255, "g": 0, "b": 0, "dimming": 100}})
if reply is None:
    print("   NO REPLY to the color command.")
else:
    print("   Bulb answered:", reply)
    print("   If the bulb is red now, the connection works.")

time.sleep(3)
ask({"method": "setPilot", "params": {"state": True, "temp": 2700, "dimming": 80}})
print("\nDone (bulb set back to warm white). Copy everything above and send it to Claude.")
