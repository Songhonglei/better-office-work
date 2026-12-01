"""Preview bounded revisions and apply only the pages selected in that preview."""
import copy
import json
import shutil
import uuid

import common
from common import atomic_bytes, atomic_json, detail_rules, file_sha, get_page, load_story, read_json, sha
from progress import book_dir, context, find_version, locked, manifest, now, save, state, version_dir
from rework import ACTIVE, prepare_task, queue_data, queue_view, region_mask, store_prepared_tasks


def origin_note(story, request, ledger):
    number = get_page(story, request.get("page"))["no"]
    version = request.get("version")
    row = ledger["pages"].get(str(number), {"versions": []})
    if not isinstance(version, str) or not find_version(row, version):
        raise ValueError("批注对应的原稿已找不到")
    path = book_dir(story) / "workbench.json"
    notes = read_json(path).get("notes", {}) if path.is_file() else {}
    note = next((item for item in notes.get(str(number), [])
                 if item["id"] == request.get("note") and item["version"] == version and not item.get("resolved")), None)
    if not note:
        raise ValueError("找不到待处理的原批注")
    return number, version, note


def revision_plan(story, request):
    ledger = manifest(story)
    origin, origin_version, note = origin_note(story, request, ledger)
    draft = copy.deepcopy(story)
    page = get_page(draft, origin)
    mode = request.get("mode")
    action = request.get("scope")
    box = request.get("box")
    preset = request.get("preset")
    before = after = None
    detail = None
    if mode == "caption":
        if origin == 0 and not page.get("show_caption"):
            raise ValueError("封面没有可编辑的阅读旁白")
        before = page["caption"]
        after = request.get("text")
        if not isinstance(after, str) or not 1 <= len(after.strip()) <= 2000:
            raise ValueError("请输入 1 到 2000 字的修订旁白")
        after = after.strip()
        page["caption"] = after
        if after != before:
            page.pop("caption_lines", None)
        numbers = [origin]
    elif mode == "detail":
        detail = request.get("detail")
        shared = story.get("continuity", {})
        if not isinstance(detail, str) or detail not in shared or detail not in detail_rules(story, page):
            raise ValueError("请选择当前页上登记的跨页细节")
        item = shared[detail]
        before = item["rule"] if isinstance(item, dict) else item
        after = request.get("text")
        if not isinstance(after, str) or not 1 <= len(after.strip()) <= 1800:
            raise ValueError("请输入 1 到 1800 字的细节要求")
        after = after.strip()
        if isinstance(item, dict):
            draft["continuity"][detail]["rule"] = after
        else:
            draft["continuity"][detail] = after
        numbers = [other["no"] for other in story["pages"]
                   if detail_rules(story, other).get(detail)
                   != detail_rules(draft, get_page(draft, other["no"])).get(detail)]
    elif mode == "page":
        numbers = [origin]
    else:
        raise ValueError("请选择预览类型")
    if mode != "caption":
        if action not in ("page", "local") or preset not in ("qwen-q4", "qwen-q6"):
            raise ValueError("请选择返工范围和模型")
        if action == "page" and box is not None:
            raise ValueError("整页重画使用整幅画面")
        if action == "local":
            region_mask(story, get_page(story, origin), ledger["pages"][str(origin)], origin_version, box)
    if mode in ("caption", "detail") and before == after:
        raise ValueError("请先填写与现有内容不同的修改")

    tasks = queue_view(story)["tasks"]
    rows = []
    for number in numbers:
        current = get_page(story, number)
        row = ledger["pages"].get(str(number), {"versions": [], "selected": None})
        version = find_version(row, origin_version) if number == origin and mode != "caption" else find_version(row)
        active = [t for t in tasks if t["page"] == number and t["status"] in ACTIVE | {"queued"}]
        waiting = next((t for t in tasks if t["page"] == number and t["status"] == "candidate_ready"
                        and t.get("review") == "pending"), None)
        phase = active[0]["status"] if active else "running" if row.get("job") else "candidate_ready" if waiting else None
        digest = context(story, current)[1]
        projected = context(draft, get_page(draft, number))[1] if mode != "page" else digest
        recommendation = action
        if mode == "caption":
            recommendation = "caption" if request.get("image_matches") is True else "review"
        elif mode == "detail":
            recommendation = "review"
        blocked = ""
        if active or row.get("job") or waiting:
            blocked = "该页有待运行、进行中或待审的任务"
        elif not version:
            blocked = "该页缺少可复核的原稿"
        elif mode == "caption" and state(story, current, ledger)[0] != "approved":
            blocked = "阅读稿需要先通过当前分镜的审图"
        scope = action if number == origin else "page"
        reason = {
            "caption": "旁白有改动",
            "detail": "本页使用这条共用细节",
            "page": "该批注指向这一页的插图",
        }[mode]
        page_detail = None
        if detail:
            page_detail = current.get("track", {}).get(detail) or current.get("checks", {}).get("story_beat")
        rows.append(dict(page=number, title=current["title"], version=version["id"] if version else None,
                         reading_version=row["selected"], reason=reason, recommendation=recommendation,
                         scope=scope, phase=phase, blocked=blocked, context=digest, projected=projected,
                         detail=page_detail,
                         tasks=[t["id"] for t in active], job=row.get("job", {}).get("prompt_id")))
    options = {key: request.get(key) for key in ("page", "version", "note", "mode", "scope", "box",
                                                 "preset", "text", "detail", "image_matches")}
    token = sha(json.dumps([options, note, rows], sort_keys=True, ensure_ascii=False).encode())
    view = dict(token=token, mode=mode, before=before, after=after, rows=rows)
    return view, draft, ledger, note


def preview(story, request):
    return revision_plan(story, request)[0]


def reuse_caption(story, draft, ledger, row):
    """Attach approved image bytes to an explicitly confirmed new caption."""
    number = row["page"]
    current = ledger["pages"][str(number)]
    source = find_version(current)
    target_context, digest = context(draft, get_page(draft, number))
    if {k: v for k, v in source["context"].items() if k != "caption"} != {
            k: v for k, v in target_context.items() if k != "caption"}:
        raise ValueError("画面上下文也有变化，请先复审原图")
    source_dir = version_dir(story, number, source)
    if (file_sha(source_dir / "original.image") != source["raw_sha256"]
            or file_sha(source_dir / "render.jpg") != source["image_sha256"]):
        raise ValueError("原图档案缺失或有变化")
    meta = source.get("metadata", {})
    new = dict(source, id=uuid.uuid4().hex[:12], created=now(), context=target_context,
               context_sha256=digest, reviewed=now(), review_note="已核对新旁白与原图一致",
               metadata=dict(caption_only_from=source["id"], model=meta.get("model", ""),
                             models=meta.get("models", [])))
    shutil.copytree(source_dir, version_dir(story, number, new))
    current["versions"].append(new)
    current["selected"] = new["id"]
    path = common.STORIES / (story["slug"] + ".json")
    original = path.read_bytes()
    atomic_json(path, draft)
    try:
        save(story, ledger)
    except OSError:
        atomic_bytes(path, original)
        raise
    return new["id"]


def apply_preview(slug, request):
    with locked({"slug": slug}):
        story = load_story(slug, complete=False)
        view, draft, ledger, note = revision_plan(story, request)
        if request.get("token") != view["token"]:
            raise ValueError("分镜、选稿或队列已有变化，请重新预览")
        selected = request.get("selected")
        if (not isinstance(selected, list) or not selected or any(type(n) is not int for n in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError("请选择要处理的页面")
        selected_rows = [row for row in view["rows"] if row["page"] in selected]
        if len(selected_rows) != len(selected) or any(row["blocked"] for row in selected_rows):
            raise ValueError("请只选择当前可处理的页面")
        if view["mode"] == "caption":
            row = selected_rows[0]
            if row["recommendation"] != "caption":
                raise ValueError("请先核对新旁白和原图")
            return dict(applied="caption", pages=selected, version=reuse_caption(story, draft, ledger, row))

        data = queue_data(story)
        prepared = []
        for row in selected_rows:
            task_note = note
            if view["mode"] == "detail":
                task_note = dict(note, detail=request["detail"],
                                 text="本轮候选以此细节要求为准：" + view["after"])
            box = request.get("box") if row["scope"] == "local" else None
            item = prepare_task(story, ledger, data, row["page"], row["version"], task_note,
                                3, request["preset"], row["scope"], box)
            if view["mode"] == "detail" and item[2]:
                item[0].update(origin_page=request["page"], origin_version=request["version"],
                               proposed_rule=view["after"])
            prepared.append(item)
        store_prepared_tasks(story, data, prepared)
        return dict(applied="queue", pages=selected, tasks=[task["id"] for task, _, _ in prepared])
