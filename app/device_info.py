
# device_agent.py

import uuid
import psutil
import platform
import requests
import socket
import subprocess
import sys

API_URL = "http://127.0.0.1:7000/api/device_info"

def get_gateway():
    """Get default gateway on Windows/Linux."""
    try:
        if platform.system() == "Windows":
            result = subprocess.check_output(
                ["route", "print", "0.0.0.0"],
                text=True,
                stderr=subprocess.DEVNULL
            )

            for line in result.splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "0.0.0.0":
                    return parts[2]

        else:
            result = subprocess.check_output(
                ["ip", "route", "show", "default"],
                text=True,
                stderr=subprocess.DEVNULL
            )

            for line in result.splitlines():
                parts = line.split()
                if "via" in parts:
                    return parts[parts.index("via") + 1]

    except Exception:
        pass

    return None


def get_mac_address():
    mac = uuid.getnode()
    return ":".join(
        f"{(mac >> shift) & 0xff:02x}"
        for shift in range(40, -1, -8)
    )


def collect_device_info(user_id):
    addresses = psutil.net_if_addrs()
    stats = psutil.net_if_stats()

    gateway = get_gateway()
    mac = get_mac_address()

    devices = []

    for interface, snics in addresses.items():

        if interface in stats and not stats[interface].isup:
            continue

        for snic in snics:

            if snic.family == socket.AF_INET:

                data = {
                    "user_id": user_id,
                    "ip": snic.address,
                    "subnet": snic.netmask,
                    "gateway": gateway,
                    "mac": mac,
                    "device_name": platform.node(),
                    "interface_name": interface,
                    "platform": platform.system(),
                }

                devices.append(data)

    return devices


def send_device_info(user_id):
    devices = collect_device_info(user_id)

    if not devices:
        print("No active IPv4 network interface found.")
        return

    for data in devices:
        try:
            response = requests.post(
                API_URL,
                json=data,
                timeout=10
            )

            response.raise_for_status()
            print("Device information sent successfully.")

        except requests.RequestException as error:
            print(f"Failed to send device information: {error}")


if __name__ == "__main__":
    # Replace with the actual authenticated user ID.
    USER_ID = 1

    send_device_info(USER_ID)
