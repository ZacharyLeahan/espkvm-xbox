# SPDX-License-Identifier: Apache-2.0
import hmac
import struct
import unittest
from unittest.mock import Mock, patch

import xbox

KEY = bytes(range(32))
FOUND = {p: (f"192.0.2.{i}", i, True) for i, p in enumerate(xbox.SAVED, 1)}


class CompanionTests(unittest.TestCase):
    def test_hello(self):
        raw = struct.pack("<4sBB2xIII6s22x", b"X3P1", 1, 1, 5, 123, 0, xbox.SAVED["p1"])
        packet = raw + hmac.digest(KEY, raw, "sha256")
        self.assertEqual(xbox.hello(packet, KEY), ("p1", 123, True))
        self.assertIsNone(xbox.hello(packet, bytes(32)))
        self.assertIsNone(xbox.hello(packet[:-1], KEY))

    def test_xid(self):
        self.assertEqual(xbox.report("up+rs+a+lt=0.5+leftstick=-1,1+rightstick=0.5,0"),
                         bytes.fromhex("00148100 ff000000 00008000 0080ff7f 00400000"))
        for invalid in ("rt=2", "up=0", "leftstick=nan,0", "rightstick=1,-2", "bad"):
            with self.assertRaises(ValueError):
                xbox.report(invalid)

    def test_four_routes(self):
        sock = Mock()
        states = {p: xbox.report(b) for p, b in zip(FOUND, "abxy")}
        xbox.transmit(sock, KEY, FOUND, states, 40)
        for p, (ip, boot, _) in FOUND.items():
            packets = [call.args[0] for call in sock.sendto.call_args_list
                       if call.args[1] == (ip, 3334)]
            self.assertGreater(len(packets), 3)
            for seq, pkt in enumerate(packets, 1):
                self.assertEqual(len(pkt), 80)
                self.assertEqual(pkt[48:], hmac.digest(KEY, pkt[:48], "sha256"))
                self.assertEqual(pkt[:6], b"X3P1\x02\x00")
                self.assertEqual(int.from_bytes(pkt[8:12], "little"), seq)
                self.assertEqual(int.from_bytes(pkt[16:20], "little"), boot)
                self.assertEqual(pkt[20:26], xbox.SAVED[p])
                self.assertEqual(pkt[28:48], states[p] if seq <= len(packets)-3 else xbox.NEUTRAL)

    def test_interrupted_release(self):
        sock = Mock()
        with patch("xbox.time.sleep", side_effect=[KeyboardInterrupt, None, None, None]):
            with self.assertRaises(KeyboardInterrupt):
                xbox.transmit(sock, KEY, FOUND, {"p1": xbox.report("a")}, 1000)
        self.assertEqual(sock.sendto.call_args.args[0][28:48], xbox.NEUTRAL)

    def test_calibration(self):
        reboot = dict(FOUND, p4=("192.0.2.99", 99, True))
        self.assertEqual(xbox.changed_receiver(FOUND, reboot, ""), "4")
        for after, assigned in [(FOUND, ""), (reboot, "4"), (dict(reboot, p2=FOUND["p1"]), "")]:
            with self.assertRaises(ValueError):
                xbox.changed_receiver(FOUND, after, assigned)

    def test_busy_receiver_blocks_group(self):
        stats = dict(zip(("USB host", "XID open", "suspended", "held", "routing",
                          "P4 reports", "host consumed"),
                         ("configured", "yes", "no", "-", "waiting", "2", "3")))
        self.assertTrue(xbox.ready(FOUND["p1"], stats))
        group = {p: stats.copy() for p in FOUND}
        group["p3"]["routing"] = "active"
        with (patch("xbox.pairing", return_value=KEY),
              patch("xbox.discover", return_value=FOUND),
              patch("xbox.inspect_all", return_value=group),
              patch("xbox.transmit") as send,
              patch("builtins.print")):
            self.assertFalse(xbox.controllers(Mock(), {p: xbox.report("a") for p in FOUND}))
            send.assert_not_called()

    def test_remapped_hello(self):
        mac = xbox.SAVED["p4"]
        raw = struct.pack("<4sBB2xIII6s22x", b"X3P1", 1, 1, 5, 123, 0, mac)
        with patch.dict(xbox.PLAYERS, p1=mac, p4=xbox.SAVED["p1"]):
            self.assertEqual(xbox.hello(raw + hmac.digest(KEY, raw, "sha256"), KEY),
                             ("p1", 123, True))


if __name__ == "__main__":
    unittest.main()
