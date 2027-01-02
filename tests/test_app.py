import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app


class LocalIpTest(unittest.TestCase):
    def find(self, addresses):
        with mock.patch("socket.socket.connect", side_effect=OSError), \
                mock.patch("socket.gethostbyname_ex", return_value=("pc", [], addresses)):
            return app.local_ip()

    def test_rede_sem_internet(self):
        self.assertEqual(self.find(["127.0.1.1", "169.254.3.4", "192.168.0.7"]), "192.168.0.7")
        self.assertIsNone(self.find(["127.0.1.1"]))


class UpdateTest(unittest.TestCase):
    def test_versao_de_teste_nao_oferece_download(self):
        for version, offers in (("dev", 0), ("teste-abc1234", 0), ("abc1234", 1)):
            with self.subTest(version=version), mock.patch.object(app, "APP_VERSION", version), \
                    mock.patch.object(app, "messagebox") as box, mock.patch.object(app, "webbrowser"):
                app.App._show_update_result(None, "c7469c6", None)
                self.assertEqual(box.askyesno.call_count, offers)


if __name__ == "__main__":
    unittest.main()
