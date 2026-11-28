import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "keys", Path(__file__).resolve().parents[1] / "lineage" / "keys.py"
)
keys = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keys)

SUBJECT = "/O=ortusnova/OU=lindroid/CN=lindroid release"
pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")


def make_key(directory: Path, name: str, bits: int, subject: str = SUBJECT) -> None:
    pem = directory / f"{name}.pem"
    subprocess.run(["openssl", "genrsa", "-out", pem, str(bits)], check=True, capture_output=True)
    subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt", "-in", pem, "-outform", "DER",
                    "-out", directory / f"{name}.pk8"], check=True)
    subprocess.run(["openssl", "req", "-new", "-x509", "-key", pem, "-days", "1",
                    "-subj", subject, "-out", directory / f"{name}.x509.pem"], check=True)
    pem.unlink()


@pytest.fixture(scope="module")
def key_set(tmp_path_factory):
    tree = tmp_path_factory.mktemp("tree")
    (tree / "build/make/target/product/security").mkdir(parents=True)
    (tree / "build/make/target/product/security/platform.pk8").write_bytes(b"")
    template = tree / "lineage/scripts/lineage-priv-template"
    template.mkdir(parents=True)
    (template / "keys.mk").write_text(
        "PRODUCT_CERTIFICATE_OVERRIDES := \\\n"
        "    com.android.art:com.android.art.certificate.override\n"
    )
    out = tmp_path_factory.mktemp("keys")
    make_key(out, "platform", 2048)
    make_key(out, "avb", 4096)
    make_key(out, "com.android.art.certificate.override", 4096)
    for name in ("keys.mk", "Android.bp", "avb_custom_key.bin"):
        (out / name).write_text("x")
    return tree, out


def fresh_copy(key_set, tmp_path):
    tree, out = key_set
    copy = tmp_path / "keys"
    shutil.copytree(out, copy)
    return tree, copy


def test_expected_keys_follow_the_template(key_set):
    tree, _ = key_set
    assert keys.expected_keys(tree) == {
        "avb": 4096, "platform": 2048, "com.android.art.certificate.override": 4096,
    }


def test_complete_key_set_passes(key_set):
    tree, out = key_set
    assert keys.verify(out, tree, "CN=lindroid release") == 0


def test_mismatched_certificate_fails(key_set, tmp_path):
    tree, copy = fresh_copy(key_set, tmp_path)
    shutil.copy(copy / "avb.x509.pem", copy / "platform.x509.pem")
    with pytest.raises(SystemExit):
        keys.verify(copy, tree, "CN=lindroid release")


def test_missing_apex_key_fails(key_set, tmp_path):
    tree, copy = fresh_copy(key_set, tmp_path)
    (copy / "com.android.art.certificate.override.pk8").unlink()
    with pytest.raises(SystemExit):
        keys.verify(copy, tree, "CN=lindroid release")


def test_undersized_apex_key_fails(key_set, tmp_path):
    tree, copy = fresh_copy(key_set, tmp_path)
    make_key(copy, "com.android.art.certificate.override", 2048)
    problems = keys.check_key(copy, "com.android.art.certificate.override", 4096, "CN=lindroid release")
    assert problems == ["com.android.art.certificate.override: expected a 4096-bit key"]


def test_default_android_subject_fails(key_set, tmp_path):
    tree, copy = fresh_copy(key_set, tmp_path)
    make_key(copy, "platform", 2048, subject="/O=Android/CN=Android")
    assert keys.check_key(copy, "platform", 2048, "CN=lindroid release") == [
        "platform: subject is not 'CN=lindroid release'"
    ]
