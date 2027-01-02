import hashlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path("scripts").resolve()))
import qa_rust as qa

request="q-"+"1"*36
artifact=b"reviewed suite"
expected=hashlib.sha256(artifact).hexdigest()


def evidence(command,producer,directory):
    assert command=="evidence" and producer==request
    root=Path(directory)
    receipt=dict(projectId="project",jobs=[dict(key="rust-build",outcome="passed",attemptId="attempt")])
    (root/"request.json").write_text(json.dumps(receipt))
    folder=root/"attempt"
    folder.mkdir()
    name="qa-output-000000.bin"
    (folder/name).write_bytes(payload)
    manifest=dict(identity="input",outputs={"test":dict(sha256=expected,chunks=[name])})
    (folder/"qa-output-manifest.json").write_text(json.dumps(manifest))


with patch.object(qa,"qa",evidence):
    for owner,payload,approved in [("another/scope",artifact,expected),("project/scope",b"bad",expected),
                                   ("project/scope",artifact,"0"*64),("project/scope",artifact,expected)]:
        with tempfile.TemporaryDirectory() as d:
            bundle=Path(d)
            try:
                identity=qa.restore(request,approved,bundle,owner)
            except ValueError:
                assert owner!="project/scope" or payload!=artifact or approved!=expected
            else:
                assert owner=="project/scope" and approved==expected and payload==artifact
                assert identity=="input" and (bundle/expected).read_bytes()==artifact
