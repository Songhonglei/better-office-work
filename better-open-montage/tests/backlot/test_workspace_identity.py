"""A healthy board from another checkout must not be reused."""
import io
import json
from unittest import mock
from pathlib import Path
import pytest
from backlot.__main__ import _server_alive
from lib.checkpoint import write_checkpoint, CheckpointValidationError
from lib.paths import PROJECTS_DIR


def test_board_requires_exact_workspace_identity():
    for root,expected in [(str(PROJECTS_DIR.resolve()),True),('/another/checkout/projects',False),(None,False)]:
        response=io.BytesIO(json.dumps({'ok':True,'app':'backlot','projects_root':root}).encode());response.status=200
        with mock.patch('urllib.request.urlopen',return_value=response):
            assert _server_alive(4750) is expected


def test_checkpoint_rejects_project_directory_before_nested_write(tmp_path):
    project=tmp_path/'film';project.mkdir();(project/'project.json').write_text('{"project_id":"film"}')
    with pytest.raises(CheckpointValidationError,match='projects root'):
        write_checkpoint(project,'film','assets','in_progress',{},pipeline_type='cinematic')
    assert not (project/'film').exists()
