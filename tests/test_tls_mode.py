"""Simülatörün `--mode aws` yolunun testi: cihaz başına X.509 sertifikasıyla karşılıklı TLS.

AWS IoT Core yerine, istemci sertifikası zorunlu tutan yerel bir TLS broker'ı
kullanılır. Sertifikalar test sırasında openssl ile üretilir (geçici klasörde).
Doğrulananlar: certs/<cihaz>/ dosya düzeni, CA doğrulaması, sertifikalı bağlantı
ve sertifikasız cihazın bağlanamaması.
"""

import asyncio
import shutil
import socket
import ssl
import subprocess
import threading

import pytest

pytest.importorskip("amqtt")
if shutil.which("openssl") is None:
    pytest.skip("openssl bulunamadı", allow_module_level=True)

from amqtt.broker import Broker  # noqa: E402

import simulator  # noqa: E402


def openssl(*args, cwd):
    subprocess.run(["openssl", *args], cwd=cwd, check=True, capture_output=True)


def make_pki(root, devices):
    """Test CA'sı, sunucu sertifikası ve cihaz sertifikaları üretir."""
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=Test CA",
            "-keyout", "ca.key", "-out", "ca.pem", cwd=root)
    (root / "san.cnf").write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\n")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
            "-keyout", "server.key", "-out", "server.csr", cwd=root)
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-days", "1", "-extfile", "san.cnf", "-out", "server.pem", cwd=root)
    for device in devices:
        folder = root / "certs" / device
        folder.mkdir(parents=True)
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={device}",
                "-keyout", str(folder / "private.key"), "-out", str(folder / "device.csr"), cwd=root)
        openssl("x509", "-req", "-in", str(folder / "device.csr"), "-CA", "ca.pem", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "1", "-out", str(folder / "certificate.pem"), cwd=root)


class TlsBroker:
    def __init__(self, root, port):
        self.config = {
            "listeners": {
                "default": {
                    "type": "tcp",
                    "bind": f"127.0.0.1:{port}",
                    "ssl": True,
                    "certfile": str(root / "server.pem"),
                    "keyfile": str(root / "server.key"),
                    "cafile": str(root / "ca.pem"),
                }
            },
            "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
        }
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.received = []

    def _run(self):
        asyncio.set_event_loop(self.loop)

        async def start():
            self.broker = Broker(self.config)
            # IoT Core gibi: geçerli istemci sertifikası olmayan bağlantı reddedilir.
            original = self.broker._create_ssl_context

            def strict(listener):
                context = original(listener)
                context.verify_mode = ssl.CERT_REQUIRED
                return context

            self.broker._create_ssl_context = strict
            await self.broker.start()
            self.ready.set()

        self.loop.run_until_complete(start())
        self.loop.run_forever()

    def start(self):
        self.thread.start()
        assert self.ready.wait(10), "TLS broker başlamadı"

    def stop(self):
        asyncio.run_coroutine_threadsafe(self.broker.shutdown(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


@pytest.fixture
def tls_stack(tmp_path):
    make_pki(tmp_path, ["dev-01", "dev-02"])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    broker = TlsBroker(tmp_path, port)
    broker.start()
    yield tmp_path, port
    broker.stop()


def aws_args(root, port, devices):
    return simulator.parse_args(
        [
            "--mode", "aws", "--host", "localhost", "--port", str(port),
            "--cert-dir", str(root / "certs"), "--ca", str(root / "ca.pem"),
            "--devices", str(devices), "--interval", "0.2", "--duration", "1.2", "--seed", "3",
        ]
    )


def test_devices_publish_over_mutual_tls_with_their_own_certificates(tls_stack):
    root, port = tls_stack
    acked = simulator.run(aws_args(root, port, devices=2))
    assert acked >= 8  # 2 cihaz x ~6 tur, hepsi broker tarafından onaylandı


def test_plain_client_without_certificate_cannot_connect(tls_stack):
    import paho.mqtt.client as mqtt

    root, port = tls_stack
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="sertifikasiz")
    client.tls_set(ca_certs=str(root / "ca.pem"), tls_version=ssl.PROTOCOL_TLS_CLIENT)
    connected = threading.Event()
    client.on_connect = lambda *_: connected.set()
    try:
        client.connect("localhost", port)
        client.loop_start()
        assert not connected.wait(2), "sertifikasız istemci bağlanabildi"
    except (ssl.SSLError, OSError):
        pass  # el sıkışma sırasında reddedildi: beklenen sonuç
    finally:
        client.disconnect()
        client.loop_stop()


def test_missing_device_certificate_gives_clear_error(tls_stack):
    root, port = tls_stack
    with pytest.raises(FileNotFoundError, match="provision_devices.sh"):
        simulator.run(aws_args(root, port, devices=3))  # dev-03 için sertifika yok
