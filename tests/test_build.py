import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import build


def test_manifest_shows_declared_locked_and_installed():
    m = build.manifest(
        "boto3>=1.45,<2\n# note\n",
        "boto3==1.45.10 \\\n    --hash=sha256:abc\nbotocore==1.45.10 \\\n",
        {"boto3": "1.44.0", "botocore": "1.45.10"},
        "abc123", "gha#1", "2027-01-01T00:00:00Z",
    )
    assert m["declared"] == {"boto3": ">=1.45,<2"}
    assert m["locked"] == {"boto3": "1.45.10"}
    assert m["installed"] == {"boto3": "1.44.0"}
    assert (m["type"], m["surface"], m["git_sha"]) == ("build_manifest", "api", "abc123")
    assert len(m["lockfile_sha256"]) == 64
