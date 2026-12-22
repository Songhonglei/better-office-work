"""Freeze the reviewed edition of an illustrated book for OpenMontage."""

import argparse
import shutil
from pathlib import Path

import common
import make_prompts


def export(book, slug, dest):
    # Reuse validation against the selected project's assets, including its styles.
    # Do not run code from the input directory or modify its story.
    for module in (common, make_prompts):
        module.ROOT = book
        module.IMAGES = book / "assets/images"
        module.STYLES = book / "styles"
        module.STORIES = book / "stories"
    import progress
    import verify

    progress.IMAGES = verify.IMAGES = common.IMAGES
    common.identifier(slug)
    data = common.read_json(common.STORIES / (slug + ".json"))
    story = common.validate_story(data, slug, True)
    errors = verify.check(story, require_approved=True)
    if errors:
        raise ValueError("; ".join(errors))
    versions = progress.manifest(story)
    bundle = {
        k: story.get(k, "")
        for k in (
            "slug",
            "title",
            "author",
            "book",
            "source",
            "summary",
            "colophon",
            "style",
        )
    }
    bundle.update(schema="illustrated-book/v1", pages=[])
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "pages").mkdir()
    for page in story["pages"]:
        status, version = progress.state(story, page, versions)
        image = Path("pages") / common.page_file(page)
        shutil.copyfile(common.IMAGES / slug / image.name, dest / image)
        if (
            status != "approved"
            or common.file_sha(dest / image) != version["image_sha256"]
        ):
            raise ValueError(f"{image}: selection changed during export")
        row = {
            k: page.get(k)
            for k in ("no", "kind", "title", "caption", "scene", "who", "checks")
        }
        row.update(
            # Include the exact rules used to approve this image, including
            # scoped continuity and per-page track overrides. Keep checks local.
            review_rules=common.visual_checks(story, page),
            image=image.as_posix(),
            sha256=version["image_sha256"],
            version=version["id"],
        )
        bundle["pages"].append(row)
    common.atomic_json(dest / "book.json", bundle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", type=Path, required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        export(args.book.resolve(), args.slug, args.out.resolve())
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
