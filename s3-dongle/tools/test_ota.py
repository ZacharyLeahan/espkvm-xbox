# SPDX-License-Identifier: Apache-2.0
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ota


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        for name in ("ca.pem", "server.pem"):
            (folder/name).write_bytes(name.encode())
        image = bytearray(512)
        image[0] = 0xe9
        project = b"xbox_s3_dongle_ota"
        image[0x50:0x50+len(project)] = project  # app descriptor
        image.extend(b"ca.pem server.pem")
        self.image = folder/"app.bin"
        self.image.write_bytes(image)
        self.args = SimpleNamespace(identity=folder, ip="127.0.0.1", mac="00:01:02:03:04:05",
                                    image=self.image, reinstall=False)
        self.before = dict(mac=self.args.mac, slot="factory", elf="1"*64, pending=False)
        self.trial = dict(mac=self.args.mac, slot="ota_0", elf="0"*64, pending=True)

    def exchange(self, replies):
        with patch.object(ota.ssl,"create_default_context"), patch.object(ota.time,"sleep"), \
             patch.object(ota,"Receiver") as receiver, contextlib.redirect_stdout(io.StringIO()):
            c = receiver.return_value
            c.getresponse.side_effect = [SimpleNamespace(status=200,read=lambda n, r=r:
                r if isinstance(r,bytes) else json.dumps(r).encode()) for r in replies]
            ota.update(self.args)
            return [call.args[:2] for call in c.request.call_args_list]

    def test_verify_slot_and_digest_before_confirm(self):
        paths = self.exchange([self.before, b"ota_0", self.before, self.trial,
                               dict(self.trial,pending=False)])
        self.assertEqual(paths,[("GET","/ota"),("POST","/ota"),("GET","/ota"),
                                ("GET","/ota"),("POST","/ota/confirm")])

    def test_resume_matching_trial_without_upload(self):
        paths = self.exchange([self.trial,dict(self.trial,pending=False)])
        self.assertEqual(paths,[("GET","/ota"),("POST","/ota/confirm")])

    def test_wrong_mac_or_different_trial(self):
        with self.assertRaisesRegex(ValueError,"identity mismatch"):
            self.exchange([dict(self.before,mac="00:01:02:03:04:06")])
        with self.assertRaisesRegex(ValueError,"Another image"):
            self.exchange([dict(self.trial,elf="f"*64)])
