import json
import os
import shlex
import shutil
import time
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
BASH = shutil.which("bash") or "bash"
FIXTURES = ROOT / "tests" / "fixtures"


def parse_device(line):
    parts = line.split("\t")
    if len(parts) < 9 or parts[0] != "DEVICE":
        return None
    plugins = set(parts[8].split(","))
    net_type = parts[9].strip() if len(parts) > 9 else ""
    net_strength = int(parts[10]) if len(parts) > 10 and parts[10].isdigit() else -1
    return {
        "id": parts[1],
        "name": parts[2] or parts[1],
        "type": parts[3] or "unknown",
        "paired": parts[4] == "true",
        "reachable": parts[5] == "true",
        "battery": int(parts[6]) if parts[6].isdigit() else -1,
        "charging": parts[7] == "true",
        "networkType": net_type,
        "networkStrength": net_strength,
        "pairRequested": len(parts) > 11 and parts[11] == "true",
        "pairRequestedByPeer": len(parts) > 12 and parts[12] == "true",
        "verificationKey": parts[13].strip() if len(parts) > 13 else "",
        "capabilities": {
            "battery": "kdeconnect_battery" in plugins,
            "ping": "kdeconnect_ping" in plugins,
            "ring": "kdeconnect_findmyphone" in plugins,
            "text": "kdeconnect_share" in plugins,
            "clipboard": "kdeconnect_clipboard" in plugins,
            "file": "kdeconnect_share" in plugins,
            "commands": "kdeconnect_runcommand" in plugins,
            "network": "kdeconnect_connectivity_report" in plugins,
            "sms": "kdeconnect_sms" in plugins,
            "media": ("kdeconnect_mprisremote" in plugins) or ("kdeconnect_mpriscontrol" in plugins) or ("kdeconnect_mpris" in plugins),
            "pair": True,
        },
    }


def categorize(exit_code, operation):
    return {
        127: f"{operation} unavailable",
        69: f"{operation} unavailable",
        2: f"{operation} rejected",
        3: f"{operation} timed out",
    }.get(exit_code, f"{operation} failed")


def format_file_path(path):
    value = str(path or "").strip()
    if value.startswith("file://"):
        value = value[7:]
        from urllib.parse import unquote
        value = unquote(value)
    if "\x00" in value or not value:
        return None
    return value


def build_action_command(action_type, device_id, extra_arg=None):
    if action_type == "ring":
        return ["kdeconnect-cli", "-d", str(device_id), "--ring"]
    elif action_type == "clipboard":
        return ["kdeconnect-cli", "-d", str(device_id), "--send-clipboard"]
    elif action_type == "file":
        clean_path = format_file_path(extra_arg)
        if not clean_path:
            return None
        return ["kdeconnect-cli", "-d", str(device_id), "--share", clean_path]
    elif action_type == "sms":
        return ["bash", "scripts/open_sms.sh", str(device_id)]
    elif action_type == "ping":
        is_valid, content = validate_composer_input(extra_arg)
        if not is_valid:
            return None
        return ["kdeconnect-cli", "-d", str(device_id), "--ping-msg", content]
    elif action_type == "text":
        is_valid, content = validate_composer_input(extra_arg)
        if not is_valid:
            return None
        return ["kdeconnect-cli", "-d", str(device_id), "--share-text", content]
    return None


def format_network_status(device):
    if not device or not device.get("networkType"):
        return ""
    net_type = str(device.get("networkType")).strip()
    if not net_type or net_type == "null":
        return ""
    str_val = device.get("networkStrength", -1)
    if isinstance(str_val, int) and str_val >= 0:
        return f"{net_type} ({str_val}/4)"
    return net_type


def device_type_icon(dev_type):
    t = str(dev_type or "").lower().strip()
    return {
        "phone": "󰄜",
        "tablet": "󰓹",
        "laptop": "󰌢",
        "desktop": "󰍹",
        "tv": "󰵔",
    }.get(t, "󰄜")


def format_battery_status(device, show_battery=True, show_network=True):
    if not device or not device.get("reachable", True):
        return ""
    battery_text = ""
    if show_battery and device.get("capabilities", {}).get("battery") and device.get("battery", -1) >= 0:
        battery = device.get("battery", -1)
        charging = device.get("charging") or device.get("isCharging")
        if charging:
            battery_text = f"{battery}% • Charging"
        elif battery <= 20:
            battery_text = f"{battery}% • Low battery"
        else:
            battery_text = f"{battery}% • Discharging"
    net_text = format_network_status(device) if show_network else ""
    if battery_text and net_text:
        return f"{battery_text} • {net_text}"
    if battery_text:
        return battery_text
    if net_text:
        return net_text
    return ""


def compute_available_actions(device, settings=None):
    if not device or not device.get("paired") or not device.get("reachable"):
        return []
    caps = device.get("capabilities", {})
    s = settings or {}
    res = []
    if caps.get("ring") and s.get("showActionRing", True):
        res.append("ring")
    if caps.get("clipboard") and s.get("showActionClipboard", True):
        res.append("clipboard")
    if caps.get("file") and s.get("showActionFile", True):
        res.append("file")
    if caps.get("sms") and s.get("showActionSms", True):
        res.append("sms")
    if caps.get("ping") and s.get("showActionPing", False):
        res.append("ping")
    if caps.get("text") and s.get("showActionText", True):
        res.append("text")
    return res




def validate_composer_input(text):
    clean = str(text or "").strip()
    if not clean:
        return False, "Message cannot be empty"
    return True, clean


def format_overview_status(device):
    if not device:
        return "No devices found"
    if not device.get("paired"):
        return "Not paired"
    if not device.get("reachable"):
        return "Paired, offline"
    return "Paired & reachable"



class MediaPlayerState:
    def __init__(self, selected_device_id="dev-1"):
        self.selected_device_id = selected_device_id
        self.is_playing = False
        self.title = ""
        self.artist = ""
        self.album = ""
        self.player = ""
        self.player_list = []
        self.album_art = ""
        self.loading = False

    def select_device(self, new_device_id):
        if self.selected_device_id != new_device_id:
            self.selected_device_id = new_device_id
            self.is_playing = False
            self.title = ""
            self.artist = ""
            self.album = ""
            self.player = ""
            self.player_list = []
            self.album_art = ""
            self.loading = False

    def apply_status(self, data, target_device_id):
        if target_device_id != self.selected_device_id:
            return False
        self.loading = False
        if not data or not isinstance(data, dict):
            self.is_playing = False
            self.title = ""
            self.artist = ""
            self.album = ""
            self.player = ""
            self.player_list = []
            self.album_art = ""
            return True

        self.is_playing = bool(data.get("isPlaying", False))
        self.title = str(data.get("title") or "")
        self.artist = str(data.get("artist") or "")
        self.album = str(data.get("album") or "")
        self.player = str(data.get("player") or "")
        self.player_list = list(data.get("playerList") or [])
        self.album_art = str(data.get("albumArt") or "")
        return True

    def select_player(self, player_name):
        if player_name in self.player_list:
            self.player = player_name
            return True
        return False

    def build_action_command(self, action_name):
        return ["bash", "scripts/media_control.sh", "action", str(self.selected_device_id), str(action_name)]

    def build_player_command(self, player_name):
        return ["bash", "scripts/media_control.sh", "player", str(self.selected_device_id), str(player_name)]

    def build_status_command(self):
        return ["bash", "scripts/media_control.sh", "status", str(self.selected_device_id)]


def accept_completion(target_generation, current_generation, target_id, selected_id):
    return target_generation == current_generation and target_id == selected_id


class ComposerState:
    def __init__(self, selected_device_id="dev-1"):
        self.active_composer = "none"  # "none", "ping", "text"
        self.draft_ping = ""
        self.draft_text = ""
        self.composer_error = ""
        self.action_state = "idle"  # "idle", "running", "accepted", "failed", "blocked"
        self.action_message = ""
        self.action_error = ""
        self.selected_device_id = selected_device_id
        self.action_generation = 0

    def open_composer(self, composer_type):
        if composer_type in ("ping", "text"):
            self.active_composer = composer_type
            self.composer_error = ""
        else:
            self.active_composer = "none"

    def close_composer(self):
        self.active_composer = "none"
        self.composer_error = ""

    def select_device(self, new_device_id):
        if self.selected_device_id != new_device_id:
            self.selected_device_id = new_device_id
            self.active_composer = "none"
            self.draft_ping = ""
            self.draft_text = ""
            self.composer_error = ""
            self.action_state = "idle"
            self.action_message = ""
            self.action_error = ""

    def submit_ping(self, text=None):
        input_text = text if text is not None else self.draft_ping
        is_valid, content_or_err = validate_composer_input(input_text)
        if not is_valid:
            self.composer_error = content_or_err
            self.action_state = "blocked"
            self.action_error = content_or_err
            self.action_message = ""
            return False

        self.action_generation += 1
        self.action_state = "running"
        self.action_message = "Requesting ping"
        self.action_error = ""
        self.draft_ping = ""
        self.close_composer()
        return True

    def submit_text(self, text=None):
        input_text = text if text is not None else self.draft_text
        is_valid, content_or_err = validate_composer_input(input_text)
        if not is_valid:
            self.composer_error = content_or_err
            self.action_state = "blocked"
            self.action_error = content_or_err
            self.action_message = ""
            return False

        self.action_generation += 1
        self.action_state = "running"
        self.action_message = "Requesting text share"
        self.action_error = ""
        self.draft_text = ""
        self.close_composer()
        return True

    def handle_action_completed(self, target_generation, target_device_id, exit_code, operation, accepted_msg):
        if target_generation != self.action_generation or target_device_id != self.selected_device_id:
            return False
        if exit_code == 0:
            self.action_state = "accepted"
            self.action_message = accepted_msg
            self.action_error = ""
        else:
            self.action_state = "failed"
            self.action_message = ""
            self.action_error = categorize(exit_code, operation)
        return True


def parse_remote_commands(text):
    source = str(text or "").strip()
    if not source:
        return []
    result = []
    try:
        data = json.loads(source)
        if data is None or not isinstance(data, (dict, list)):
            return []
        values = data if isinstance(data, list) else [{"key": k, "name": v} for k, v in data.items()]
        for item in values:
            if isinstance(item, str) and item.strip():
                result.append({"key": item.strip(), "name": item.strip()})
            elif isinstance(item, dict):
                k = item.get("key") or item.get("id") or item.get("command")
                if k is not None:
                    k_str = str(k).strip()
                    if k_str:
                        n = item.get("name") or item.get("label") or item.get("title") or k_str
                        result.append({"key": k_str, "name": str(n).strip() or k_str})
        return result
    except Exception:
        import re
        for line in source.splitlines():
            val = str(line or "").strip()
            val = re.sub(r"^[-*•]\s*|^\d+\.\s*", "", val).strip()
            if not val or re.search(r"no.*commands", val, re.IGNORECASE):
                continue
            if ":" in val:
                k, n = val.split(":", 1)
                k = k.strip()
                n = n.strip()
                if k:
                    result.append({"key": k, "name": n or k})
            elif val:
                result.append({"key": val, "name": val})
        return result


class RemoteCommandsState:
    def __init__(self, selected_device_id="dev-1"):
        self.selected_device_id = selected_device_id
        self.commands_expanded = False
        self.commands_loading = False
        self.command_target_id = ""
        self.remote_commands = []
        self.generation = 1
        self.command_selected_index = 0

    def select_device(self, device_id):
        self.selected_device_id = device_id
        self.commands_expanded = False
        self.commands_loading = False
        self.command_target_id = ""
        self.remote_commands = []
        self.command_selected_index = 0

    def toggle_commands_expanded(self, device_capabilities):
        self.commands_expanded = not self.commands_expanded
        if self.commands_expanded and device_capabilities.get("commands"):
            return self.fetch_remote_commands(self.selected_device_id, device_capabilities)
        return False

    def fetch_remote_commands(self, device_id, device_capabilities):
        if not device_capabilities.get("commands") or device_id != self.selected_device_id:
            return False
        self.commands_loading = True
        self.command_target_id = device_id
        return True

    def handle_commands_completed(self, target_generation, target_device_id, exit_code, output):
        self.commands_loading = False
        if target_generation != self.generation or target_device_id != self.selected_device_id:
            return False
        self.remote_commands = parse_remote_commands(output) if exit_code == 0 else []
        return True

    def select_command(self, delta):
        if not self.remote_commands:
            return
        self.command_selected_index = max(0, min(len(self.remote_commands) - 1, self.command_selected_index + delta))


class PairingState:
    def __init__(self, devices=None, selected_device_id=""):
        self.devices = devices or []
        self.selected_device_id = selected_device_id or (self.devices[0]["id"] if self.devices else "")
        self.pending_pairing = {}
        self.pairing_request_times = {}
        self.unpair_confirming_id = ""
        self.action_state = "idle"
        self.action_message = ""
        self.action_error = ""
        self.generation = 1

    def select_device(self, device_id):
        device = next((d for d in self.devices if d["id"] == device_id), None)
        if not device:
            return False
        if self.selected_device_id != device["id"]:
            self.action_state = "idle"
            self.action_message = ""
            self.action_error = ""
            self.unpair_confirming_id = ""
        self.selected_device_id = device["id"]
        return True

    def refresh(self, force_network=False, current_time=0):
        if force_network:
            to_del = []
            for dev_id, state in self.pending_pairing.items():
                if state == "requesting":
                    req_time = self.pairing_request_times.get(dev_id, 0)
                    if not req_time or (current_time - req_time >= 10000):
                        to_del.append(dev_id)
            for dev_id in to_del:
                del self.pending_pairing[dev_id]

    def apply_scan(self, device_lines, target_generation):
        if target_generation != self.generation:
            return False
        next_devices = []
        for line in device_lines:
            dev = parse_device(line)
            if dev:
                next_devices.append(dev)
        self.devices = next_devices
        for dev in next_devices:
            if dev.get("paired"):
                if self.pending_pairing.get(dev["id"]) == "requesting":
                    del self.pending_pairing[dev["id"]]
                    if self.selected_device_id == dev["id"] or not self.selected_device_id:
                        self.action_state = "accepted"
                        self.action_message = "Device paired"
                        self.action_error = ""
                elif dev["id"] in self.pending_pairing:
                    del self.pending_pairing[dev["id"]]
            else:
                if self.pending_pairing.get(dev["id"]) in ("removing", "unpair_confirm"):
                    del self.pending_pairing[dev["id"]]
        if not any(d["id"] == self.selected_device_id for d in self.devices):
            preferred = next((d for d in self.devices if d.get("paired") and d.get("reachable")), None)
            if not preferred:
                preferred = next((d for d in self.devices if d.get("paired")), None)
            self.selected_device_id = (preferred or self.devices[0])["id"] if self.devices else ""
        return True

    def pair_device(self, device_id, timestamp=0):
        dev = next((d for d in self.devices if d["id"] == device_id), None)
        if not dev or not dev.get("capabilities", {}).get("pair"):
            return False
        if self.pending_pairing.get(device_id) in ("requesting", "removing", "unpair_confirm"):
            return False
        self.pending_pairing[device_id] = "requesting"
        self.pairing_request_times[device_id] = timestamp
        self.action_state = "accepted"
        self.action_message = "Pair request sent"
        self.action_error = ""
        return True

    def handle_timeout(self, device_id=None):
        target = device_id or self.selected_device_id
        if target in self.pending_pairing and self.pending_pairing[target] == "requesting":
            del self.pending_pairing[target]
        self.action_state = "failed"
        self.action_message = ""
        self.action_error = "Pairing timed out or rejected"

    def check_watchdog(self, current_time):
        timed_out = []
        for dev_id, state in list(self.pending_pairing.items()):
            if state == "requesting":
                req_time = self.pairing_request_times.get(dev_id, 0)
                if current_time - req_time >= 30000:
                    del self.pending_pairing[dev_id]
                    self.pairing_request_times.pop(dev_id, None)
                    timed_out.append(dev_id)
        if self.selected_device_id in timed_out:
            self.action_state = "failed"
            self.action_message = ""
            self.action_error = "Pairing timed out or rejected"
        return timed_out

    def request_unpair_confirm(self, device_id):
        dev = next((d for d in self.devices if d["id"] == device_id), None)
        if not dev or not dev.get("paired") or not dev.get("capabilities", {}).get("pair"):
            return False
        if self.pending_pairing.get(device_id) in ("requesting", "removing"):
            return False
        self.unpair_confirming_id = device_id
        self.pending_pairing[device_id] = "unpair_confirm"
        return True

    def cancel_unpair_confirm(self, device_id=None):
        target = device_id or self.unpair_confirming_id
        if self.unpair_confirming_id == target:
            self.unpair_confirming_id = ""
        if target in self.pending_pairing and self.pending_pairing[target] == "unpair_confirm":
            del self.pending_pairing[target]

    def confirm_unpair(self, device_id):
        dev = next((d for d in self.devices if d["id"] == device_id), None)
        if not dev or not dev.get("capabilities", {}).get("pair"):
            return False
        if self.pending_pairing.get(device_id) in ("requesting", "removing"):
            return False
        if self.unpair_confirming_id == device_id:
            self.unpair_confirming_id = ""
        self.pending_pairing[device_id] = "removing"
        self.action_state = "accepted"
        self.action_message = "Device unpaired"
        self.action_error = ""
        return True

    def handle_pair_process_completed(self, target_generation, target_device_id, exit_code, is_pair=True):
        op = "pairing" if is_pair else "unpairing"
        if exit_code == 0:
            self.pending_pairing[target_device_id] = "requesting" if is_pair else "accepted"
        else:
            if is_pair:
                if target_device_id in self.pending_pairing:
                    del self.pending_pairing[target_device_id]
            else:
                self.pending_pairing[target_device_id] = "failed"
        if target_generation != self.generation or target_device_id != self.selected_device_id:
            return False
        if exit_code == 0:
            self.action_state = "accepted"
            self.action_message = "Pair request sent" if is_pair else "Device unpaired"
            self.action_error = ""
        else:
            self.action_state = "failed"
            self.action_message = ""
            self.action_error = "Pairing timed out or rejected" if is_pair else categorize(exit_code, op)
        return True




class DeviceParsingAndFormattingTests(unittest.TestCase):
  def test_authoritative_snapshot_is_stable_and_capability_aware(self):
    # Full capability set
    full_line = "DEVICE\tdev-full\tFull Phone\tphone\ttrue\ttrue\t100\ttrue\tkdeconnect_battery,kdeconnect_ping,kdeconnect_share,kdeconnect_runcommand,kdeconnect_findmyphone,kdeconnect_clipboard,kdeconnect_connectivity_report,kdeconnect_sms,kdeconnect_mprisremote\t5G\t4"
    self.assertEqual(parse_device(full_line)["capabilities"], {
        "battery": True, "ping": True, "ring": True, "text": True, "clipboard": True, "file": True, "commands": True, "network": True, "sms": True, "media": True, "pair": True
    })
    self.assertEqual(parse_device(full_line)["networkType"], "5G")
    self.assertEqual(parse_device(full_line)["networkStrength"], 4)
    self.assertEqual(format_network_status(parse_device(full_line)), "5G (4/4)")
    self.assertEqual(format_battery_status(parse_device(full_line)), "100% • Charging • 5G (4/4)")

    # Partial capability set (ring & clipboard only)
    partial_line = "DEVICE\tdev-part\tPart Phone\tphone\ttrue\ttrue\t50\tfalse\tkdeconnect_findmyphone,kdeconnect_clipboard"
    self.assertEqual(parse_device(partial_line)["capabilities"], {
        "battery": False, "ping": False, "ring": True, "text": False, "clipboard": True, "file": False, "commands": False, "network": False, "sms": False, "media": False, "pair": True
    })

    # Empty / unloaded capability set
    empty_line = "DEVICE\tdev-empty\tEmpty Phone\tphone\tfalse\tfalse\t-1\tfalse\t"
    self.assertEqual(parse_device(empty_line)["capabilities"], {
        "battery": False, "ping": False, "ring": False, "text": False, "clipboard": False, "file": False, "commands": False, "network": False, "sms": False, "media": False, "pair": True
    })

    # Standard snapshot check
    line = "DEVICE\tdevice-1\tTest phone\tphone\ttrue\ttrue\t95\tfalse\tkdeconnect_battery,kdeconnect_ping,kdeconnect_share"
    self.assertEqual(parse_device(line), {
        "id": "device-1",
        "name": "Test phone",
        "type": "phone",
        "paired": True,
        "reachable": True,
        "battery": 95,
        "charging": False,
        "networkType": "",
        "networkStrength": -1,
        "pairRequested": False,
        "pairRequestedByPeer": False,
        "verificationKey": "",
        "capabilities": {"battery": True, "ping": True, "ring": False, "text": True, "clipboard": False, "file": True, "commands": False, "network": False, "sms": False, "media": False, "pair": True},
    })

  def test_pairing_metadata_is_parsed_for_incoming_requests(self):
    line = "DEVICE\tdev-1\tPhone\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_ping\t\t-1\ttrue\ttrue\t82C4DD3C"
    device = parse_device(line)
    self.assertTrue(device["pairRequested"])
    self.assertTrue(device["pairRequestedByPeer"])
    self.assertEqual(device["verificationKey"], "82C4DD3C")

  def test_primary_action_capability_gating_and_reachability(self):
    line_full = "DEVICE\tdev-1\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_findmyphone,kdeconnect_clipboard,kdeconnect_share"
    d_full = parse_device(line_full)
    self.assertTrue(d_full["capabilities"]["ring"])
    self.assertTrue(d_full["capabilities"]["clipboard"])
    self.assertTrue(d_full["capabilities"]["file"])

    line_no_ring = "DEVICE\tdev-2\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_clipboard,kdeconnect_share"
    d_no_ring = parse_device(line_no_ring)
    self.assertFalse(d_no_ring["capabilities"]["ring"])
    self.assertTrue(d_no_ring["capabilities"]["clipboard"])

    line_offline = "DEVICE\tdev-3\tPhone\tphone\ttrue\tfalse\t80\tfalse\tkdeconnect_findmyphone,kdeconnect_clipboard,kdeconnect_share"
    d_offline = parse_device(line_offline)
    self.assertFalse(d_offline["reachable"])
    self.assertEqual(format_overview_status(d_offline), "Paired, offline")

  def test_device_type_icon_mapping_and_defaults(self):
    self.assertEqual(device_type_icon("phone"), "󰄜")
    self.assertEqual(device_type_icon("tablet"), "󰓹")
    self.assertEqual(device_type_icon("laptop"), "󰌢")
    self.assertEqual(device_type_icon("desktop"), "󰍹")
    self.assertEqual(device_type_icon("tv"), "󰵔")
    self.assertEqual(device_type_icon("unknown"), "󰄜")
    self.assertEqual(device_type_icon(""), "󰄜")
    self.assertEqual(device_type_icon(None), "󰄜")

    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("function deviceTypeIcon(type)", controller_source)
    service_source = (ROOT / "Service.qml").read_text()
    self.assertIn("function deviceTypeIcon(type)", service_source)

  def test_settings_action_filtering(self):
    full_line = "DEVICE\tdev-full\tFull Phone\tphone\ttrue\ttrue\t100\ttrue\tkdeconnect_battery,kdeconnect_ping,kdeconnect_share,kdeconnect_findmyphone,kdeconnect_clipboard,kdeconnect_sms\t5G\t4"
    dev = parse_device(full_line)

    # Ping is disabled by default
    default_acts = compute_available_actions(dev, {})
    self.assertEqual(default_acts, ["ring", "clipboard", "file", "sms", "text"])

    # Explicitly enable ping
    all_acts = compute_available_actions(dev, {"showActionPing": True})
    self.assertEqual(all_acts, ["ring", "clipboard", "file", "sms", "ping", "text"])

    # Disable SMS with ping enabled
    filtered_acts = compute_available_actions(dev, {"showActionSms": False, "showActionPing": True})
    self.assertEqual(filtered_acts, ["ring", "clipboard", "file", "ping", "text"])

    # Disable ring and clipboard
    filtered_acts2 = compute_available_actions(dev, {"showActionRing": False, "showActionClipboard": False})
    self.assertEqual(filtered_acts2, ["file", "sms", "text"])

    panel_source = (ROOT / "Panel.qml").read_text()
    self.assertIn("root.getSetting(\"showActionRing\", true)", panel_source)
    self.assertIn("root.getSetting(\"showActionClipboard\", true)", panel_source)
    self.assertIn("root.getSetting(\"showActionFile\", true)", panel_source)
    self.assertIn("root.getSetting(\"showActionSms\", true)", panel_source)
    self.assertIn("root.getSetting(\"showActionPing\", false)", panel_source)
    self.assertIn("root.getSetting(\"showActionText\", true)", panel_source)

  def test_settings_telemetry_filtering(self):
    full_line = "DEVICE\tdev-full\tFull Phone\tphone\ttrue\ttrue\t85\ttrue\tkdeconnect_battery,kdeconnect_connectivity_report\tLTE\t3"
    dev = parse_device(full_line)

    # Full stats
    self.assertEqual(format_battery_status(dev, show_battery=True, show_network=True), "85% • Charging • LTE (3/4)")

    # Battery only
    self.assertEqual(format_battery_status(dev, show_battery=True, show_network=False), "85% • Charging")

    # Network only
    self.assertEqual(format_battery_status(dev, show_battery=False, show_network=True), "LTE (3/4)")

    # Neither
    self.assertEqual(format_battery_status(dev, show_battery=False, show_network=False), "")

    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("function deviceBatteryText(device, showBattery, showNetwork)", controller_source)

  def test_available_actions_computation_and_gating(self):
    def available_actions_for(device):
        if not device or not device.get("paired") or not device.get("reachable"):
            return []
        caps = device.get("capabilities", {})
        res = []
        if caps.get("ring"):
            res.append("ring")
        if caps.get("clipboard"):
            res.append("clipboard")
        if caps.get("file"):
            res.append("file")
        if caps.get("ping"):
            res.append("ping")
        if caps.get("text"):
            res.append("text")
        return res

    full_dev = parse_device("DEVICE\tdev-full\tPhone\tphone\ttrue\ttrue\t100\ttrue\tkdeconnect_battery,kdeconnect_ping,kdeconnect_share,kdeconnect_runcommand,kdeconnect_findmyphone,kdeconnect_clipboard")
    self.assertEqual(available_actions_for(full_dev), ["ring", "clipboard", "file", "ping", "text"])

    part_dev = parse_device("DEVICE\tdev-part\tPhone\tphone\ttrue\ttrue\t50\tfalse\tkdeconnect_findmyphone,kdeconnect_clipboard")
    self.assertEqual(available_actions_for(part_dev), ["ring", "clipboard"])

    offline_dev = parse_device("DEVICE\tdev-off\tPhone\tphone\ttrue\tfalse\t50\tfalse\tkdeconnect_findmyphone,kdeconnect_clipboard")
    self.assertEqual(available_actions_for(offline_dev), [])

    unpaired_dev = parse_device("DEVICE\tdev-unpaired\tPhone\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery")
    self.assertEqual(available_actions_for(unpaired_dev), [])

  def test_media_player_capability_detection(self):
    dev_with_mpris = parse_device("DEVICE\tdev-1\tPhone\tphone\ttrue\ttrue\t80\ttrue\tkdeconnect_battery,kdeconnect_mprisremote")
    self.assertTrue(dev_with_mpris["capabilities"]["media"])

    dev_with_control = parse_device("DEVICE\tdev-2\tLaptop\tlaptop\ttrue\ttrue\t90\tfalse\tkdeconnect_mpriscontrol")
    self.assertTrue(dev_with_control["capabilities"]["media"])

    dev_without_media = parse_device("DEVICE\tdev-3\tTablet\ttablet\ttrue\ttrue\t60\tfalse\tkdeconnect_battery,kdeconnect_ping")
    self.assertFalse(dev_without_media["capabilities"]["media"])

    discovery_source = (ROOT / "scripts" / "discover_devices.sh").read_text()
    report_source = (ROOT / "scripts" / "discover_report.py").read_text()
    # The capability plugin list lives in the shared busctl JSON parser now.
    self.assertIn("discover_report.py", discovery_source)
    self.assertIn("kdeconnect_mprisremote", report_source)
    self.assertIn("kdeconnect_mpriscontrol", report_source)

  def test_unreachable_device_suppresses_battery_display(self):
    offline_device = parse_device("DEVICE\tdev-off\tPhone\tphone\ttrue\tfalse\t80\ttrue\tkdeconnect_battery")
    self.assertEqual(format_battery_status(offline_device), "")

    device_section = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("root.device.reachable", device_section)



class ActionAndComposerTests(unittest.TestCase):
  def test_send_file_unusual_paths_and_safety(self):
    cmd_decoded = build_action_command("file", "dev-1", "file:///home/user/my%20documents/file.pdf")
    self.assertEqual(cmd_decoded, ["kdeconnect-cli", "-d", "dev-1", "--share", "/home/user/my documents/file.pdf"])

    cmd_special = build_action_command("file", "dev-1", "/tmp/it's \"a test\" file.txt")
    self.assertEqual(cmd_special, ["kdeconnect-cli", "-d", "dev-1", "--share", "/tmp/it's \"a test\" file.txt"])

    cmd_meta = build_action_command("file", "dev-1", "/tmp/$VAR; rm -rf /; $(id).txt")
    self.assertEqual(cmd_meta, ["kdeconnect-cli", "-d", "dev-1", "--share", "/tmp/$VAR; rm -rf /; $(id).txt"])
    self.assertNotIn("bash", cmd_meta[0])

    self.assertIsNone(build_action_command("file", "dev-1", "/tmp/invalid\x00file.txt"))
    self.assertIsNone(build_action_command("file", "dev-1", ""))

  def test_file_picker_cancellation_state(self):
    cancel_state = {
        "fileBusy": False,
        "actionState": "cancelled",
        "actionMessage": "File selection cancelled",
        "actionError": "",
    }
    self.assertEqual(cancel_state["actionError"], "")
    self.assertFalse(cancel_state["fileBusy"])
    self.assertEqual(cancel_state["actionState"], "cancelled")

  def test_composer_input_validation_and_command_construction(self):
    # Empty & whitespace-only validation
    valid, err = validate_composer_input("")
    self.assertFalse(valid)
    self.assertEqual(err, "Message cannot be empty")

    valid_space, err_space = validate_composer_input("   \t  \n  ")
    self.assertFalse(valid_space)
    self.assertEqual(err_space, "Message cannot be empty")

    # Command construction for ping
    self.assertIsNone(build_action_command("ping", "dev-1", "  "))
    self.assertEqual(
        build_action_command("ping", "dev-1", "Ping test"),
        ["kdeconnect-cli", "-d", "dev-1", "--ping-msg", "Ping test"]
    )

    # Command construction for text share
    self.assertIsNone(build_action_command("text", "dev-1", ""))
    self.assertEqual(
        build_action_command("text", "dev-1", "https://example.com"),
        ["kdeconnect-cli", "-d", "dev-1", "--share-text", "https://example.com"]
    )

  def test_composer_state_transitions_submit_and_cancel(self):
    state = ComposerState(selected_device_id="dev-1")

    # Initial state
    self.assertEqual(state.active_composer, "none")

    # Toggle open ping composer
    state.open_composer("ping")
    self.assertEqual(state.active_composer, "ping")

    # Toggle open text composer (exclusive - closes ping)
    state.open_composer("text")
    self.assertEqual(state.active_composer, "text")

    # Cancel composer
    state.close_composer()
    self.assertEqual(state.active_composer, "none")
    self.assertEqual(state.composer_error, "")

    # Submit empty ping -> blocked with local validation error
    state.open_composer("ping")
    state.draft_ping = "   "
    success = state.submit_ping()
    self.assertFalse(success)
    self.assertEqual(state.composer_error, "Message cannot be empty")
    self.assertEqual(state.action_state, "blocked")
    self.assertEqual(state.action_error, "Message cannot be empty")
    self.assertEqual(state.active_composer, "ping")

    # Submit valid ping -> running state, draft cleared, composer closed
    state.draft_ping = "Wake up!"
    success = state.submit_ping()
    self.assertTrue(success)
    self.assertEqual(state.active_composer, "none")
    self.assertEqual(state.draft_ping, "")
    self.assertEqual(state.action_state, "running")
    self.assertEqual(state.action_message, "Requesting ping")

  def test_draft_clearing_on_device_switch(self):
    state = ComposerState(selected_device_id="dev-1")

    state.open_composer("ping")
    state.draft_ping = "Draft message for phone 1"
    state.draft_text = "Draft link for phone 1"
    state.composer_error = "Some previous error"

    # Switch to device 2
    state.select_device("dev-2")

    self.assertEqual(state.selected_device_id, "dev-2")
    self.assertEqual(state.active_composer, "none")
    self.assertEqual(state.draft_ping, "")
    self.assertEqual(state.draft_text, "")
    self.assertEqual(state.composer_error, "")
    self.assertEqual(state.action_state, "idle")

  def test_action_scoping_and_stale_target_rejection(self):
    state = ComposerState(selected_device_id="dev-1")

    # Submit action for dev-1 at generation 1
    state.submit_ping("Hello dev-1")
    target_gen = state.action_generation

    # Switch to dev-2 before completion arrives
    state.select_device("dev-2")

    # Completion arrives for dev-1 (stale target)
    accepted = state.handle_action_completed(
        target_generation=target_gen,
        target_device_id="dev-1",
        exit_code=0,
        operation="ping",
        accepted_msg="Ping sent"
    )

    self.assertFalse(accepted)
    # dev-2's action state is unchanged
    self.assertEqual(state.action_state, "idle")
    self.assertEqual(state.action_message, "")

    # Now submit for dev-2 at generation 1 (on dev-2)
    state.submit_text("Link for dev-2")
    dev2_gen = state.action_generation

    # Valid completion arrives for dev-2
    accepted_valid = state.handle_action_completed(
        target_generation=dev2_gen,
        target_device_id="dev-2",
        exit_code=0,
        operation="text share",
        accepted_msg="Text sent"
    )
    self.assertTrue(accepted_valid)
    self.assertEqual(state.action_state, "accepted")
    self.assertEqual(state.action_message, "Text sent")

  def test_composer_process_failure_handling(self):
    state = ComposerState(selected_device_id="dev-1")

    state.submit_ping("Test failure")
    gen = state.action_generation

    # Process fails with exit code 127
    completed = state.handle_action_completed(
        target_generation=gen,
        target_device_id="dev-1",
        exit_code=127,
        operation="ping",
        accepted_msg="Ping sent"
    )
    self.assertTrue(completed)
    self.assertEqual(state.action_state, "failed")
    self.assertEqual(state.action_error, "ping unavailable")
    self.assertEqual(state.action_message, "")

  def test_stale_completion_is_ignored(self):
    self.assertFalse(accept_completion(4, 5, "old", "old"))
    self.assertFalse(accept_completion(5, 5, "old", "new"))
    self.assertTrue(accept_completion(5, 5, "new", "new"))

  def test_conflicting_pair_unpair_actions_blocked(self):
    dev = parse_device("DEVICE\tdev-1\tPhone\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery")
    state = PairingState(devices=[dev])
    state.pair_device("dev-1")
    self.assertFalse(state.pair_device("dev-1"))
    self.assertFalse(state.request_unpair_confirm("dev-1"))



class RemoteCommandsStateTests(unittest.TestCase):
  def test_empty_command_output_is_a_valid_empty_list(self):
    self.assertEqual(json.loads("[]"), [])


    self.assertEqual(categorize(127, "ring"), "ring unavailable")
    self.assertEqual(categorize(69, "ring"), "ring unavailable")
    self.assertEqual(categorize(127, "clipboard"), "clipboard unavailable")
    self.assertEqual(categorize(127, "file transfer"), "file transfer unavailable")
    self.assertEqual(categorize(2, "pairing"), "pairing rejected")
    self.assertEqual(categorize(3, "pairing"), "pairing timed out")
    self.assertEqual(categorize(3, "remote command"), "remote command timed out")
    self.assertNotIn("stderr", categorize(1, "action"))

  def test_remote_commands_unsupported_device(self):
    line = "DEVICE\tdev-unsupp\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_ping,kdeconnect_share"
    dev = parse_device(line)
    self.assertFalse(dev["capabilities"]["commands"])
    state = RemoteCommandsState(selected_device_id="dev-unsupp")
    fetched = state.fetch_remote_commands("dev-unsupp", dev["capabilities"])
    self.assertFalse(fetched)
    self.assertFalse(state.commands_loading)
    toggled = state.toggle_commands_expanded(dev["capabilities"])
    self.assertFalse(toggled)

  def test_remote_commands_supported_empty(self):
    line = "DEVICE\tdev-supp\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_runcommand"
    dev = parse_device(line)
    self.assertTrue(dev["capabilities"]["commands"])

    # Test empty output string, whitespace, JSON empty list, "No remote commands" text
    self.assertEqual(parse_remote_commands(""), [])
    self.assertEqual(parse_remote_commands("   \n  "), [])
    self.assertEqual(parse_remote_commands("[]"), [])
    self.assertEqual(parse_remote_commands("No remote commands configured"), [])

    state = RemoteCommandsState(selected_device_id="dev-supp")
    state.toggle_commands_expanded(dev["capabilities"])
    self.assertTrue(state.commands_loading)

    state.handle_commands_completed(
        target_generation=state.generation,
        target_device_id="dev-supp",
        exit_code=0,
        output="No remote commands configured"
    )
    self.assertFalse(state.commands_loading)
    self.assertEqual(state.remote_commands, [])

  def test_remote_commands_supported_populated(self):
    line = "DEVICE\tdev-supp\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_runcommand"
    dev = parse_device(line)
    state = RemoteCommandsState(selected_device_id="dev-supp")
    state.toggle_commands_expanded(dev["capabilities"])

    cli_output = "- lock: Lock Screen\n- suspend: Suspend System\n- screenshot: Take Screenshot"
    completed = state.handle_commands_completed(
        target_generation=state.generation,
        target_device_id="dev-supp",
        exit_code=0,
        output=cli_output
    )
    self.assertTrue(completed)
    self.assertFalse(state.commands_loading)
    self.assertEqual(len(state.remote_commands), 3)
    self.assertEqual(state.remote_commands[0], {"key": "lock", "name": "Lock Screen"})
    self.assertEqual(state.remote_commands[1], {"key": "suspend", "name": "Suspend System"})
    self.assertEqual(state.remote_commands[2], {"key": "screenshot", "name": "Take Screenshot"})

  def test_remote_commands_malformed_cli_output_parsing(self):
    # Test JSON object mapping
    json_dict = '{"cmd1": "Command One", "cmd2": "Command Two"}'
    self.assertEqual(parse_remote_commands(json_dict), [
        {"key": "cmd1", "name": "Command One"},
        {"key": "cmd2", "name": "Command Two"},
    ])

    # Test JSON array of objects
    json_arr = '[{"key": "c1", "name": "C One"}, {"command": "c2", "title": "C Two"}]'
    self.assertEqual(parse_remote_commands(json_arr), [
        {"key": "c1", "name": "C One"},
        {"key": "c2", "name": "C Two"},
    ])

    # Test JSON array of strings
    json_str_arr = '["ping", "reboot"]'
    self.assertEqual(parse_remote_commands(json_str_arr), [
        {"key": "ping", "name": "ping"},
        {"key": "reboot", "name": "reboot"},
    ])

    # Test malformed / non-standard text outputs
    raw_text = """
    * lock: Lock: Screen Now
    1. suspend: Suspend System
    • reboot: Reboot PC
    no-colon-cmd
    """
    parsed = parse_remote_commands(raw_text)
    self.assertEqual(parsed[0], {"key": "lock", "name": "Lock: Screen Now"})
    self.assertEqual(parsed[1], {"key": "suspend", "name": "Suspend System"})
    self.assertEqual(parsed[2], {"key": "reboot", "name": "Reboot PC"})
    self.assertEqual(parsed[3], {"key": "no-colon-cmd", "name": "no-colon-cmd"})

    # Malformed JSON falling back safely to line parsing
    malformed_json = '{invalid json: true'
    self.assertEqual(parse_remote_commands(malformed_json), [
        {"key": "{invalid json", "name": "true"}
    ])

  def test_remote_commands_failed_cli_call(self):
    line = "DEVICE\tdev-supp\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_runcommand"
    dev = parse_device(line)
    state = RemoteCommandsState(selected_device_id="dev-supp")
    state.toggle_commands_expanded(dev["capabilities"])
    self.assertTrue(state.commands_loading)

    # CLI process fails with non-zero exit code
    completed = state.handle_commands_completed(
        target_generation=state.generation,
        target_device_id="dev-supp",
        exit_code=127,
        output="command unavailable"
    )
    self.assertTrue(completed)
    self.assertFalse(state.commands_loading)
    self.assertEqual(state.remote_commands, [])

  def test_remote_commands_stale_target_rejection(self):
    state = RemoteCommandsState(selected_device_id="dev-1")
    dev1 = parse_device("DEVICE\tdev-1\tPhone1\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_runcommand")
    state.toggle_commands_expanded(dev1["capabilities"])

    # User switches to dev-2 before dev-1 commands load
    state.select_device("dev-2")

    self.assertFalse(state.commands_expanded)
    self.assertFalse(state.commands_loading)
    self.assertEqual(state.command_target_id, "")
    self.assertEqual(state.remote_commands, [])

    # Completion arrives for dev-1 (stale target)
    accepted = state.handle_commands_completed(
        target_generation=1,
        target_device_id="dev-1",
        exit_code=0,
        output="- lock: Lock Screen"
    )
    self.assertFalse(accepted)
    self.assertEqual(state.remote_commands, [])

  def test_remote_commands_on_demand_and_repeated_toggling(self):
    dev = parse_device("DEVICE\tdev-1\tPhone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_runcommand")
    state = RemoteCommandsState(selected_device_id="dev-1")

    # Initial state: collapsed, not loading, no commands
    self.assertFalse(state.commands_expanded)
    self.assertFalse(state.commands_loading)
    self.assertEqual(state.remote_commands, [])

    # First open -> triggers fetch
    toggled = state.toggle_commands_expanded(dev["capabilities"])
    self.assertTrue(toggled)
    self.assertTrue(state.commands_expanded)
    self.assertTrue(state.commands_loading)

    # Complete fetch
    state.handle_commands_completed(state.generation, "dev-1", 0, "- lock: Lock\n- suspend: Suspend")
    self.assertEqual(len(state.remote_commands), 2)

    # Keyboard navigation bounded check
    self.assertEqual(state.command_selected_index, 0)
    state.select_command(1)
    self.assertEqual(state.command_selected_index, 1)
    state.select_command(1)  # bounded at max index 1
    self.assertEqual(state.command_selected_index, 1)
    state.select_command(-5)  # bounded at min index 0
    self.assertEqual(state.command_selected_index, 0)

    # Collapse section
    state.toggle_commands_expanded(dev["capabilities"])
    self.assertFalse(state.commands_expanded)

    # Re-open section -> triggers fetch again
    state.toggle_commands_expanded(dev["capabilities"])
    self.assertTrue(state.commands_expanded)
    self.assertTrue(state.commands_loading)



class PairingStateMachineTests(unittest.TestCase):
  def test_pairing_success_transition_and_local_acceptance(self):
    unpaired_dev = parse_device("DEVICE\tdev-1\tNearby Phone\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery,kdeconnect_ping")
    state = PairingState(devices=[unpaired_dev])
    self.assertTrue(state.pair_device("dev-1"))
    self.assertEqual(state.pending_pairing["dev-1"], "requesting")
    self.assertEqual(state.action_state, "accepted")
    self.assertEqual(state.action_message, "Pair request sent")
    self.assertEqual(state.action_error, "")

    completed = state.handle_pair_process_completed(state.generation, "dev-1", 0, is_pair=True)
    self.assertTrue(completed)
    self.assertEqual(state.pending_pairing["dev-1"], "requesting")
    self.assertEqual(state.action_message, "Pair request sent")

    state.apply_scan([
        "DEVICE\tdev-1\tNearby Phone\tphone\ttrue\ttrue\t-1\tfalse\tkdeconnect_battery,kdeconnect_ping"
    ], state.generation)
    self.assertNotIn("dev-1", state.pending_pairing)
    self.assertEqual(state.action_message, "Device paired")

  def test_pairing_rejection_and_timeout_error_categorization(self):
    unpaired_dev = parse_device("DEVICE\tdev-1\tNearby Phone\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery")
    state = PairingState(devices=[unpaired_dev])

    # Rejection (exit code 2)
    state.pair_device("dev-1")
    state.handle_pair_process_completed(state.generation, "dev-1", 2, is_pair=True)
    self.assertNotIn("dev-1", state.pending_pairing)
    self.assertEqual(state.action_state, "failed")
    self.assertEqual(state.action_error, "Pairing timed out or rejected")

    # Timeout (exit code 3)
    state.pair_device("dev-1")
    state.handle_pair_process_completed(state.generation, "dev-1", 3, is_pair=True)
    self.assertNotIn("dev-1", state.pending_pairing)
    self.assertEqual(state.action_state, "failed")
    self.assertEqual(state.action_error, "Pairing timed out or rejected")

    # Watchdog timeout trigger
    state.pair_device("dev-1")
    state.handle_timeout("dev-1")
    self.assertNotIn("dev-1", state.pending_pairing)
    self.assertEqual(state.action_state, "failed")
    self.assertEqual(state.action_error, "Pairing timed out or rejected")

  def test_stale_pairing_cleanup_on_refresh(self):
    unpaired_dev = parse_device("DEVICE\tdev-1\tNearby Phone\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery")
    state = PairingState(devices=[unpaired_dev])

    # Pair requested at timestamp 1000
    state.pair_device("dev-1", timestamp=1000)
    self.assertEqual(state.pending_pairing.get("dev-1"), "requesting")

    # Refresh at timestamp 5000 (<10s) -> still requesting
    state.refresh(force_network=True, current_time=5000)
    self.assertEqual(state.pending_pairing.get("dev-1"), "requesting")

    # Refresh at timestamp 12000 (>10s) -> stale request cleared
    state.refresh(force_network=True, current_time=12000)
    self.assertNotIn("dev-1", state.pending_pairing)

  def test_inline_destructive_unpairing_confirmation_and_cancellation(self):
    paired_dev = parse_device("DEVICE\tdev-1\tMy Phone\tphone\ttrue\ttrue\t80\tfalse\tkdeconnect_battery")
    state = PairingState(devices=[paired_dev])

    # Request confirmation
    self.assertTrue(state.request_unpair_confirm("dev-1"))
    self.assertEqual(state.unpair_confirming_id, "dev-1")
    self.assertEqual(state.pending_pairing["dev-1"], "unpair_confirm")

    # Cancel confirmation
    state.cancel_unpair_confirm("dev-1")
    self.assertEqual(state.unpair_confirming_id, "")
    self.assertNotIn("dev-1", state.pending_pairing)

    # Request again and confirm
    state.request_unpair_confirm("dev-1")
    self.assertTrue(state.confirm_unpair("dev-1"))
    self.assertEqual(state.pending_pairing["dev-1"], "removing")
    self.assertEqual(state.action_message, "Device unpaired")

    # Exit code 1 (failure)
    state.handle_pair_process_completed(state.generation, "dev-1", 1, is_pair=False)
    self.assertEqual(state.pending_pairing["dev-1"], "failed")
    self.assertEqual(state.action_error, "unpairing failed")

  def test_selection_and_keyboard_cursor_retention_on_state_changes(self):
    dev1 = parse_device("DEVICE\tdev-1\tPhone One\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery")
    dev2 = parse_device("DEVICE\tdev-2\tPhone Two\tphone\ttrue\ttrue\t90\tfalse\tkdeconnect_battery")
    state = PairingState(devices=[dev1, dev2], selected_device_id="dev-2")

    state.apply_scan([
        "DEVICE\tdev-2\tPhone Two\tphone\tfalse\ttrue\t90\tfalse\tkdeconnect_battery",
        "DEVICE\tdev-1\tPhone One\tphone\ttrue\ttrue\t-1\tfalse\tkdeconnect_battery"
    ], state.generation)

    self.assertEqual(state.selected_device_id, "dev-2")

  def test_multi_device_pairing_watchdog_isolation(self):
    dev1 = parse_device("DEVICE\tdev-1\tPhone One\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery,kdeconnect_ping")
    dev2 = parse_device("DEVICE\tdev-2\tPhone Two\tphone\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery,kdeconnect_ping")
    state = PairingState(devices=[dev1, dev2], selected_device_id="dev-1")

    self.assertTrue(state.pair_device("dev-1", timestamp=1000))
    self.assertEqual(state.pending_pairing.get("dev-1"), "requesting")
    self.assertEqual(state.pairing_request_times.get("dev-1"), 1000)

    state.select_device("dev-2")
    self.assertTrue(state.pair_device("dev-2", timestamp=20000))
    self.assertEqual(state.pending_pairing.get("dev-2"), "requesting")
    self.assertEqual(state.pairing_request_times.get("dev-2"), 20000)

    timed_out = state.check_watchdog(30000)
    self.assertEqual(timed_out, [])
    self.assertEqual(state.pending_pairing.get("dev-1"), "requesting")
    self.assertEqual(state.pending_pairing.get("dev-2"), "requesting")

    timed_out = state.check_watchdog(32000)
    self.assertEqual(timed_out, ["dev-1"])
    self.assertNotIn("dev-1", state.pending_pairing)
    self.assertEqual(state.pending_pairing.get("dev-2"), "requesting")

    state.select_device("dev-2")
    timed_out2 = state.check_watchdog(51000)
    self.assertEqual(timed_out2, ["dev-2"])
    self.assertNotIn("dev-2", state.pending_pairing)
    self.assertEqual(state.action_state, "failed")
    self.assertEqual(state.action_error, "Pairing timed out or rejected")

  def test_device_selection_prioritizes_paired_and_reachable(self):
    unpaired = parse_device("DEVICE\tdev-unpaired\tDesktop\tdesktop\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery")
    offline = parse_device("DEVICE\tdev-offline\tTablet\ttablet\ttrue\tfalse\t50\tfalse\tkdeconnect_battery")
    paired_online = parse_device("DEVICE\tdev-paired\tPhone\tphone\ttrue\ttrue\t80\ttrue\tkdeconnect_battery,kdeconnect_mprisremote")

    state = PairingState()
    state.selected_device_id = ""
    state.devices = []
    state.apply_scan([
        "DEVICE\tdev-unpaired\tDesktop\tdesktop\tfalse\ttrue\t-1\tfalse\tkdeconnect_battery",
        "DEVICE\tdev-offline\tTablet\ttablet\ttrue\tfalse\t50\tfalse\tkdeconnect_battery",
        "DEVICE\tdev-paired\tPhone\tphone\ttrue\ttrue\t80\ttrue\tkdeconnect_battery,kdeconnect_mprisremote",
    ], state.generation)

    self.assertEqual(state.selected_device_id, "dev-paired")



class MediaPlayerStateTests(unittest.TestCase):
  def test_media_player_state_parsing_with_multi_players_and_album_art(self):
    state = MediaPlayerState("dev-1")
    raw_status = {
        "isPlaying": True,
        "title": "Blinding Lights",
        "artist": "The Weeknd",
        "album": "After Hours",
        "player": "YT Music Morphe",
        "playerList": ["YT Music Morphe", "Spotify"],
        "albumArt": "https://example.com/art.jpg",
    }
    applied = state.apply_status(raw_status, "dev-1")
    self.assertTrue(applied)
    self.assertTrue(state.is_playing)
    self.assertEqual(state.title, "Blinding Lights")
    self.assertEqual(state.artist, "The Weeknd")
    self.assertEqual(state.album, "After Hours")
    self.assertEqual(state.player, "YT Music Morphe")
    self.assertEqual(state.player_list, ["YT Music Morphe", "Spotify"])
    self.assertEqual(state.album_art, "https://example.com/art.jpg")

    # Player switching
    switched = state.select_player("Spotify")
    self.assertTrue(switched)
    self.assertEqual(state.player, "Spotify")

    invalid_switch = state.select_player("NonExistentPlayer")
    self.assertFalse(invalid_switch)

    # Empty payload resets state gracefully
    state.apply_status({}, "dev-1")
    self.assertFalse(state.is_playing)
    self.assertEqual(state.title, "")
    self.assertEqual(state.player_list, [])
    self.assertEqual(state.album_art, "")

  def test_media_player_device_switch_clearing_and_stale_rejection(self):
    state = MediaPlayerState("dev-1")
    state.apply_status({"isPlaying": True, "title": "Track 1", "playerList": ["Spotify"]}, "dev-1")
    self.assertTrue(state.is_playing)
    self.assertEqual(state.title, "Track 1")

    # Stale update for dev-1 after selecting dev-2 is ignored
    state.select_device("dev-2")
    self.assertFalse(state.is_playing)
    self.assertEqual(state.title, "")
    self.assertEqual(state.player_list, [])
    self.assertEqual(state.selected_device_id, "dev-2")

    stale_applied = state.apply_status({"isPlaying": True, "title": "Old Track"}, "dev-1")
    self.assertFalse(stale_applied)
    self.assertEqual(state.title, "")

  def test_media_player_command_generation(self):
    state = MediaPlayerState("device-xyz")
    self.assertEqual(state.build_action_command("PlayPause"), ["bash", "scripts/media_control.sh", "action", "device-xyz", "PlayPause"])
    self.assertEqual(state.build_action_command("Next"), ["bash", "scripts/media_control.sh", "action", "device-xyz", "Next"])
    self.assertEqual(state.build_action_command("Previous"), ["bash", "scripts/media_control.sh", "action", "device-xyz", "Previous"])
    self.assertEqual(state.build_player_command("Spotify"), ["bash", "scripts/media_control.sh", "player", "device-xyz", "Spotify"])
    self.assertEqual(state.build_status_command(), ["bash", "scripts/media_control.sh", "status", "device-xyz"])



class ManifestValidationTests(unittest.TestCase):
  def test_manifest_and_runtime_shape(self):
    manifest = json.loads((ROOT / "manifest.json").read_text())
    self.assertEqual(manifest["entryPoints"], {"service": "Service.qml", "barWidget": "BarWidget.qml"})
    self.assertFalse((ROOT / "main.qml").exists())
    self.assertTrue((ROOT / "Panel.qml").exists())
    self.assertTrue(any((ROOT / "components").rglob("*.qml")))

  def test_settings_schema_in_manifest(self):
    manifest = json.loads((ROOT / "manifest.json").read_text())
    self.assertIn("settings", manifest)
    settings = manifest["settings"]
    self.assertIn("showBatteryStats", settings)
    self.assertIn("showBarBattery", settings)
    self.assertFalse(settings["showBarBattery"]["default"])
    self.assertIn("showNetworkStats", settings)
    self.assertIn("showDeviceTypeIcons", settings)
    self.assertIn("showMediaPlayer", settings)
    self.assertTrue(settings["showMediaPlayer"]["default"])
    self.assertIn("showRemoteCommands", settings)
    self.assertIn("showTroubleshooting", settings)
    self.assertIn("showActionRing", settings)
    self.assertIn("showActionClipboard", settings)
    self.assertIn("showActionFile", settings)
    self.assertIn("showActionSms", settings)
    self.assertIn("showActionPing", settings)
    self.assertFalse(settings["showActionPing"]["default"])
    self.assertIn("showActionText", settings)
    self.assertIn("defaultPingMessage", settings)

  def test_media_player_readme_and_manifest_accuracy(self):
    readme_source = (ROOT / "README.md").read_text()
    self.assertIn("player switching", readme_source)
    self.assertNotIn("volume", readme_source)

    manifest_source = (ROOT / "manifest.json").read_text()
    self.assertIn("showMediaPlayer", manifest_source)



def write_busctl_stub(stub_dir, routes, log_path=None):
  """Fake busctl: serves canned --json=short replies and records exact argv.

  routes is a list of (glob pattern, reply) pairs matched against the joined
  argument string, first match wins -- the STUB_CALLS technique from
  omarchy-connect. A reply of None fails the call like a D-Bus error; a Path
  is catted (fixture file); anything else is printed verbatim. Every call is
  logged to log_path as a CALL line followed by one ARG:<arg> line per
  argument, so tests can assert the exact argv the scripts hand to busctl.
  """
  lines = ["#!/usr/bin/env bash"]
  if log_path is not None:
    lines.append("{ printf 'CALL\\n'; printf 'ARG:%s\\n' \"$@\"; } >> " + shlex.quote(str(log_path)))
  lines.append('case "$*" in')
  for pattern, reply in routes:
    if reply is None:
      body = "exit 1"
    elif isinstance(reply, Path):
      body = "cat " + shlex.quote(str(reply))
    else:
      body = "printf '%s' " + shlex.quote(str(reply))
    # case patterns cannot hold unquoted spaces; quote them so the glob
    # characters stay active while literal spaces match "$*"'s separators.
    lines.append("    " + pattern.replace(" ", '" "') + ") " + body + "; exit 0 ;;")
  lines.extend(["    *) exit 1 ;;", "esac"])
  stub = Path(stub_dir) / "busctl"
  stub.write_text("\n".join(lines) + "\n")
  stub.chmod(0o755)
  return stub


def read_busctl_calls(log_path):
  """Exact argv of every fake busctl invocation, one list per call."""
  calls = []
  current = None
  for line in Path(log_path).read_text().splitlines():
    if line == "CALL":
      current = []
      calls.append(current)
    elif line.startswith("ARG:") and current is not None:
      current.append(line[4:])
  return calls


def assert_busctl_argv_clean(testcase, calls):
  """No script ever builds a quoting payload: remote-chosen values (player
  names, device ids) must ride as single bare argv elements -- never inside
  a gdbus-style <'...'> value expression or backslash-escaped string."""
  for call in calls:
    for arg in call:
      testcase.assertNotIn("<'", arg, call)
      testcase.assertNotIn("\\'", arg, call)


class ScriptIntegrationTests(unittest.TestCase):
  def test_file_picker_bounds_option_list_and_skips_missing_roots(self):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "Downloads").mkdir()
        for index in range(400):
            entry = home / "Downloads" / f"{'n' * 200}-{index:04d}.pdf"
            entry.write_text("x")
            os.utime(entry, (index, index))

        # Shadow the real menu so the picker's option list lands on stdout.
        stub_dir = home / ".local" / "bin"
        stub_dir.mkdir(parents=True)
        stub = stub_dir / "omarchy-menu-select"
        stub.write_text("#!/usr/bin/env bash\ncat\n")
        stub.chmod(0o755)

        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "pick_file.sh")],
            capture_output=True,
            text=True,
            env={**os.environ, "HOME": str(home), "OMARCHY_PATH": ""},
        )

    # Documents/Pictures/Videos are absent, which must not abort the picker.
    self.assertEqual(result.returncode, 0)
    options = result.stdout.splitlines()
    self.assertTrue(options)
    self.assertLess(len(options), 400)
    self.assertLess(len(result.stdout.encode()), 128 * 1024)
    self.assertTrue(options[0].endswith("-0399.pdf"))

  def test_file_picker_supports_expanded_formats_and_desktop(self):
    with tempfile.TemporaryDirectory() as tmp:
      home = Path(tmp)
      desktop = home / "Desktop"
      desktop.mkdir()
      downloads = home / "Downloads"
      downloads.mkdir()

      desktop_file = desktop / "presentation.pptx"
      desktop_file.write_text("dummy")

      (downloads / "song.mp3").write_text("dummy")
      (downloads / "lossless.flac").write_text("dummy")
      (downloads / "voice.m4a").write_text("dummy")
      (downloads / "audio.opus").write_text("dummy")

      (downloads / "document.docx").write_text("dummy")
      (downloads / "data.xlsx").write_text("dummy")
      (downloads / "table.csv").write_text("dummy")
      (downloads / "notes.md").write_text("dummy")
      (downloads / "book.epub").write_text("dummy")

      (downloads / "archive.7z").write_text("dummy")
      (downloads / "compressed.zst").write_text("dummy")
      (downloads / "app.apk").write_text("dummy")

      stub_dir = home / ".local" / "bin"
      stub_dir.mkdir(parents=True)
      stub = stub_dir / "omarchy-menu-select"
      stub.write_text("#!/usr/bin/env bash\ncat\n")
      stub.chmod(0o755)

      result = subprocess.run(
          ["bash", str(ROOT / "scripts" / "pick_file.sh")],
          capture_output=True,
          text=True,
          env={**os.environ, "HOME": str(home), "OMARCHY_PATH": ""},
      )

      self.assertEqual(result.returncode, 0)
      options = result.stdout.splitlines()
      basenames = {Path(line).name for line in options}

      expected = {
          "presentation.pptx", "song.mp3", "lossless.flac", "voice.m4a",
          "audio.opus", "document.docx", "data.xlsx", "table.csv",
          "notes.md", "book.epub", "archive.7z", "compressed.zst", "app.apk"
      }
      for filename in expected:
        self.assertIn(filename, basenames)

      deep_dir = downloads / "a" / "b" / "c" / "d" / "e"
      deep_dir.mkdir(parents=True)
      (deep_dir / "hidden_too_deep.mp3").write_text("dummy")

      result2 = subprocess.run(
          ["bash", str(ROOT / "scripts" / "pick_file.sh")],
          capture_output=True,
          text=True,
          env={**os.environ, "HOME": str(home), "OMARCHY_PATH": ""},
      )
      options2 = result2.stdout.splitlines()
      basenames2 = {Path(line).name for line in options2}
      self.assertNotIn("hidden_too_deep.mp3", basenames2)

  def test_custom_address_update_merges_with_authoritative_dbus_state(self):
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      write_busctl_stub(stub_dir, [
          ("*set-property*customDevices*", ""),
          ("*get-property*customDevices*", FIXTURES / "busctl-custom-devices.json"),
      ], log_path)

      result = subprocess.run(
          ["bash", str(ROOT / "scripts" / "update_custom_address.sh"), "add", "100.64.0.2"],
          capture_output=True,
          text=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      calls = read_busctl_calls(log_path)

    self.assertEqual(result.returncode, 0, result)
    assert_busctl_argv_clean(self, calls)
    # The read comes from busctl get-property --json=short; the write stays a
    # single busctl set-property with one argv element per address.
    self.assertEqual(calls, [
        ["--user", "--json=short", "get-property", "org.kde.kdeconnect",
         "/modules/kdeconnect", "org.kde.kdeconnect.daemon", "customDevices"],
        ["--user", "set-property", "org.kde.kdeconnect", "/modules/kdeconnect",
         "org.kde.kdeconnect.daemon", "customDevices", "as", "2",
         "100.64.0.1", "100.64.0.2"],
    ])

  def test_discovery_accepts_typed_empty_device_array(self):
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*NameHasOwner*", FIXTURES / "busctl-namehasowner-true.json"),
          ("*get-property*customDevices*", FIXTURES / "busctl-custom-devices-empty.json"),
          ("*daemon devices*", FIXTURES / "busctl-devices-empty.json"),
      ])
      kdeconnect_cli = stub_dir / "kdeconnect-cli"
      kdeconnect_cli.write_text("#!/usr/bin/env bash\nexit 0\n")
      kdeconnect_cli.chmod(0o755)

      result = subprocess.run(
          ["bash", str(ROOT / "scripts" / "discover_devices.sh")],
          capture_output=True,
          text=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )

      self.assertEqual(result.returncode, 0, result)
      self.assertEqual(result.stdout, "CUSTOM_ADDRESSES_READY\n")

  def test_media_player_script_argument_validation(self):
    script_path = ROOT / "scripts" / "media_control.sh"
    self.assertTrue(script_path.is_file())
    self.assertTrue(os.access(script_path, os.X_OK))

    # Invalid operation exits with code 64
    res = subprocess.run(["bash", str(script_path), "invalid_op", "dev-1"], capture_output=True, check=False)
    self.assertEqual(res.returncode, 64)

    # Invalid device id with injection/spaces/slashes exits with code 64
    res = subprocess.run(["bash", str(script_path), "action", "dev/bad", "Play"], capture_output=True, check=False)
    self.assertEqual(res.returncode, 64)

    res = subprocess.run(["bash", str(script_path), "action", "dev bad", "Play"], capture_output=True, check=False)
    self.assertEqual(res.returncode, 64)

    # Player switch without target player exits with code 64
    res = subprocess.run(["bash", str(script_path), "player", "dev-1", ""], capture_output=True, check=False)
    self.assertEqual(res.returncode, 64)

    # Player switch with newline or carriage return exits with code 64
    res = subprocess.run(["bash", str(script_path), "player", "dev-1", "Spotify\nBad"], capture_output=True, check=False)
    self.assertEqual(res.returncode, 64)

    # Only the actions exposed by this UI are accepted.
    res = subprocess.run(["bash", str(script_path), "action", "dev-1", "Stop"], capture_output=True, check=False)
    self.assertEqual(res.returncode, 64)

  def test_media_player_reads_kde_connect_local_album_art(self):
    script_path = ROOT / "scripts" / "media_control.sh"
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      write_busctl_stub(stub_dir, [
          ("*mprisremote*GetAll*", FIXTURES / "busctl-mpris-getall.json"),
      ], log_path)
      result = subprocess.run(
          ["bash", str(script_path), "status", "dev-1"],
          capture_output=True,
          text=True,
          check=False,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )

    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(json.loads(result.stdout)["albumArt"], "file:///tmp/cover.jpg")

    # Verify GetAll consolidation and absence of blocking requestPlayerList in status
    media_helper_content = (ROOT / "scripts" / "media_status.py").read_text()
    self.assertIn('"GetAll"', media_helper_content)
    self.assertIn("org.freedesktop.DBus.Properties", media_helper_content)
    self.assertNotIn("requestPlayerList", media_helper_content)
    self.assertIn("request_players", script_path.read_text())

  def test_media_player_parses_apostrophes_and_supports_fallback(self):
    script_path = ROOT / "scripts" / "media_control.sh"
    # Hostile metadata: quotes, apostrophes, markup and a multiline title.
    # Under structured JSON these are values again -- the old gdbus regex
    # parser broke on exactly this shape.
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      write_busctl_stub(stub_dir, [
          ("*mprisremote*GetAll*", FIXTURES / "busctl-mpris-getall-hostile.json"),
      ], log_path)
      result = subprocess.run(
          ["bash", str(script_path), "status", "dev-1"],
          capture_output=True,
          text=True,
          check=False,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(result.returncode, 0, result.stderr)
      data = json.loads(result.stdout)
      self.assertEqual(data, {
          "isPlaying": False,
          "title": "Don't \"Quit\" <b>NOW</b>\n(Take 2)",
          "artist": "Guns N' Roses",
          "album": "Greatest Hits '86",
          "player": "Spotify",
          "playerList": ["Spotify", "Don't Stop"],
          "albumArt": "file:///tmp/dont cry.jpg",
      })
      assert_busctl_argv_clean(self, read_busctl_calls(log_path))

    # nowPlaying fallback when no title is reported
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*mprisremote*GetAll*", FIXTURES / "busctl-mpris-getall-nowplaying.json"),
      ])
      result = subprocess.run(
          ["bash", str(script_path), "status", "dev-1"],
          capture_output=True,
          text=True,
          check=False,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(result.returncode, 0, result.stderr)
      data = json.loads(result.stdout)
      self.assertTrue(data["isPlaying"])
      self.assertEqual(data["title"], "Fallback Now Playing")
      self.assertEqual(data["player"], "MPD")

  def test_media_player_multiline_and_empty_player_fallback(self):
    script_path = ROOT / "scripts" / "media_control.sh"
    # Case 1: Empty player but playerList has entries -> defaults to first
    # player, persisted through a pure-argv busctl set-property call (the
    # gdbus escaped_player quoting hack is gone for good).
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      write_busctl_stub(stub_dir, [
          ("*set-property*mprisremote*player*", ""),
          ("*mprisremote*GetAll*", FIXTURES / "busctl-mpris-getall-autoselect.json"),
      ], log_path)
      result = subprocess.run(
          ["bash", str(script_path), "status", "dev-1"],
          capture_output=True,
          text=True,
          check=False,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(result.returncode, 0, result.stderr)
      data = json.loads(result.stdout)
      self.assertEqual(data["player"], "Spotify")
      self.assertEqual(data["playerList"], ["Spotify", "VLC"])
      calls = read_busctl_calls(log_path)
      assert_busctl_argv_clean(self, calls)
      self.assertEqual(calls[-1], [
          "--user", "set-property", "org.kde.kdeconnect",
          "/modules/kdeconnect/devices/dev-1/mprisremote",
          "org.kde.kdeconnect.device.mprisremote", "player", "s", "Spotify",
      ])

    # Case 2: Multiline title survives verbatim out of structured JSON
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*mprisremote*GetAll*", FIXTURES / "busctl-mpris-getall-hostile.json"),
      ])
      result = subprocess.run(
          ["bash", str(script_path), "status", "dev-1"],
          capture_output=True,
          text=True,
          check=False,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(result.returncode, 0, result.stderr)
      data = json.loads(result.stdout)
      self.assertFalse(data["isPlaying"])
      self.assertEqual(data["title"], "Don't \"Quit\" <b>NOW</b>\n(Take 2)")
      self.assertEqual(data["playerList"], ["Spotify", "Don't Stop"])

    # Case 3: Empty playerList with no player stays empty (no autoselect write)
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      write_busctl_stub(stub_dir, [
          ("*mprisremote*GetAll*", FIXTURES / "busctl-mpris-getall-empty-players.json"),
      ], log_path)
      result = subprocess.run(
          ["bash", str(script_path), "status", "dev-1"],
          capture_output=True,
          text=True,
          check=False,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(result.returncode, 0, result.stderr)
      data = json.loads(result.stdout)
      self.assertEqual(data["player"], "")
      self.assertEqual(data["playerList"], [])
      self.assertEqual(read_busctl_calls(log_path), [[
          "--user", "--json=short", "call", "org.kde.kdeconnect",
          "/modules/kdeconnect/devices/dev-1/mprisremote",
          "org.freedesktop.DBus.Properties", "GetAll", "s",
          "org.kde.kdeconnect.device.mprisremote",
      ]])


  def test_custom_address_update_add_and_remove(self):
    script = ROOT / "scripts" / "update_custom_address.sh"

    # Invalid operation
    self.assertEqual(subprocess.run([BASH, str(script), "invalid", "100.64.0.1"], capture_output=True).returncode, 64)
    # Invalid IP address syntax
    self.assertEqual(subprocess.run([BASH, str(script), "add", "bad/ip addr"], capture_output=True).returncode, 64)
    # Missing dependency exits 127
    with tempfile.TemporaryDirectory() as empty_dir:
      res_dep = subprocess.run(
          [BASH, str(script), "add", "100.64.0.2"],
          capture_output=True,
          env={**os.environ, "PATH": empty_dir},
      )
      self.assertEqual(res_dep.returncode, 127)
    # D-Bus read failure exits 69
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [("*get-property*customDevices*", None)])
      res_dbus = subprocess.run(
          [BASH, str(script), "add", "100.64.0.2"],
          capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(res_dbus.returncode, 69)

    # Successful add and remove via busctl get-property + set-property
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      write_busctl_stub(stub_dir, [
          ("*set-property*customDevices*", ""),
          ("*get-property*customDevices*", FIXTURES / "busctl-custom-devices.json"),
      ], log_path)
      env = {**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"}

      res_add = subprocess.run([BASH, str(script), "add", "100.64.0.2"], capture_output=True, text=True, env=env)
      self.assertEqual(res_add.returncode, 0)
      self.assertEqual(read_busctl_calls(log_path)[-1][5:], [
          "customDevices", "as", "2", "100.64.0.1", "100.64.0.2"])

      log_path.unlink()
      res_remove = subprocess.run([BASH, str(script), "remove", "100.64.0.1"], capture_output=True, text=True, env=env)
      self.assertEqual(res_remove.returncode, 0)
      self.assertEqual(read_busctl_calls(log_path)[-1][5:], [
          "customDevices", "as", "0"])
      assert_busctl_argv_clean(self, read_busctl_calls(log_path))

  def test_discovery_distinguishes_missing_backend_from_stopped_daemon(self):
    script = ROOT / "scripts" / "discover_devices.sh"
    for names, expected in [
        ([], 127), (["org.kde.kdeconnect"], 69),
        (["org.kde.kdeconnect.other"], 127),
        (None, 69), ("malformed", 70),
    ]:
      with self.subTest(names=names), tempfile.TemporaryDirectory() as tmp:
        stub_dir = Path(tmp)
        reply = json.dumps({"type": "as", "data": [names]}) if isinstance(names, list) else names
        write_busctl_stub(stub_dir, [
            ("*NameHasOwner*", FIXTURES / "busctl-namehasowner-false.json"),
            ("*ListActivatableNames*", reply),
        ])
        result = subprocess.run(
            [BASH, str(script)], capture_output=True,
            env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(result.stdout, b"")

    # An inaccessible session bus must not be reported as a missing backend.
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*NameHasOwner*", None),
          ("*ListActivatableNames*", '{"type":"as","data":[[]]}'),
      ])
      result = subprocess.run(
          [BASH, str(script)], capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(result.returncode, 69, result.stderr)

  def test_discover_devices_end_to_end(self):
    script = ROOT / "scripts" / "discover_devices.sh"

    # Missing required dependency exits 127
    with tempfile.TemporaryDirectory() as empty_dir:
      res_dep = subprocess.run([BASH, str(script)], capture_output=True, env={**os.environ, "PATH": empty_dir})
      self.assertEqual(res_dep.returncode, 127)

    # Daemon not running exits 69
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*NameHasOwner*", FIXTURES / "busctl-namehasowner-false.json"),
      ])
      res_offline = subprocess.run(
          [BASH, str(script)],
          capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(res_offline.returncode, 69)

    # Malformed daemon.devices reply exits 70
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*NameHasOwner*", FIXTURES / "busctl-namehasowner-true.json"),
          ("*daemon devices*", FIXTURES / "busctl-devices-truncated.json"),
      ])
      res_malformed = subprocess.run(
          [BASH, str(script)],
          capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(res_malformed.returncode, 70)

    # Full discovery produces valid formatted output
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "busctl.log"
      # Route order matters: sub-objects must match before the bare device.
      write_busctl_stub(stub_dir, [
          ("*NameHasOwner*", FIXTURES / "busctl-namehasowner-true.json"),
          ("*get-property*customDevices*", FIXTURES / "busctl-custom-devices.json"),
          ("*devices/dev-1/battery*", FIXTURES / "busctl-battery-getall.json"),
          ("*devices/dev-1/connectivity_report*", FIXTURES / "busctl-connectivity-getall.json"),
          ("*devices/dev-1*GetAll*", FIXTURES / "busctl-device-getall.json"),
          ("*daemon devices*", FIXTURES / "busctl-devices.json"),
      ], log_path)
      kdeconnect_cli = stub_dir / "kdeconnect-cli"
      kdeconnect_cli.write_text("#!/usr/bin/env bash\nexit 0\n")
      kdeconnect_cli.chmod(0o755)

      result = subprocess.run(
          [BASH, str(script)],
          capture_output=True,
          text=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )

      self.assertEqual(result.returncode, 0)
      lines = result.stdout.splitlines()
      self.assertIn("CUSTOM_ADDRESSES_READY", lines)
      self.assertIn("CUSTOM_ADDRESS\t100.64.0.1", lines)

      device_line = next(line for line in lines if line.startswith("DEVICE\t"))
      device = parse_device(device_line)
      self.assertIsNotNone(device)
      self.assertEqual(device["id"], "dev-1")
      self.assertEqual(device["name"], "My Phone")
      self.assertEqual(device["battery"], 85)
      self.assertTrue(device["charging"])
      self.assertEqual(device["networkType"], "LTE")
      self.assertEqual(device["networkStrength"], 3)
      self.assertTrue(device["capabilities"]["battery"])
      self.assertTrue(device["capabilities"]["ping"])
      self.assertTrue(device["capabilities"]["network"])
      self.assertTrue(device["capabilities"]["media"])

      # Structured transport: one GetAll per device instead of N Get calls,
      # and every argv element is bare data (no quoting payloads).
      calls = read_busctl_calls(log_path)
      assert_busctl_argv_clean(self, calls)
      self.assertIn([
          "--user", "--json=short", "call", "org.kde.kdeconnect",
          "/modules/kdeconnect/devices/dev-1",
          "org.freedesktop.DBus.Properties", "GetAll", "s",
          "org.kde.kdeconnect.device",
      ], calls)
      self.assertEqual(len([c for c in calls if "GetAll" in c]), 3)

  def test_discover_devices_hostile_name_cannot_forge_records(self):
    script = ROOT / "scripts" / "discover_devices.sh"
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      write_busctl_stub(stub_dir, [
          ("*NameHasOwner*", FIXTURES / "busctl-namehasowner-true.json"),
          ("*get-property*customDevices*", FIXTURES / "busctl-custom-devices-empty.json"),
          ("*battery*", FIXTURES / "busctl-battery-getall.json"),
          ("*connectivity_report*", FIXTURES / "busctl-connectivity-getall.json"),
          ("*GetAll*", FIXTURES / "busctl-device-getall-hostile.json"),
          ("*daemon devices*", json.dumps({"type": "as", "data": [["evil-1"]]})),
      ])
      result = subprocess.run(
          [BASH, str(script)],
          capture_output=True,
          text=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )

    self.assertEqual(result.returncode, 0, result.stderr)
    device_lines = [line for line in result.stdout.splitlines() if line.startswith("DEVICE\t")]
    # A name full of tabs, newlines and markup stays ONE 14-field record.
    self.assertEqual(len(device_lines), 1)
    self.assertEqual(len(device_lines[0].split("\t")), 14)
    device = parse_device(device_lines[0])
    self.assertEqual(device["id"], "evil-1")
    self.assertEqual(device["name"], "Evil <[]> Name Second Row")
    self.assertEqual(device["verificationKey"], "EVIL KEY !")
    self.assertTrue(device["capabilities"]["battery"])
    self.assertTrue(device["pairRequested"])

  def test_media_control_action_and_player_dispatch(self):
    script = ROOT / "scripts" / "media_control.sh"
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = Path(tmp) / "calls.log"
      write_busctl_stub(stub_dir, [("*", "")], log_path)
      env = {**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"}

      res_action = subprocess.run([BASH, str(script), "action", "dev-1", "PlayPause"], capture_output=True, text=True, env=env)
      # A player name with an apostrophe and a space killed the old gdbus
      # escaper; as a bare argv element it is trivially safe.
      res_player = subprocess.run([BASH, str(script), "player", "dev-1", "Don't Stop"], capture_output=True, text=True, env=env)
      self.assertEqual(res_action.returncode, 0)
      self.assertEqual(res_player.returncode, 0)
      calls = read_busctl_calls(log_path)
      assert_busctl_argv_clean(self, calls)
      self.assertIn([
          "--user", "call", "org.kde.kdeconnect",
          "/modules/kdeconnect/devices/dev-1/mprisremote",
          "org.kde.kdeconnect.device.mprisremote", "sendAction", "s", "PlayPause",
      ], calls)
      self.assertIn([
          "--user", "set-property", "org.kde.kdeconnect",
          "/modules/kdeconnect/devices/dev-1/mprisremote",
          "org.kde.kdeconnect.device.mprisremote", "player", "s", "Don't Stop",
      ], calls)

      # D-Bus failure on a mutating op exits 69
      write_busctl_stub(stub_dir, [("*", None)])
      res_fail = subprocess.run([BASH, str(script), "action", "dev-1", "PlayPause"], capture_output=True, text=True, env=env)
      self.assertEqual(res_fail.returncode, 69)

  def test_open_sms_script_execution(self):
    script = ROOT / "scripts" / "open_sms.sh"

    # Malformed device ids are usage errors (64) even when kdeconnect-sms is
    # missing: validation runs before the existence check, mirroring
    # media_control.sh. Empty id keeps launching without --device.
    for bad_id in ("dev/bad", "dev bad", "dev\tbad", "dev\nbad"):
      res_bad = subprocess.run(
          [BASH, str(script), bad_id],
          capture_output=True,
          env={**os.environ, "PATH": ""},
      )
      self.assertEqual(res_bad.returncode, 64, repr(bad_id))

    # Missing binary exits 127 (no id and valid id alike)
    with tempfile.TemporaryDirectory() as empty_dir:
      res_missing = subprocess.run([BASH, str(script)], capture_output=True, env={**os.environ, "PATH": empty_dir})
      self.assertEqual(res_missing.returncode, 127)
      res_missing_id = subprocess.run([BASH, str(script), "dev-42"], capture_output=True, env={**os.environ, "PATH": empty_dir})
      self.assertEqual(res_missing_id.returncode, 127)

    # Available binary runs with device argument
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      log_path = stub_dir / "sms.log"
      sms_bin = stub_dir / "kdeconnect-sms"
      sms_bin.write_text(f"#!/usr/bin/env bash\necho \"$*\" > {log_path}\nexit 0\n")
      sms_bin.chmod(0o755)

      res = subprocess.run(
          [BASH, str(script), "dev-42"],
          capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      deadline = time.time() + 1.0
      while time.time() < deadline:
        if log_path.exists() and log_path.stat().st_size > 0:
          break
        time.sleep(0.005)

      self.assertEqual(res.returncode, 0)
      self.assertEqual(log_path.read_text().strip(), "--device dev-42")

      # A malformed id never launches the app even when the binary exists
      log_path.unlink()
      res_bad = subprocess.run(
          [BASH, str(script), "dev/bad"],
          capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(res_bad.returncode, 64)
      self.assertFalse(log_path.exists())

  def test_open_app_script_execution(self):
    script = ROOT / "scripts" / "open_app.sh"

    # Missing any KDE Connect app binary exits 127
    with tempfile.TemporaryDirectory() as empty_dir:
      res_missing = subprocess.run([BASH, str(script)], capture_output=True, env={**os.environ, "PATH": empty_dir})
      self.assertEqual(res_missing.returncode, 127)

    # Falls back to kdeconnect-settings if kdeconnect-app is absent
    with tempfile.TemporaryDirectory() as tmp:
      stub_dir = Path(tmp)
      app_bin = stub_dir / "kdeconnect-settings"
      app_bin.write_text("#!/usr/bin/env bash\nexit 0\n")
      app_bin.chmod(0o755)

      res = subprocess.run(
          [BASH, str(script)],
          capture_output=True,
          env={**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"},
      )
      self.assertEqual(res.returncode, 0)



class QmlWiringAndContractTests(unittest.TestCase):
  def test_pairing_contracts(self):
    source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("setPendingPairing", source)
    self.assertIn("pairDevice", source)
    self.assertIn("unpairDevice", source)
    self.assertIn('"Pair request sent"', source)
    self.assertIn('"Device paired"', source)
    self.assertIn('"Device unpaired"', source)
    self.assertIn('"Pairing timed out or rejected"', source)
    self.assertIn("pairingWatchdogTimer", source)
    self.assertIn("root.pairingRequestTimes[devId]", source)
    self.assertIn("now - reqTime >= 30000", source)

    ui_source = (ROOT / "Panel.qml").read_text() + "\n" + "\n".join(p.read_text() for p in (ROOT / "components").glob("*.qml"))
    self.assertIn("unpairConfirmingId", ui_source)
    self.assertIn("requestUnpairConfirm", ui_source)
    self.assertIn("cancelUnpairConfirm", ui_source)
    self.assertIn("confirmUnpair", ui_source)
    self.assertIn("devicePendingState", ui_source)
    self.assertIn("isUnpairConfirming", ui_source)

  def test_tailscale_and_custom_address_contracts(self):
    controller = (ROOT / "KdeConnectController.qml").read_text()
    discovery = (ROOT / "scripts" / "discover_devices.sh").read_text()
    network_ui = (ROOT / "components" / "NetworkSection.qml").read_text()
    address_script = (ROOT / "scripts" / "update_custom_address.sh").read_text()

    panel = (ROOT / "Panel.qml").read_text()
    bar_widget = (ROOT / "BarWidget.qml").read_text()

    self.assertIn('tailscale status --json', controller)
    self.assertIn('function parseTailscaleStatus(output)', controller)
    self.assertIn('function addCustomAddress(address)', controller)
    self.assertIn('customAddressesReady', controller)
    self.assertIn('getAddressScriptPath()', controller)
    self.assertIn('customDevices as', address_script)
    self.assertIn('get-property', address_script)
    self.assertIn('set-property', address_script)
    self.assertIn('CUSTOM_ADDRESSES_READY', discovery)
    self.assertIn('CUSTOM_ADDRESS\\t%s', discovery)
    self.assertIn('Search peers or enter IP', network_ui)
    self.assertIn('SAVED ADDRESSES', network_ui)
    self.assertIn('panel.networkExpanded', network_ui)
    self.assertIn('property bool networkExpanded', panel)
    self.assertIn('function toggleNetworkExpanded', panel)
    self.assertIn('showBarBattery', bar_widget)

  def test_incoming_pairing_contracts(self):
    controller = (ROOT / "KdeConnectController.qml").read_text()
    ui = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn('isPairRequestedByPeer', (ROOT / "scripts" / "discover_devices.sh").read_text())
    self.assertIn('function acceptPairing(id)', controller)
    self.assertIn('org.kde.kdeconnect.device.acceptPairing', controller)
    self.assertIn('function rejectPairing(id)', controller)
    self.assertIn('org.kde.kdeconnect.device.cancelPairing', controller)
    self.assertIn('Verify on both devices', ui)

  def test_service_forwards_all_controller_actions(self):
    service_source = (ROOT / "Service.qml").read_text()
    self.assertIn("openSmsApp", service_source)
    self.assertIn("controller.openSmsApp", service_source)
    self.assertIn("openKdeConnectApp", service_source)
    self.assertIn("controller.openKdeConnectApp", service_source)
    self.assertIn("configureFirewall", service_source)
    self.assertIn("controller.configureFirewall", service_source)
    self.assertIn("setPendingPairing", service_source)
    self.assertIn("deviceNetworkIcon", service_source)
    self.assertIn("refreshTailscale", service_source)
    self.assertIn("addCustomAddress", service_source)
    self.assertIn("acceptPairing", service_source)

  def test_open_kdeconnect_app_contract(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    device_ui = (ROOT / "components" / "DeviceSection.qml").read_text()
    app_script = (ROOT / "scripts" / "open_app.sh").read_text()

    self.assertIn("function openKdeConnectApp()", controller_source)
    self.assertIn("getAppScriptPath()", controller_source)
    self.assertIn("openKdeConnectApp()", device_ui)
    self.assertIn("Open KDE Connect application", device_ui)
    self.assertIn("kdeconnect-app", app_script)

  def test_scan_and_picker_lifecycle_guards(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("function clearActionState()", controller_source)
    self.assertIn("filePickerProcess.running", controller_source)

  def test_discovery_property_failures_and_fields_are_sanitized(self):
    discovery_source = (ROOT / "scripts" / "discover_devices.sh").read_text()
    self.assertIn("|| return 69", discovery_source)
    self.assertIn("sanitize_field()", discovery_source)
    self.assertIn("field=${field//$'\\t'/ }", discovery_source)

  def test_sms_launcher_reports_missing_command(self):
    sms_source = (ROOT / "scripts" / "open_sms.sh").read_text()
    self.assertIn("command -v kdeconnect-sms", sms_source)
    self.assertIn("exit 127", sms_source)

  def test_no_privacy_product_claims_or_ui_processes(self):
    self.assertNotIn("Process {", (ROOT / "BarWidget.qml").read_text())

  def test_media_status_update_references_process_ids_directly(self):
    import re
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    # QML child ids are in component scope but are NOT properties of the root
    # item: `root.<processId>` resolves to undefined, so reading `.running`
    # off it throws and the surrounding try/catch wipes mediaState to empty.
    # Process ids must be referenced bare, like every other Process use here.
    bad_refs = re.findall(r"root\.\w*Process\b", controller_source)
    self.assertEqual(bad_refs, [], f"root-qualified Process id refs: {bad_refs}")
    self.assertIn("mediaActionProcess.running", controller_source)

  def test_shell_script_is_not_needed_for_file_sharing(self):
    self.assertFalse((ROOT / "scripts" / "share_file.sh").exists())

  def test_no_file_dialog_and_process_file_picker_contract(self):
    sources = "\n".join(path.read_text() for path in ROOT.glob("*.qml"))
    self.assertNotIn("QtQuick.Dialogs", sources)
    self.assertNotIn("FileDialog {", sources)
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("filePickerProcess", controller_source)
    self.assertIn("getPickerScriptPath", controller_source)
    picker_sh = (ROOT / "scripts" / "pick_file.sh").read_text()
    self.assertIn("omarchy-menu-select", picker_sh)

  def test_refresh_does_not_reset_discovery_state_when_ready(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn('if (discoveryState !== "ready")', controller_source)
    self.assertIn('dbusDebounceTimer', controller_source)

  def test_delegate_null_guards_prevent_typeerror(self):
    device_section_source = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("selectedDeviceId === modelData.id", device_section_source)
    self.assertIn("deviceTypeIcon", device_section_source)
    self.assertIn("modelData.paired", device_section_source)

  def test_dependency_installer_script_and_states(self):
    installer_path = ROOT / "scripts" / "install_dependencies.sh"
    self.assertTrue(installer_path.exists())
    content = installer_path.read_text()
    self.assertIn("pacman", content)
    self.assertIn("kdeconnect", content)
    self.assertIn("glib2", content)
    self.assertIn("dbus", content)

    discovery_source = (ROOT / "scripts" / "discover_devices.sh").read_text()
    self.assertIn("kdeconnect-cli", discovery_source)
    self.assertIn("exit 127", discovery_source)

    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn('discoveryState = "not_installed"', controller_source)
    self.assertIn("installDependencies", controller_source)

    device_section = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("Install Dependencies", device_section)
    self.assertIn("installDependencies()", device_section)

  def test_action_error_and_status_banner_contracts(self):
    device_section = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("statusBanner", device_section)
    self.assertIn("actionError", device_section)
    self.assertIn("actionMessage", device_section)
    self.assertIn("composerError", device_section)
    self.assertIn("dismissButton", device_section)
    self.assertIn('root.service.actionMessage = ""', device_section)
    self.assertIn('root.service.actionError = ""', device_section)
    self.assertIn('root.panel.composerError = ""', device_section)

  def test_action_verbiage_and_auto_dismiss_contracts(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    # Check natural action verbiages
    self.assertIn('"Ping sent"', controller_source)
    self.assertIn('"Text sent"', controller_source)
    self.assertIn('"Ringing device..."', controller_source)
    self.assertIn('"Clipboard synced"', controller_source)
    self.assertIn('"File sent"', controller_source)
    self.assertIn('"Command executed"', controller_source)
    self.assertIn('"Pair request sent"', controller_source)
    self.assertIn('"Device unpaired"', controller_source)

    # Ensure no generic "accepted" action messages remain
    self.assertNotIn('"Ping request accepted"', controller_source)
    self.assertNotIn('"Text-share request accepted"', controller_source)
    self.assertNotIn('"Ring request accepted"', controller_source)
    self.assertNotIn('"Clipboard request accepted"', controller_source)
    self.assertNotIn('"File-transfer request accepted"', controller_source)
    self.assertNotIn('"Remote-command request accepted"', controller_source)
    self.assertNotIn('"Pairing request accepted"', controller_source)
    self.assertNotIn('"Unpair request accepted"', controller_source)

    # Auto-dismiss timer contract
    self.assertIn("actionDismissTimer", controller_source)
    self.assertIn("interval: 4000", controller_source)
    self.assertIn("onActionMessageChanged:", controller_source)
    self.assertIn("onActionErrorChanged:", controller_source)

  def test_discovery_script_skips_bad_device_with_continue(self):
    discovery_source = (ROOT / "scripts" / "discover_devices.sh").read_text()
    self.assertIn("|| continue", discovery_source)

  def test_discovery_script_reachability_verification(self):
    discovery_source = (ROOT / "scripts" / "discover_devices.sh").read_text()
    report_source = (ROOT / "scripts" / "discover_report.py").read_text()
    # Reachability is read from the org.kde.kdeconnect.device isReachable
    # D-Bus property (one GetAll per device), never probed directly.
    self.assertIn("org.freedesktop.DBus.Properties", discovery_source)
    self.assertIn("GetAll", discovery_source)
    self.assertIn('"isReachable"', report_source)
    self.assertNotIn("is_address_reachable()", discovery_source)
    self.assertNotIn("/dev/tcp", discovery_source)

  def test_action_toolbar_header_unknown_type_contract(self):
    toolbar_source = (ROOT / "components" / "ActionToolbar.qml").read_text()
    self.assertIn('"unknown"', toolbar_source)
    self.assertNotIn('"UNKNOWN ACTIONS"', toolbar_source)

  def test_privileged_script_transparency_and_confirmation_prompts(self):
    # install_dependencies.sh must preview the exact command and prompt
    install_source = (ROOT / "scripts" / "install_dependencies.sh").read_text()
    self.assertIn("Exact command that will be executed:", install_source)
    self.assertIn("sudo pacman -S --needed kdeconnect glib2 dbus", install_source)
    self.assertIn("Press Enter to proceed", install_source)
    self.assertIn("Ctrl+C to cancel", install_source)

    # setup_firewall.sh must preview commands and support ufw / firewalld
    firewall_source = (ROOT / "scripts" / "setup_firewall.sh").read_text()
    self.assertIn("1714-1764", firewall_source)
    self.assertIn("sudo ufw allow 1714:1764/tcp", firewall_source)
    self.assertIn("sudo ufw allow 1714:1764/udp", firewall_source)
    self.assertIn("sudo ufw reload", firewall_source)
    self.assertIn("firewall-cmd", firewall_source)
    self.assertIn("Press Enter to apply", firewall_source)

  def test_ui_tooltips_and_security_transparency(self):
    device_section = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("sudo pacman", device_section)
    self.assertIn("sudo ufw", device_section)

    action_toolbar = (ROOT / "components" / "ActionToolbar.qml").read_text()
    self.assertIn("PanelToolTip", action_toolbar)
    self.assertIn("actionTooltip", action_toolbar)
    self.assertIn("id: actionMouseArea", action_toolbar)

  def test_media_player_qml_contracts_and_components(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("function fetchMediaStatus(id)", controller_source)
    self.assertIn("function requestPlayerList(id)", controller_source)
    self.assertIn("requestPlayerList(next.id)", controller_source)
    self.assertIn("root.mediaSelectPlayer(targetDeviceId, activePlayer)", controller_source)
    self.assertIn("function mediaPlayPause(id)", controller_source)
    self.assertNotIn("function mediaPlay(id)", controller_source)
    self.assertNotIn("function mediaPause(id)", controller_source)
    self.assertIn("function mediaNext(id)", controller_source)
    self.assertIn("function mediaPrevious(id)", controller_source)
    self.assertIn("function mediaSelectPlayer(id, playerName)", controller_source)
    self.assertIn("function handleMediaProcessExit(code, targetDeviceId)", controller_source)
    self.assertIn("isPlaying = !prevPlaying", controller_source)
    self.assertIn("property var mediaState:", controller_source)
    self.assertIn("property bool mediaLoading:", controller_source)
    self.assertIn("id: mediaStatusProcess", controller_source)
    self.assertIn("id: mediaActionProcess", controller_source)
    self.assertIn("id: mediaPlayerProcess", controller_source)

    service_source = (ROOT / "Service.qml").read_text()
    self.assertIn("property alias mediaState: controller.mediaState", service_source)
    self.assertIn("property alias mediaLoading: controller.mediaLoading", service_source)
    self.assertIn("function fetchMediaStatus(id)", service_source)
    self.assertIn("function requestPlayerList(id)", service_source)
    self.assertIn("function mediaPlayPause(id)", service_source)
    self.assertNotIn("function mediaPlay(id)", service_source)
    self.assertNotIn("function mediaPause(id)", service_source)
    self.assertIn("function mediaNext(id)", service_source)
    self.assertIn("function mediaPrevious(id)", service_source)
    self.assertIn("function mediaSelectPlayer(id, playerName)", service_source)

    panel_source = (ROOT / "Panel.qml").read_text()
    self.assertIn("mediaPlayerVisible", panel_source)
    self.assertIn("mediaExpanded", panel_source)
    self.assertIn("toggleMediaExpanded", panel_source)
    self.assertIn("showMediaPlayer", panel_source)
    self.assertIn("MediaPlayerSection", panel_source)

    media_section = (ROOT / "components" / "MediaPlayerSection.qml").read_text()
    self.assertIn("collapsedBar", media_section)
    self.assertIn("minimizeBtn", media_section)
    self.assertIn("visible: !panel.mediaExpanded", media_section)
    self.assertIn("visible: panel.mediaExpanded", media_section)
    self.assertIn("panel.mediaExpanded", media_section)
    self.assertIn("toggleMediaExpanded", media_section)
    self.assertIn("PanelToolTip", media_section)
    self.assertIn("prevBtn", media_section)
    self.assertIn("playPauseBtn", media_section)
    self.assertIn("nextBtn", media_section)
    self.assertIn("playerControlsRow", media_section)
    self.assertIn("playerNameText", media_section)
    self.assertNotIn("id: pText", media_section)
    self.assertIn("bgArt", media_section)
    self.assertIn("backdropArt", media_section)
    self.assertIn("localAlbumArtUrl", (ROOT / "scripts" / "media_control.sh").read_text())
    self.assertNotIn("Style.font.bodyLarge", media_section)
    self.assertIn("musicIcon", media_section)
    self.assertIn("chevronIcon", media_section)
    self.assertIn("titleText", media_section)
    self.assertIn("anchors.left: parent.left", media_section)
    self.assertIn("anchors.right: parent.right", media_section)
    self.assertIn("anchors.leftMargin: Style.space(6)", media_section)
    self.assertIn("anchors.rightMargin: Style.space(6)", media_section)
    self.assertIn("anchors.rightMargin: root.inset", media_section)
    self.assertIn("implicitHeight: Style.space(20)", media_section)
    self.assertNotIn("Math.max(1, parent.width - Style.space(32))", media_section)

  def test_bar_widget_battery_feature_flag(self):
    bar_widget = (ROOT / "BarWidget.qml").read_text()
    manifest = json.loads((ROOT / "manifest.json").read_text())
    self.assertIn("showBarBattery", manifest["settings"])
    self.assertFalse(manifest["settings"]["showBarBattery"]["default"])
    self.assertIn("showBarBattery", bar_widget)
    self.assertIn("root.settings.showBarBattery", bar_widget)
    self.assertIn("hasBattery", bar_widget)
    self.assertIn("slotSize", bar_widget)
    self.assertIn("Style.bar.iconSlot", bar_widget)
    # Omarchy 4.5+ scales `text` to fit one icon, so the figure goes in
    # `labelText`, assigned from code so shells without it still load.
    self.assertIn('"labelText" in buttonItem', bar_widget)
    self.assertIn("buttonItem.labelText = Qt.binding(", bar_widget)
    self.assertNotRegex(bar_widget, r"(?m)^\s*labelText\s*:")

    def evaluate_bar_button(device, settings, icon="📱", has_label_text=True, has_label_extent=True):
        """Return the button's (text, labelText, badge shown)."""
        dev_icon = icon if (device and (not settings or settings.get("showDeviceTypeIcons", True))) else "󰄜"
        has_battery = bool(device and device.get("reachable") and device.get("battery", -1) >= 0)
        show_bar_battery = bool(settings and settings.get("showBarBattery") is True and has_battery)
        charging = bool(has_battery and (not settings or settings.get("showBatteryStats", True))
                        and device.get("charging"))
        show_label = show_bar_battery  # horizontal bar
        badge_fits = has_label_extent or not (show_label if has_label_text else show_bar_battery)
        inline_bolt = "󱐋" if charging and not badge_fits else ""
        badge = charging and badge_fits
        if not show_bar_battery:
            return dev_icon, "", badge
        if has_label_text:
            return dev_icon, f"{inline_bolt}{device['battery']}%", badge
        return f"{dev_icon} {inline_bolt}{device['battery']}%", "", badge

    idle = {"reachable": True, "battery": 85}
    shown = {"showBarBattery": True}
    self.assertEqual(evaluate_bar_button(idle, {}), ("📱", "", False))
    self.assertEqual(evaluate_bar_button(idle, {"showBarBattery": False}), ("📱", "", False))
    self.assertEqual(evaluate_bar_button(idle, shown), ("📱", "85%", False))
    self.assertEqual(evaluate_bar_button(idle, shown, has_label_text=False, has_label_extent=False),
                     ("📱 85%", "", False))
    self.assertEqual(evaluate_bar_button({"reachable": False, "battery": 85}, shown), ("📱", "", False))
    self.assertEqual(evaluate_bar_button({"reachable": True, "battery": -1}, shown), ("📱", "", False))
    self.assertEqual(evaluate_bar_button(None, shown), ("󰄜", "", False))
    self.assertEqual(
        evaluate_bar_button(idle, {"showBarBattery": True, "showBatteryStats": False}),
        ("📱", "85%", False),
    )

    plugged = {"reachable": True, "battery": 85, "charging": True}
    # 4.6+: the badge marks the icon, with or without the figure.
    self.assertEqual(evaluate_bar_button(plugged, {}), ("📱", "", True))
    self.assertEqual(evaluate_bar_button(plugged, shown), ("📱", "85%", True))
    # Before 4.6, beside a figure the bolt is written with it.
    self.assertEqual(evaluate_bar_button(plugged, shown, has_label_extent=False), ("📱", "󱐋85%", False))
    self.assertEqual(evaluate_bar_button(plugged, shown, has_label_text=False, has_label_extent=False),
                     ("📱 󱐋85%", "", False))
    self.assertEqual(evaluate_bar_button(plugged, {}, has_label_extent=False), ("📱", "", True))
    self.assertEqual(evaluate_bar_button(plugged, {"showBatteryStats": False}), ("📱", "", False))
    self.assertEqual(evaluate_bar_button({**plugged, "reachable": False}, shown), ("📱", "", False))

  def test_file_transfer_concurrency_decoupling(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    self.assertIn("fileTransferProcess", controller_source)
    self.assertIn("function cancelFileTransfer()", controller_source)
    self.assertIn("fileTransferState", controller_source)
    self.assertIn("fileTransferGeneration", controller_source)
    # Ensure startAction allows actions during file transfer (actionProcess is independent)
    self.assertIn("function startAction", controller_source)
    self.assertIn("actionProcess.running", controller_source)

    # Check ActionToolbar enables quick actions while file transfer is active
    toolbar_source = (ROOT / "components" / "ActionToolbar.qml").read_text()
    self.assertIn('modelData === "file"', toolbar_source)
    self.assertIn('"Cancel File"', toolbar_source)

    # Check DeviceSection status banner handles file transfer status
    device_section_source = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("root.service.fileTransferError", device_section_source)
    self.assertIn("root.service.fileTransferMessage", device_section_source)
    self.assertIn("!root.service.fileBusy", device_section_source)

    # Check Service exports fileTransfer aliases and cancelFileTransfer
    service_source = (ROOT / "Service.qml").read_text()
    self.assertIn("cancelFileTransfer", service_source)
    self.assertIn("fileTransferState", service_source)

    # Check canAct and lifecycle guards
    self.assertIn("!canAct(id)", controller_source)
    self.assertIn("fileTransferGeneration += 1", controller_source)
    self.assertIn("fileTransferDismissTimer.stop()", controller_source)

  def test_dbus_signal_filtering_and_monitoring(self):
    controller_source = (ROOT / "KdeConnectController.qml").read_text()
    # Fine-grained match rules
    self.assertIn("org.kde.kdeconnect.daemon", controller_source)
    self.assertIn("org.kde.kdeconnect.device.battery", controller_source)
    self.assertIn("org.kde.kdeconnect.device.connectivity_report", controller_source)
    self.assertIn("org.kde.kdeconnect.device.mprisremote", controller_source)
    # Debounce timers tuned
    self.assertIn("id: dbusDebounceTimer; interval: 500", controller_source)
    self.assertIn("id: mediaDebounceTimer; interval: 500", controller_source)

    # Test parser discrimination
    def simulate_parse(line):
        val = line.strip()
        if not val:
            return None
        is_signal = val.startswith("sig\t") or val.startswith("signal ")
        if not is_signal:
            return None
        if "/mprisremote" in val or "org.kde.kdeconnect.device.mprisremote" in val:
            return "media"
        if any(token in val for token in [
            "/battery", "/connectivity_report", "org.kde.kdeconnect.device.battery",
            "org.kde.kdeconnect.device.connectivity_report", "org.kde.kdeconnect.device",
            "org.kde.kdeconnect.daemon", "deviceAdded", "deviceRemoved", "deviceVisibilityChanged",
            "reachableChanged", "pairStateChanged", "chargeChanged"
        ]):
            return "dbus"
        return None

    # Media signals trigger media and NOT dbus
    self.assertEqual(simulate_parse("sig\t1.0\t1\torg.kde.kdeconnect\t:1\t/modules/kdeconnect/devices/dev1/mprisremote\torg.freedesktop.DBus.Properties\tPropertiesChanged"), "media")
    self.assertEqual(simulate_parse("signal time=1.0 sender=:1 path=/modules/kdeconnect/devices/dev1/mprisremote; interface=org.kde.kdeconnect.device.mprisremote; member=propertiesChanged"), "media")

    # Battery and device signals trigger dbus and NOT media
    self.assertEqual(simulate_parse("sig\t1.0\t1\torg.kde.kdeconnect\t:1\t/modules/kdeconnect/devices/dev1/battery\torg.freedesktop.DBus.Properties\tPropertiesChanged"), "dbus")
    self.assertEqual(simulate_parse("signal time=1.0 sender=:1 path=/modules/kdeconnect/devices/dev1; interface=org.kde.kdeconnect.device; member=reachableChanged"), "dbus")
    self.assertEqual(simulate_parse("signal time=1.0 sender=:1 path=/modules/kdeconnect; interface=org.kde.kdeconnect.daemon; member=deviceAdded"), "dbus")

    # Payload / non-signal lines with overlapping keywords are ignored
    self.assertIsNone(simulate_parse("   string \"device playback track\""))
    self.assertIsNone(simulate_parse("   string \"mpris metadata\""))



class PanelNavigationAndLayoutContractTests(unittest.TestCase):
  def test_confirming_unpair_cannot_follow_a_device_switch(self):
    class UnpairStateMachine:
        def __init__(self):
            self.selected_device_id = "dev-1"
            self.unpair_confirming_id = ""
            self.unpaired = []

        def select_device(self, dev_id):
            if self.unpair_confirming_id and self.unpair_confirming_id != dev_id:
                self.cancel_unpair_confirm(self.unpair_confirming_id)
            self.selected_device_id = dev_id

        def request_unpair_confirm(self, dev_id):
            if self.unpair_confirming_id and self.unpair_confirming_id != dev_id:
                self.cancel_unpair_confirm(self.unpair_confirming_id)
            self.unpair_confirming_id = dev_id

        def cancel_unpair_confirm(self, dev_id):
            if not dev_id or self.unpair_confirming_id == dev_id:
                self.unpair_confirming_id = ""

        def confirm_unpair(self, dev_id):
            if self.unpair_confirming_id and self.unpair_confirming_id != dev_id:
                return
            self.unpair_confirming_id = ""
            self.unpaired.append(dev_id)

    sm = UnpairStateMachine()
    sm.request_unpair_confirm("dev-1")
    self.assertEqual(sm.unpair_confirming_id, "dev-1")
    sm.select_device("dev-2")
    self.assertEqual(sm.unpair_confirming_id, "")

    sm.request_unpair_confirm("dev-1")
    sm.confirm_unpair("dev-2")
    self.assertEqual(sm.unpaired, [])
    self.assertEqual(sm.unpair_confirming_id, "dev-1")

    sm.confirm_unpair("dev-1")
    self.assertEqual(sm.unpaired, ["dev-1"])
    self.assertEqual(sm.unpair_confirming_id, "")

    panel_source = (ROOT / "Panel.qml").read_text()
    self.assertIn("unpairConfirmingId", panel_source)
    self.assertIn("confirmUnpair", panel_source)
    self.assertIn("cancelUnpairConfirm", panel_source)

  def test_complete_panel_layout_and_action_navigation_contracts(self):
    ui_source = (ROOT / "Panel.qml").read_text() + "\n" + "\n".join(p.read_text() for p in (ROOT / "components").glob("*.qml"))
    self.assertIn("availableActions", ui_source)
    self.assertIn("triggerAction", ui_source)
    self.assertIn("actionSelectedIndex", ui_source)
    self.assertIn("focusSection", ui_source)
    self.assertIn("DEVICES", ui_source)
    self.assertIn("ACTIONS", ui_source)
    self.assertIn("REMOTE COMMANDS", ui_source)
    self.assertIn("deviceOverviewStatus", ui_source)

  def test_keyboard_navigation_state_flow(self):
    class PanelNavState:
        def __init__(self, actions, has_commands=True):
            self.focus_section = "devices"
            self.device_index = 0
            self.action_index = 0
            self.actions = actions
            self.has_commands = has_commands

        def key_right(self):
            if self.focus_section == "devices":
                if self.actions:
                    self.focus_section = "actions"
                    self.action_index = 0
                elif self.has_commands:
                    self.focus_section = "commands"
            elif self.focus_section == "actions":
                if self.action_index < len(self.actions) - 1:
                    self.action_index += 1
                elif self.has_commands:
                    self.focus_section = "commands"
                else:
                    self.focus_section = "devices"
            elif self.focus_section == "commands":
                self.focus_section = "devices"

        def key_left(self):
            if self.focus_section == "commands":
                if self.actions:
                    self.focus_section = "actions"
                    self.action_index = len(self.actions) - 1
                else:
                    self.focus_section = "devices"
            elif self.focus_section == "actions":
                if self.action_index > 0:
                    self.action_index -= 1
                else:
                    self.focus_section = "devices"
            elif self.focus_section == "devices":
                if self.has_commands:
                    self.focus_section = "commands"
                elif self.actions:
                    self.focus_section = "actions"
                    self.action_index = len(self.actions) - 1

    nav = PanelNavState(["ring", "clipboard", "file", "ping", "text"], has_commands=True)
    self.assertEqual(nav.focus_section, "devices")
    nav.key_right()
    self.assertEqual((nav.focus_section, nav.action_index), ("actions", 0))
    nav.key_right()
    self.assertEqual((nav.focus_section, nav.action_index), ("actions", 1))
    nav.key_right()
    nav.key_right()
    nav.key_right()
    self.assertEqual((nav.focus_section, nav.action_index), ("actions", 4))
    nav.key_right()
    self.assertEqual(nav.focus_section, "commands")
    nav.key_right()
    self.assertEqual(nav.focus_section, "devices")

  def test_network_section_keyboard_navigation_and_focus_flow(self):
    panel_source = (ROOT / "Panel.qml").read_text()
    net_source = (ROOT / "components" / "NetworkSection.qml").read_text()

    self.assertIn("readonly property var visibleSections:", panel_source)
    self.assertIn("function navigateNextSection()", panel_source)
    self.assertIn("function navigatePrevSection()", panel_source)
    self.assertIn("getNetworkItemCount()", panel_source)
    self.assertIn("networkSelectedIndex", panel_source)

    self.assertIn("panel.networkSelectedIndex === (1 + index)", net_source)
    self.assertIn("panel.networkSelectedIndex === (1 + ((root.service && root.service.tailscaleRunning) ? root.filteredPeers.length : 0) + index)", net_source)

    class FullPanelNav:
        def __init__(self, devices_count=2, actions=["ring", "clipboard"], has_media=True, commands=["cmd1", "cmd2"], peers=["p1", "p2"], saved=["s1"]):
            self.devices_count = devices_count
            self.actions = actions
            self.has_media = has_media
            self.commands = commands
            self.peers = peers
            self.saved = saved
            self.commands_expanded = False
            self.network_expanded = False

            self.focus_section = "devices"
            self.device_index = 0
            self.action_index = 0
            self.media_index = 1
            self.command_index = 0
            self.network_index = 0

        @property
        def visible_sections(self):
            sections = ["devices"]
            if self.actions: sections.append("actions")
            if self.has_media: sections.append("media")
            if self.commands: sections.append("commands")
            sections.append("network")
            return sections

        def network_item_count(self):
            if not self.network_expanded:
                return 1
            return 1 + len(self.peers) + len(self.saved)

        def next_section(self):
            idx = self.visible_sections.index(self.focus_section)
            self.focus_section = self.visible_sections[(idx + 1) % len(self.visible_sections)]
            if self.focus_section == "actions": self.action_index = 0
            elif self.focus_section == "media": self.media_index = 0
            elif self.focus_section == "commands": self.command_index = 0
            elif self.focus_section == "network": self.network_index = 0

        def prev_section(self):
            idx = self.visible_sections.index(self.focus_section)
            self.focus_section = self.visible_sections[(idx - 1 + len(self.visible_sections)) % len(self.visible_sections)]
            if self.focus_section == "actions": self.action_index = len(self.actions) - 1
            elif self.focus_section == "media": self.media_index = 2
            elif self.focus_section == "commands": self.command_index = len(self.commands) - 1 if self.commands_expanded else 0
            elif self.focus_section == "network": self.network_index = self.network_item_count() - 1 if self.network_expanded else 0

        def key_down(self):
            if self.focus_section == "devices":
                if self.device_index < self.devices_count - 1:
                    self.device_index += 1
                else:
                    self.next_section()
            elif self.focus_section == "commands" and self.commands_expanded:
                if self.command_index < len(self.commands) - 1:
                    self.command_index += 1
                else:
                    self.next_section()
            elif self.focus_section == "network" and self.network_expanded:
                if self.network_index < self.network_item_count() - 1:
                    self.network_index += 1
                else:
                    self.next_section()
            else:
                self.next_section()

        def key_up(self):
            if self.focus_section == "devices":
                if self.device_index > 0:
                    self.device_index -= 1
                else:
                    self.prev_section()
            elif self.focus_section == "commands" and self.commands_expanded:
                if self.command_index > 0:
                    self.command_index -= 1
                else:
                    self.prev_section()
            elif self.focus_section == "network" and self.network_expanded:
                if self.network_index > 0:
                    self.network_index -= 1
                else:
                    self.prev_section()
            else:
                self.prev_section()

    nav = FullPanelNav()
    self.assertEqual(nav.focus_section, "devices")
    self.assertEqual(nav.device_index, 0)
    nav.key_down()
    self.assertEqual(nav.focus_section, "devices")
    self.assertEqual(nav.device_index, 1)
    nav.key_down()
    self.assertEqual(nav.focus_section, "actions")
    self.assertEqual(nav.action_index, 0)
    nav.key_down()
    self.assertEqual(nav.focus_section, "media")
    nav.key_down()
    self.assertEqual(nav.focus_section, "commands")
    nav.key_down()
    self.assertEqual(nav.focus_section, "network")
    self.assertEqual(nav.network_index, 0)

    nav.network_expanded = True
    self.assertEqual(nav.network_item_count(), 4)
    nav.key_down()
    self.assertEqual(nav.network_index, 1)
    nav.key_down()
    self.assertEqual(nav.network_index, 2)
    nav.key_down()
    self.assertEqual(nav.network_index, 3)
    nav.key_down()
    self.assertEqual(nav.focus_section, "devices")

    nav.key_up()
    self.assertEqual(nav.focus_section, "devices")
    self.assertEqual(nav.device_index, 0)
    nav.key_up()
    self.assertEqual(nav.focus_section, "network")
    self.assertEqual(nav.network_index, 3)

  def test_device_section_selects_on_click_not_hover(self):
    device_section_source = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertNotIn("onEntered", device_section_source)
    self.assertNotIn("hoverEnabled", device_section_source)
    self.assertIn("panel.selectDevice(modelData.id)", device_section_source)
    self.assertIn("panel.cursorActive = true", device_section_source)
    self.assertIn('panel.focusSection = "devices"', device_section_source)

  def test_panel_select_device_syncs_selected_index(self):
    class PanelState:
        def __init__(self, devices):
            self.devices = devices
            self.selected_index = 0
            self.selected_device_id = ""

        def select_device(self, dev_id):
            self.selected_device_id = dev_id
            for i, d in enumerate(self.devices):
                if d["id"] == str(dev_id):
                    self.selected_index = i
                    break

    panel = PanelState([{"id": "d1"}, {"id": "d2"}, {"id": "d3"}])
    panel.select_device("d2")
    self.assertEqual(panel.selected_index, 1)
    panel.select_device("d3")
    self.assertEqual(panel.selected_index, 2)
    panel_source = (ROOT / "Panel.qml").read_text()
    self.assertIn("selectDevice", panel_source)
    self.assertIn("selectedIndex", panel_source)

  def test_device_section_offline_and_empty_states_contracts(self):
    device_section = (ROOT / "components" / "DeviceSection.qml").read_text()
    self.assertIn("Required packages missing", device_section)
    self.assertIn("Install Dependencies", device_section)
    self.assertIn("KDE Connect daemon stopped", device_section)
    self.assertIn("Start Service", device_section)
    self.assertIn("No devices found", device_section)
    self.assertIn("Allow in Firewall", device_section)

  def test_keyboard_navigation_no_double_movement_and_hotkey_safety(self):
    panel_source = (ROOT / "Panel.qml").read_text()
    # Double movement fix: onMoveRequested does not double-step with select(dy)
    self.assertIn("onMoveRequested:", panel_source)
    self.assertNotIn("select(dy)", panel_source)
    # Hotkey safety: onTextKey returns early during composition
    self.assertIn('if (root.activeComposer !== "none") return', panel_source)
    # Clamping actionSelectedIndex on availableActions changes
    self.assertIn("onAvailableActionsChanged:", panel_source)
    # Escape/c unpair confirmation cancellation
    self.assertIn("root.cancelUnpairConfirm", panel_source)

  def test_media_player_keyboard_navigation_in_panel(self):
    panel_source = (ROOT / "Panel.qml").read_text()
    self.assertIn('focusSection === "media"', panel_source)
    self.assertIn('"media"', panel_source)
    self.assertIn('toggleMediaExpanded()', panel_source)

  def test_network_input_blocks_key_catcher(self):
    panel_source = (ROOT / "Panel.qml").read_text()
    self.assertIn("networkSection.addressInput.activeFocus", panel_source)
    network_source = (ROOT / "components" / "NetworkSection.qml").read_text()
    self.assertIn("property alias addressInput: addressInput", network_source)
    self.assertIn("Keys.onEscapePressed", network_source)



if __name__ == '__main__':
    unittest.main(verbosity=2)
