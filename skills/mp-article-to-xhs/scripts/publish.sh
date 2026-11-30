#!/bin/bash
# 发布包装：默认【草稿箱】，只有显式 --publish 才直接发布
#
# 用法：
#   bash publish.sh --dir ./cards --title "标题" --body-file body.txt \
#        --topics "历史冷知识,三星堆" [--images 01.png,02.png] [--url <公众号链接>] [--publish] [--dry-run] [--force]
#
# 不带 --publish 一律走 draft（推草稿箱），由用户自己去点发布。
# 传了 --url 或标题能对上状态库时，已 published 的会直接拦下；确要重发加 --force。
set -euo pipefail

DIR=""
TITLE=""
BODY_FILE=""
TOPICS=""
IMAGES=""
MODE="draft"
DRY_RUN="0"
URL=""
FORCE="0"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)        DIR="$2"; shift 2 ;;
    --title)      TITLE="$2"; shift 2 ;;
    --body-file)  BODY_FILE="$2"; shift 2 ;;
    --topics)     TOPICS="$2"; shift 2 ;;
    --images)     IMAGES="$2"; shift 2 ;;
    --url)        URL="$2"; shift 2 ;;
    --force)      FORCE="1"; shift ;;
    --dry-run)    DRY_RUN="1"; shift ;;
    --publish)    MODE="publish"; shift ;;
    *) echo "未知参数: $1"; exit 1 ;;
  esac
done

if [ -z "$DIR" ] || [ -z "$TITLE" ] || [ -z "$BODY_FILE" ]; then
  echo "ERROR: --dir / --title / --body-file 必填"; exit 1
fi

# 预检：publish_note.sh 会把标题塞进 JS 单引号、正文塞进模板字符串，
# 这两类字符会让它在传完图之后才失败，白等两分钟，所以提前拦
if printf '%s' "$TITLE" | grep -q "'"; then
  echo "ERROR: 标题不能包含英文单引号 '（会中断发布脚本），换成「」或直接删掉"; exit 1
fi
if grep -q '`' "$BODY_FILE" 2>/dev/null || grep -qF '${' "$BODY_FILE" 2>/dev/null; then
  echo "ERROR: 正文不能包含反引号或 \${（会中断发布脚本），已拦下"; exit 1
fi

IMAGE_DIR="$(cd "$DIR" && pwd)"

# 未指定图片则自动收集目录下全部 png 并按文件名排序
if [ -z "$IMAGES" ]; then
  IMAGES=$(cd "$IMAGE_DIR" && ls *.png 2>/dev/null | sort | paste -sd, -)
fi
IMG_COUNT=$(echo "$IMAGES" | tr ',' '\n' | wc -l | tr -d ' ')
if [ "$IMG_COUNT" -gt 18 ]; then
  echo "ERROR: 小红书图文最多 18 张，当前 $IMG_COUNT 张，请精简卡片"; exit 1
fi

# 正文换行转义成字面 \n（publish_note.sh 内部会还原）
BODY=$(python3 - "$BODY_FILE" <<'PY'
import re, sys
s = open(sys.argv[1], encoding='utf-8').read().strip()
s = re.sub(r'\n{3,}', '\n\n', s)
sys.stdout.write(s.replace('\n', '\\n'))
PY
)

# 重复发布守卫：状态库里已标 published 的同篇/同标题，默认拦下
# 2026-11-25 教训：用户以为「草稿箱那篇没发出去」，实际 15:26 已发布，补发导致账号里出现两条同标题笔记
STATE_FILE="$HOME/.workbuddy/skills/mp-article-to-xhs/state/published.json"
if [ "$FORCE" != "1" ] && [ -f "$STATE_FILE" ]; then
  GUARD=$(python3 - "$STATE_FILE" "$URL" "$TITLE" <<'PY'
import json, re, sys

path, url, title = sys.argv[1], (sys.argv[2] or '').strip(), (sys.argv[3] or '').strip()

def clean(s):
    # 只留中英文数字，标题里的书名号/引号/空格差异都抹平
    return re.sub(r'\W+', '', s or '')

try:
    records = json.load(open(path, encoding='utf-8')).get('records', [])
except Exception:
    print('ok')
    raise SystemExit

hits = [r for r in records
        if (url and r.get('url') == url)
        or (title and clean(title) in {clean(r.get('xhs_title')), clean(r.get('title'))} - {''})]

def stamp(r):
    return str(r.get('updated_at') or r.get('created_at') or '')

published = [r for r in hits if r.get('status') == 'published']
drafted = [r for r in hits if r.get('status') in ('drafted', 'draft')]

if published:
    r = published[0]
    print('block|' + (r.get('title') or r.get('xhs_title') or '') + '|' + stamp(r))
elif drafted:
    r = drafted[0]
    print('warn|' + (r.get('title') or r.get('xhs_title') or '') + '|' + stamp(r))
else:
    print('ok')
PY
)
  case "$GUARD" in
    block\|*)
      echo "ERROR: 这篇已经发布过，已拦下（避免同标题重复发布）"
      echo "       状态库记录: ${GUARD#block|}"
      echo "       确认要再发一条，加 --force"
      exit 1 ;;
    warn\|*)
      echo "NOTE: 状态库里这篇是「已推草稿箱、未发布」，继续执行"
      echo "      记录: ${GUARD#warn|}" ;;
  esac
fi

echo "=========================================="
echo " 模式: $MODE$([ "$MODE" = "draft" ] && echo ' (推草稿箱，不对外发布)')"
echo " 图片: $IMG_COUNT 张  $IMAGE_DIR"
echo " 标题: $TITLE ($(python3 -c "print(len('''$TITLE'''))") 字)"
echo " 正文: $(wc -m < "$BODY_FILE" | tr -d ' ') 字"
echo "=========================================="

if [ "$MODE" = "publish" ]; then
  echo "⚠️  直接发布模式：内容会立刻对外可见"
fi

if [ "$DRY_RUN" = "1" ]; then
  echo "（dry-run：只核对参数，不执行发布）"
  exit 0
fi

export IMAGE_DIR IMAGES TITLE BODY TOPICS MODE
bash "$HOME/.workbuddy/skills/xhs-image-note-release/scripts/publish_note.sh"
