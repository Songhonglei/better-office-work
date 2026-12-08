"""The workbench writes through an isolated OpenMontage workspace."""

import json

from fastapi.testclient import TestClient
import pytest

from studio_bridge import server

ORIGIN = "http://127.0.0.1:4750"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROOT", tmp_path)
    with TestClient(server.app, base_url=ORIGIN) as test_client:
        yield test_client


def test_project_creation_requires_local_origin(client, tmp_path):
    url = "/api/openmontage/projects"
    payload = {"title": "制作验收", "pipeline": "cinematic"}
    assert client.post(url, json=payload, headers={"Origin": "https://example.com"}).status_code == 403
    assert not list(tmp_path.iterdir())

    response = client.post(url, json=payload, headers={"Origin": ORIGIN})
    assert response.status_code == 201
    project_id = response.json()["project_id"]
    marker = json.loads((tmp_path / project_id / "project.json").read_text())
    assert marker["title"] == "制作验收"
    assert client.get(f"/p/{project_id}").status_code == 200


def test_film_review_conflicts_and_preserves_the_source_plan(client, tmp_path):
    artifacts = tmp_path / "local-film" / "artifacts"
    artifacts.mkdir(parents=True)
    plan_path = artifacts / "master-frame-plan.json"
    plan = {
        "fps": 24,
        "duration_frames": 48,
        "shots": [
            {"id": "intro", "at_frame": 0, "description": "原画面"},
            {"id": "next", "at_frame": 24, "description": "后续镜头"},
        ],
    }
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    url = "/api/openmontage/projects/local-film"
    source = client.get(url)
    plan_ref = source.json()["plan"]
    assert plan_ref == "artifacts/master-frame-plan.json"
    headers = {"Origin": ORIGIN, "If-Match": source.headers["ETag"]}

    draft = client.post(
        f"{url}/drafts", json={"plan": plan_ref, "sceneId": "intro", "description": "修订画面"}, headers=headers
    )
    assert draft.status_code == 201
    assert client.post(f"{url}/approve/scene_plan", json={"plan": plan_ref}, headers=headers).status_code == 409

    apply_url = f"{url}/drafts/{draft.json()['id']}/apply"
    stale = client.post(apply_url, json={}, headers={**headers, "If-Match": '"obsolete"'})
    assert stale.status_code == 412
    applied = client.post(apply_url, json={}, headers=headers)
    assert applied.status_code == 200

    revised = client.get(url, params={"plan": applied.json()["newPlan"]}).json()
    assert revised["scenes"][0]["description"] == "修订画面"
    assert revised["scenes"][1] == source.json()["scenes"][1]
    assert json.loads(plan_path.read_text()) == plan
