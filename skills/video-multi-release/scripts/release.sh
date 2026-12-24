#!/usr/bin/env bash
# 视频多平台发布 —— 入口层
#
# 只负责：参数校验、平台编排、日志、退出码汇总。
# 浏览器操作全在 *.mjs 里，便于单独 node --check 和排障。
#
# 用法:
#   PLATFORMS=douyin,channels \
#   VIDEO=/abs/path/video.mp4 \
#   TITLE="四十岁以后，我不再跑那么快了" \
#   DESC='正文…' \
#   TOPICS="人生感悟,人到中年" \
#   MODE=stage \
#     bash release.sh
#
# 新增可选项:
#   MAX_VIDEO_MB=0      默认上传原片，显式指定正数才按体积转码
#   TARGET_VIDEO_MB     转码目标体积（默认等于 MAX_VIDEO_MB，超限自动二次压）
#   RESUME=1            复用已填好的编辑页现场，跳过 reload 与重复上传
#   FINISH=1 + SPACE_ID=N  现场续跑：不重传不重填，只补封面 + 发布 + 核验
#   BGM_NOTICE=0        关闭 CC-BY 署名提醒（用项目自带配乐时）
#   TOPICS / HOT_TOPICS 留空时取数据目录 config.json 的默认值
#   ACCOUNT_ENFORCE=1   本次强制开启账号锁定（默认取 config.json accounts.enforce，缺省关）
#   ACCOUNT_EXPECT="名1,名2"  本次覆盖期望账号名；ACCOUNT_ID="-" 本次跳过指纹只按昵称判

set -euo pipefail

SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PLATFORMS="${PLATFORMS:-douyin,channels}"
VIDEO="${VIDEO:-}"
TITLE="${TITLE:-}"
DESC="${DESC:-}"
TOPICS="${TOPICS:-}"
COVER="${COVER:-}"
COVER_HORIZONTAL="${COVER_HORIZONTAL:-}"
# 封面（可选，推荐用 gen_covers.py 一次出全）：
#   COVER —— 竖版(3:4)封面；留空时自动探测 <project>/covers/cover_3x4.png
#   COVER_HORIZONTAL —— 横版封面，抖音实测 4:3；留空时自动探测
#     <project>/covers/cover_4x3.png，再退回旧的 assets/card_01_h.png
#   两个都留空且没有 covers/ 时，三平台用自动截帧（首帧纯黑会强告警）
# 热点话题（可选）：
#   HOT_TOPICS=auto —— 拉抖音热榜按 DESC 相关度自动挑（最多 HOT_TOPICS_MAX 个，默认 2）
#   HOT_TOPICS="词1,词2" —— 手动指定热点话题；留空则不关联热点
HOT_TOPICS="${HOT_TOPICS:-}"
HOT_TOPICS_MAX="${HOT_TOPICS_MAX:-2}"
MODE="${MODE:-stage}"
KEEP_ON_FAIL="${KEEP_ON_FAIL:-1}"
# 复用上次失败留下的现场（页面已填好）：SPACE_ID=65 这样传。
# 不传就按名字新建；若同名空间还在且归属用户，脚本会报 E_SPACE_OWNED 并给出两条出路。
SPACE_ID="${SPACE_ID:-}"
# RESUME=1：复用已填好的编辑页现场，跳过 Page.reload 与重复上传（抖音登录态撑不过刷新）
RESUME="${RESUME:-0}"
# FINISH=1：现场已填好，只补封面+发布+核验。必须带 SPACE_ID，且只在 publish 模式生效。
FINISH="${FINISH:-0}"

# publish 模式不允许复用旧任务空间：三个平台脚本发布成功后都不释放空间，
# 拿旧 space 重跑会重新上传 + 提交，造成同一条内容双发。
# 唯一例外是 FINISH=1：它明确要求复用现场，且不会重传、不重填。
if [ "$MODE" = "publish" ] && [ -n "$SPACE_ID" ] && [ "$FINISH" != "1" ]; then
  echo "  ⚠ publish 模式忽略 SPACE_ID（复用旧现场有重复发布风险），改用新任务空间"
  SPACE_ID=""
fi

LOG="/tmp/video-release-$(date +%Y%m%d-%H%M%S)-$$.log"
exec > >(tee -a "$LOG") 2>&1

usage_fail() {
  echo ""
  echo "=== FAILED ==="
  echo "platform : -"
  echo "step     : validate-params"
  echo "code     : $1"
  echo "exit     : 10"
  echo "message  : $2"
  echo "what_now :"
  shift 2
  local i=1
  for s in "$@"; do echo "  $i. $s"; i=$((i + 1)); done
  echo "=== END FAILED ==="
  echo ""
  echo "日志: $LOG"
  exit 10
}

[ -n "$VIDEO" ] || usage_fail "E_PARAM_VIDEO" "缺少 VIDEO" \
  "VIDEO 必须是绝对路径的 mp4" \
  "例: VIDEO=/Users/you/out/video.mp4 bash release.sh"

[ -f "$VIDEO" ] || usage_fail "E_VIDEO_NOT_FOUND" "视频文件不存在: $VIDEO" \
  "检查路径拼写" "先确认文件确实生成过"

case "$VIDEO" in
  *.mp4|*.MP4|*.mov|*.MOV|*.m4v) ;;
  *) usage_fail "E_VIDEO_FORMAT" "视频格式不支持: $VIDEO" \
       "两平台都建议 mp4（H.264）" "用 ffmpeg 转一次: ffmpeg -i in.mov -c:v libx264 -c:a aac out.mp4" ;;
esac

# New productions must pass QA before any browser work. Existing standalone
# videos still work; QUALITY_REPORT can require a receipt at an explicit path.
QA_ARGS=(validate --video "$VIDEO")
[ -z "${QUALITY_REPORT:-}" ] || QA_ARGS+=(--report "$QUALITY_REPORT")
python3 "$SCRIPTS_DIR/release_receipt.py" "${QA_ARGS[@]}" \
  || usage_fail "E_QUALITY_GATE" "成片检查未通过、报告缺失或文件已更改" \
       "先运行 quality_check.py，检查 out/quality_report.json"

[ -n "$TITLE" ] || usage_fail "E_PARAM_TITLE" "缺少 TITLE" \
  "视频号短标题最多 16 字，抖音标题最多 30 字" \
  "脚本会按平台自动截断并提示"

# 文案红线：不引流、不提其他平台名称。
# 小红书把「公众号」直接判成「推广其他平台」→ 限制推荐和搜索（2026-12-12 实测）；
# 三平台共用一份文案时按最严口径写，所以在浏览器动作之前就拦下来。
COPY_HAYSTACK="$(printf '%s\n%s\n%s\n' "$TITLE" "$DESC" "$TOPICS")"
PLATFORM_NAME_RE='(公众号|微信|视频号|小红书|抖音|快手|哔哩哔哩|B站|知乎|微博|淘宝|京东|拼多多|YouTube|TikTok|Instagram|Facebook)'
if [ "${ALLOW_PLATFORM_MENTION:-0}" != "1" ] && printf '%s' "$COPY_HAYSTACK" | grep -qE "$PLATFORM_NAME_RE"; then
  HIT="$(printf '%s' "$COPY_HAYSTACK" | grep -oE "$PLATFORM_NAME_RE" | sort -u | paste -sd' ' -)"
  usage_fail "E_COPY_PLATFORM_NAME" "文案里出现了其他平台名称: $HIT" \
    "去掉平台名和引流话术（如「关注公众号」「移步 XX」）——小红书会判「推广其他平台」并限制推荐" \
    "署名改成「文字改编自「账号名」。」即可，不要带「公众号」" \
    "确认是误判（内容本身就在讲这个平台）才设 ALLOW_PLATFORM_MENTION=1 放行"
fi

case "$MODE" in
  stage|draft|publish) ;;
  *) usage_fail "E_PARAM_MODE" "MODE 只能是 stage / draft / publish，当前: $MODE" \
       "stage=填好不提交（推荐先跑这个）" \
       "draft=存草稿（抖音不支持，会退化为 stage）" \
       "publish=直接发布" ;;
esac

if [ "$FINISH" = "1" ]; then
  [ -n "$SPACE_ID" ] || usage_fail "E_FINISH_NO_SPACE" "FINISH=1 必须同时传 SPACE_ID=<id>" \
    "先跑 MODE=stage 拿到空间号，页面会停在填好的编辑页" \
    "例: SPACE_ID=8 FINISH=1 MODE=publish PLATFORMS=douyin ... bash release.sh"
  if [ "$MODE" != "publish" ]; then
    echo "  ⚠ FINISH=1 强制 MODE=publish（只补封面 + 发布 + 核验）"
    MODE=publish
  fi
fi

IFS=',' read -r -a PLATFORM_ARRAY <<< "$PLATFORMS"
[ "${#PLATFORM_ARRAY[@]}" -gt 0 ] || usage_fail "E_PARAM_PLATFORMS" "PLATFORMS 为空" \
  "可选: douyin, channels"

for p in "${PLATFORM_ARRAY[@]}"; do
  case "$p" in
    douyin|channels|xhs) ;;
    *) usage_fail "E_UNKNOWN_PLATFORM" "未知平台: $p" "可选: douyin / channels / xhs" ;;
  esac
done

# ── 封面自动探测：gen_covers.py 的 covers/ 优先，退回旧的 assets/card_01*.png ──
# 抖音要「竖 3:4 + 横 4:3」两张，视频号/小红书只用竖版；都不传就是平台自动截帧。
# 项目根不能按 dirname(VIDEO)/.. 猜：VIDEO 可能在 out/ 也可能在 out/pub/xhs/，
# 一律向上找到含 voice_script.json 或 covers/ 的那一层。
find_project_root() {
  local d
  d="$(cd "$(dirname "$1")" 2>/dev/null && pwd || true)"
  [ -n "$d" ] || return 0
  local i
  for i in 0 1 2 3 4; do
    if [ -f "$d/voice_script.json" ] || [ -d "$d/covers" ]; then
      echo "$d"
      return 0
    fi
    d="$(dirname "$d")"
  done
}
PROJECT_ROOT=""
if [ -n "$VIDEO" ]; then
  PROJECT_ROOT="$(find_project_root "$VIDEO")"
fi
if [ -z "$COVER" ] && [ -n "$PROJECT_ROOT" ] && [ -f "$PROJECT_ROOT/covers/cover_3x4.png" ]; then
  COVER="$PROJECT_ROOT/covers/cover_3x4.png"
  echo "  竖版封面(自动探测): $COVER"
fi

# 封面三平台通用；抖音是「尽力而为」，失败只告警不阻断（douyin.mjs setDouyinCover）
if [ -n "$COVER" ]; then
  [ -f "$COVER" ] || usage_fail "E_COVER_NOT_FOUND" "封面图不存在: $COVER" \
    "COVER 是可选参数，不传就用平台默认首帧（首帧通常就是 card_01）" \
    "小红书/视频号/抖音都会尝试设置；抖音失败只告警"
fi

# ── 运行时默认配置（数据目录，升级 skill 不会清掉） ──────────────
CONFIG="${WB_SKILLS_DATA:-$HOME/space/skills-data}/video-multi-release/config.json"
read_cfg() {
  # 解析失败不能静默：原来 2>/dev/null + set -e 会让脚本无诊断地停在这一行。
  python3 -c "import json,sys,os; p=sys.argv[1]; k=sys.argv[2]; d=json.load(open(p,encoding='utf-8')) if os.path.exists(p) else {}; v=d.get(k); print(v if isinstance(v,str) else (','.join(v) if isinstance(v,list) else ''))" "$CONFIG" "$1" || {
    echo "  ⚠ config.json 解析失败，已忽略默认值（${CONFIG}）" >&2
    printf ''
  }
}
[ -n "$TOPICS" ] || TOPICS="$(read_cfg topics)"
[ -n "$HOT_TOPICS" ] || HOT_TOPICS="$(read_cfg hot_topics)"

# ── 账号锁定（防发错号）────────────────────────────────────────
# 默认关闭：config.json 里没有 accounts 段 = 不管账号，只在日志里提示读到谁。
# 开启后各平台脚本会在登录态确认后、动表单之前核对该账号是否本地配置里的默认账号。
# 覆盖方式：ACCOUNT_ENFORCE=1 / 0，ACCOUNT_EXPECT="名1,名2"（三平台共用同一组名字）。
ACCOUNTS_JSON=$(python3 - "$CONFIG" <<'PY'
import json, os, sys
p = sys.argv[1]
try:
    d = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
    acc = d.get('accounts') or {}
except Exception:
    acc = {}
env_enf = os.environ.get('ACCOUNT_ENFORCE', '').strip()
if env_enf != '':
    acc['enforce'] = env_enf.lower() in ('1', 'true', 'yes', 'on', '开')
env_names = os.environ.get('ACCOUNT_EXPECT', '').strip()
if env_names:
    names = [s.strip() for s in env_names.replace('，', ',').split(',') if s.strip()]
    acc['expected'] = {k: names for k in ('xhs', 'douyin', 'channels')}
out = {
    'enforce': bool(acc.get('enforce')),
    'expected': acc.get('expected') or {},
    'ids': acc.get('ids') or {},
}
# ACCOUNT_ID：调试/临时换指纹用；传空串或 - 表示本次不按指纹判，只按昵称判
env_id = os.environ.get('ACCOUNT_ID', None)
if env_id is not None:
    if env_id.strip() in ('', '-'):
        out['ids'] = {}
    else:
        out['ids'] = {k: env_id.strip() for k in ('xhs', 'douyin', 'channels')}
print(json.dumps(out, ensure_ascii=False))
PY
)
ACCOUNT_STATE=$(python3 -c "import json,sys;print('on' if json.loads(sys.argv[1]).get('enforce') else 'off')" "$ACCOUNTS_JSON")
ACCOUNT_NAMES=$(python3 -c "
import json, sys
a = json.loads(sys.argv[1]); names = []
for v in (a.get('expected') or {}).values():
    for n in (v if isinstance(v, list) else []):
        if n not in names: names.append(n)
print(' / '.join(names) or '（未配置）')
" "$ACCOUNTS_JSON")


# 曲库全部是 CC-BY 4.0（assets/music/README.md），对外发布必须在简介里署名。
# 这里只提醒、不改用户的 DESC —— 擅自追加文案属于意外副作用。
BGM_NOTICE="${BGM_NOTICE:-auto}"
CFG_BGM="$(read_cfg bgm)"
MUSIC_DIR="${WB_SKILLS_DATA:-$HOME/space/skills-data}/video-multi-release/music"
# config 里的 bgm 是全局默认，项目自带配乐时会误报；用 BGM_NOTICE=0 关掉。
if [ "$BGM_NOTICE" != "0" ] && [ -n "$CFG_BGM" ]; then
  case "$CFG_BGM" in
    "$MUSIC_DIR"/*)
      case "$DESC" in
        *"Kevin MacLeod"*) ;;
        *) echo "  ⚠ BGM 来自 CC-BY 曲库（$(basename "$CFG_BGM")），对外发布需在简介末尾署名："
           echo "      音乐: <曲名> - Kevin MacLeod (incompetech.com) / CC BY 4.0"
           echo "      （本片若用项目自带配乐，重跑时加 BGM_NOTICE=0 关掉这条提醒）" ;;
      esac
      ;;
  esac
fi

# ── 首帧黑帧预警 ────────────────────────────────────────────────
# 首帧纯黑时三平台自动封面会截到黑图（2026-12-07 实测）。不传 COVER 就强告警。
if [ -z "$COVER" ] && command -v ffmpeg >/dev/null 2>&1; then
  FIRST_FRAME="/tmp/video-release-frame-$$.jpg"
  if ffmpeg -y -hide_banner -loglevel error -ss 0 -i "$VIDEO" -frames:v 1 "$FIRST_FRAME" >/dev/null 2>&1; then
    BRIGHT=$(python3 -c "
from PIL import Image, ImageOps, ImageStat
import sys
try:
    print(round(ImageStat.Stat(ImageOps.grayscale(Image.open(sys.argv[1]))).mean[0], 1))
except Exception:
    print(-1)
" "$FIRST_FRAME" 2>/dev/null || echo -1)
    if [ "$BRIGHT" != "-1" ] && python3 -c "import sys; sys.exit(0 if float(sys.argv[1]) < 12 else 1)" "$BRIGHT"; then
      echo "  ⚠⚠ 首帧几乎全黑（平均亮度 ${BRIGHT}）。不传 COVER 时三平台会把黑图当封面，强烈建议传自定义封面。"
    fi
  fi
  rm -f "$FIRST_FRAME"
fi

SOURCE_VIDEO="$VIDEO"
# ── 视频体积前置检查 + 压缩闭环 ─────────────────────────────────
# 实测视频号上传 78MB 在 160 秒超时，压到 25MB 后 18 秒完成。
# 超阈值就转 final_web.mp4：按目标体积+时长反推码率，转完复查，仍超限二次压。
MAX_VIDEO_MB="${MAX_VIDEO_MB:-0}"
TARGET_VIDEO_MB="${TARGET_VIDEO_MB:-$MAX_VIDEO_MB}"

size_mb() { python3 -c "import os,sys; print(round(os.path.getsize(sys.argv[1])/1048576, 1))" "$1"; }
mb_gt() { python3 -c "import sys; sys.exit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)" "$1" "$2"; }

DURATION=$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$VIDEO" 2>/dev/null | cut -d. -f1)
case "$DURATION" in ''|0) DURATION=180 ;; esac
[ "$DURATION" -ge 10 ] 2>/dev/null || DURATION=180

# crf 是质量上限，maxrate 是硬顶；两者一起给才能让长片稳定落在目标体积内
transcode_once() {
  local src="$1" out="$2" target="$3" crf="$4"
  local kbps
  kbps=$(python3 -c "import sys; print(max(300, int(float(sys.argv[1])*8192/float(sys.argv[2]))-160))" "$target" "$DURATION")
  ffmpeg -y -hide_banner -loglevel error -i "$src" \
    -c:v libx264 -preset fast -crf "$crf" -maxrate "${kbps}k" -bufsize "$((kbps*2))k" \
    -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart "$out"
}

VIDEO_MB=$(du -m "$VIDEO" | cut -f1 | tr -d ' ')
if [ "$MAX_VIDEO_MB" != "0" ] && [ "$VIDEO_MB" -gt "$MAX_VIDEO_MB" ] 2>/dev/null; then
  WEB_VIDEO="$(dirname "$VIDEO")/final_web.mp4"
  NEED_TRANSCODE=1
  # 缓存只在同一源视频 + 体积达标时有效。源比压缩版新就必须重转，
  # 否则「存在即复用」会把上一次的压缩版当成这次的内容发出去（实测可复现）。
  if [ -f "$WEB_VIDEO" ] && [ ! "$VIDEO" -nt "$WEB_VIDEO" ]; then
    WEB_MB=$(size_mb "$WEB_VIDEO")
    if ! mb_gt "$WEB_MB" "$TARGET_VIDEO_MB"; then
      echo "  视频 ${VIDEO_MB}MB 超过 ${MAX_VIDEO_MB}MB，复用同源码的压缩版（${WEB_MB}MB）"
      NEED_TRANSCODE=0
    else
      echo "  压缩版 ${WEB_MB}MB 仍超目标 ${TARGET_VIDEO_MB}MB，重转"
    fi
  fi
  if [ "$NEED_TRANSCODE" = "1" ]; then
    echo "  视频 ${VIDEO_MB}MB 超过 ${MAX_VIDEO_MB}MB，正在转码（目标 ${TARGET_VIDEO_MB}MB / ${DURATION}s）…"
    # 转码失败不能靠 set -e 静默退出（那样退出码是 1，表里查不到）
    if ! transcode_once "$VIDEO" "$WEB_VIDEO" "$TARGET_VIDEO_MB" 24; then
      usage_fail "E_TRANSCODE_FAILED" "视频转码失败，原始文件仍在: $VIDEO" \
        "手动转一次看报错：ffmpeg -i \"$VIDEO\" -c:v libx264 -crf 24 out.mp4" \
        "或用 MAX_VIDEO_MB=0 跳过转码直接发原件（体积大，视频号可能超时）"
    fi
    OUT_MB=$(size_mb "$WEB_VIDEO")
    # 旧版「压完就发」漏过 300s 片压出 53MB 仍超 40MB 的情况（2026-12-07 实测）
    if mb_gt "$OUT_MB" "$TARGET_VIDEO_MB"; then
      LOWER_MB=$(python3 -c "import sys; print(max(0.1, round(float(sys.argv[1])*0.8, 2)))" "$TARGET_VIDEO_MB")
      echo "  首轮 ${OUT_MB}MB 仍超 ${TARGET_VIDEO_MB}MB，二次压缩（目标 ${LOWER_MB}MB）…"
      if ! transcode_once "$VIDEO" "$WEB_VIDEO" "$LOWER_MB" 30; then
        usage_fail "E_TRANSCODE_FAILED" "二次转码失败，原始文件仍在: $VIDEO" \
          "手动压：ffmpeg -i \"$VIDEO\" -c:v libx264 -crf 30 -maxrate 700k out.mp4" \
          "或 MAX_VIDEO_MB=0 直接发原件"
      fi
      OUT_MB=$(size_mb "$WEB_VIDEO")
    fi
    if mb_gt "$OUT_MB" "$TARGET_VIDEO_MB"; then
      usage_fail "E_TRANSCODE_STILL_LARGE" "两轮转码后仍为 ${OUT_MB}MB，超过目标 ${TARGET_VIDEO_MB}MB" \
        "调低目标重跑：TARGET_VIDEO_MB=25 ... bash release.sh" \
        "或直接发原件：MAX_VIDEO_MB=0 ... bash release.sh"
    fi
  fi
  VIDEO="$WEB_VIDEO"
  echo "  实际发布文件: $(basename "$VIDEO")  $(size_mb "$VIDEO")MB"
fi

# Resolve on both files so a derivative cannot lose its protection.
RISK=$(CONTENT_RISK="${CONTENT_RISK:-uncertain}" RELEASE_COPY="$COPY_HAYSTACK" \
  python3 "$SCRIPTS_DIR/visibility.py" "$SOURCE_VIDEO" "$VIDEO") \
  || usage_fail "E_CONTENT_RISK" "无法判定可见范围，停止上传" "检查 CONTENT_RISK 和本机私密作品标记"
case "$RISK" in
  standard) echo "内容已复核，沿用普通发布流程" ;;
  sensitive|uncertain) echo "内容风险 $RISK，仅允许自己可见。私密上传仍可能触发审核。" ;;
  *) usage_fail "E_CONTENT_RISK" "无有效风险判定" "停止上传" ;;
esac
[ -s "$SCRIPTS_DIR/visibility.mjs" ] || usage_fail "E_VISIBILITY_HELPER" "缺少可见范围检查程序" "恢复 visibility.mjs"

# 字数前置校验：能在启动浏览器之前发现的问题，不要留到浏览器里
TITLE_LEN=$(python3 -c "import sys; print(len(sys.argv[1]))" "$TITLE")
DESC_LEN=$(python3 -c "import sys; print(len(sys.argv[1]))" "$DESC")
echo "=========================================="
echo "  视频多平台发布"
echo "  平台: ${PLATFORMS}"
echo "  视频: $(basename "$VIDEO")  $(du -h "$VIDEO" | cut -f1)"
echo "  标题: ${TITLE}（${TITLE_LEN} 字）"
echo "  描述: ${DESC_LEN} 字"
echo "  话题: ${TOPICS:-（无）}"
echo "  模式: ${MODE}"
if [ "$ACCOUNT_STATE" = "on" ]; then
  echo "  账号锁定: 开（期望 ${ACCOUNT_NAMES}）"
else
  echo "  账号锁定: 关（config.json accounts.enforce，发错号不会被拦）"
fi
if [ -n "$SPACE_ID" ]; then echo "  空间: ${SPACE_ID}（复用现场）"; fi
echo "  日志: ${LOG}"
echo "=========================================="

echo "$DESC" | python3 -c "import sys; d=sys.stdin.read().rstrip('\n'); exit(0 if len(d)<=1000 else 1)" \
  || usage_fail "E_DESC_TOO_LONG" "描述超过 1000 字（当前 ${DESC_LEN}）" \
       "两个平台的描述上限都是 1000 字" \
       "精简后再跑"

# 话题转 JSON 数组
TOPICS_JSON=$(python3 -c "
import sys, json
raw = sys.argv[1] if len(sys.argv) > 1 else ''
items = [t.strip().lstrip('#') for t in raw.split(',') if t.strip()]
print(json.dumps(items, ensure_ascii=False))
" "$TOPICS")

EXIT_CODE=0
# ── 热点话题解析（在循环外做一次，结果全平台共用）──
HOT_JSON="[]"
if [ -n "$HOT_TOPICS" ] && [ -n "$DESC" ]; then
  if [ "$HOT_TOPICS" = "auto" ]; then
    HOT_PICKED=$(python3 "$SCRIPTS_DIR/hot_topics.py" --desc "$DESC" --pick "$HOT_TOPICS_MAX" --json 2>/dev/null || echo "[]")
  else
    HOT_PICKED=$(python3 -c "
import json, sys
print(json.dumps([{'word': w.strip(), 'hot': 0, 'score': 0} for w in sys.argv[1].split(',') if w.strip()], ensure_ascii=False))
" "$HOT_TOPICS")
  fi
  HOT_JSON="$HOT_PICKED"
  HOT_COUNT=$(python3 -c "import json,sys; print(len(json.loads(sys.argv[1])))" "$HOT_JSON")
  echo "  热点话题: $HOT_JSON"
fi

# ── 横版封面自动探测：covers/cover_4x3.png（gen_covers.py 产物）> assets/card_01_h.png ──
COVER_H="$COVER_HORIZONTAL"
if [ -z "$COVER_H" ] && [ -n "$PROJECT_ROOT" ]; then
  for CAND in "$PROJECT_ROOT/covers/cover_4x3.png" \
              "$PROJECT_ROOT/assets/card_01_h.png"; do
    if [ -f "$CAND" ]; then
      COVER_H="$CAND"
      echo "  横版封面(自动探测): $COVER_H"
      break
    fi
  done
fi

SUMMARY=""
FIRST_FAIL_RC=0        # CONTINUE_ON_FAIL=1 时保留第一个失败码，别被最后一个平台覆盖

for platform in "${PLATFORM_ARRAY[@]}"; do
  EXIT_CODE=0
  echo ""
  echo "────────────  ${platform}  ────────────"

  PARAMS_JSON=$(python3 -c "
import json, sys
# 话题合并：用户话题在前，热点话题在后，去重
topics = json.loads(sys.argv[5])
hot = json.loads(sys.argv[10])
have = set(topics)
for h in hot:
    w = h['word'].strip().lstrip('#')
    if w and w not in have:
        topics.append(w)
        have.add(w)
# 账号锁定：按平台取对应名字，没配就用 default；id 是指纹（视频号 finder / 抖音 uid）
acc = json.loads(sys.argv[14])
plat = sys.argv[1]
exp = acc.get('expected') or {}
names = exp.get(plat) or exp.get('default') or []
print(json.dumps({
    'platform': sys.argv[1],
    'contentRisk': sys.argv[15],
    'video': sys.argv[2],
    'title': sys.argv[3],
    'desc': sys.argv[4],
    'topics': topics,
    'hotTopics': [h['word'] for h in hot],
    'mode': sys.argv[6],
    'keepOnFail': sys.argv[7] == '1',
    'coverVertical': sys.argv[8],
    'coverHorizontal': sys.argv[9] or None,
    'spaceId': sys.argv[11] or None,
    'resume': sys.argv[12] == '1',
    'finish': sys.argv[13] == '1',
    'accounts': {
        'enforce': bool(acc.get('enforce')),
        'names': names,
        'id': (acc.get('ids') or {}).get(plat),
    },
}, ensure_ascii=False))
" "$platform" "$VIDEO" "$TITLE" "$DESC" "$TOPICS_JSON" "$MODE" "$KEEP_ON_FAIL" "$COVER" "$COVER_H" "$HOT_JSON" "$SPACE_ID" "$RESUME" "$FINISH" "$ACCOUNTS_JSON" "$RISK")

  MJS="$SCRIPTS_DIR/${platform}.mjs"
  if [ ! -f "$MJS" ]; then
    echo "缺少脚本: $MJS"
    # 不能直接 continue：那会跳过失败累计，结尾 exit "$FIRST_FAIL_RC" 变成 0，
    # 汇总里写着「失败(11)」而进程返回成功（实测可复现）。
    if [ "$FIRST_FAIL_RC" -eq 0 ]; then FIRST_FAIL_RC=11; fi
    SUMMARY="$SUMMARY\n  $platform  ❌ 失败(11) 缺脚本"
    if [ "${CONTINUE_ON_FAIL:-0}" != "1" ]; then break; fi
    continue
  fi

  # 把参数作为常量前置拼进去：ego-browser nodejs 不继承 shell 环境变量
  EGO_OUT="$(mktemp)"
  set +e
  {
    printf 'const PARAMS = %s;\n' "$PARAMS_JSON"
    cat "$SCRIPTS_DIR/visibility.mjs" "$MJS"
  } | ego-browser nodejs 2>&1 | tee "$EGO_OUT"
  RC_PIPE=("${PIPESTATUS[@]}")
  set -e

  # ego-browser 会把 node 的退出码统一改写成自己进程的 1，真实码只打了行日志：
  #   ego's nodejs process exited with code 11.
  # 所以 $? 不可信。优先取 FAILED 块里脚本自己声明的 exit，其次取那行日志，最后才退回管道码。
  RC_BLOCK=$(grep -oE '^exit     : [0-9]+' "$EGO_OUT" | tail -1 | grep -oE '[0-9]+$' || true)
  RC_MSG=$(grep -oE 'exited with code [0-9]+' "$EGO_OUT" | tail -1 | grep -oE '[0-9]+$' || true)
  # 汇总用的平台结果字段（必须在删临时文件之前取出）
  OK_BLOCK=$(grep -oE '=== OK \([^)]*\) ===' "$EGO_OUT" | tail -1 || true)
  P_STATE=$(printf '%s' "$OK_BLOCK" | sed -n 's/.*(\(.*\)).*/\1/p')
  P_URL=$(grep -E '^url      : ' "$EGO_OUT" | tail -1 | sed 's/^url      : //' || true)
  P_VF=$(grep -E '^verified : ' "$EGO_OUT" | tail -1 | sed 's/^verified : //' || true)
  P_MISS=$(grep -E '^topics_missing: ' "$EGO_OUT" | tail -1 | sed 's/^topics_missing: //' || true)
  P_COVER=$(grep -E '^cover    : ' "$EGO_OUT" | tail -1 | sed 's/^cover    : //' || true)
  AUDIENCE_CHECKED=$(grep -c '^audience_checked: self$' "$EGO_OUT" || true)
  rm -f "$EGO_OUT"

  if [ -n "$RC_BLOCK" ]; then
    EXIT_CODE=$RC_BLOCK
  elif [ -n "$RC_MSG" ]; then
    EXIT_CODE=$RC_MSG
  else
    EXIT_CODE=${RC_PIPE[1]:-0}
  fi

  # ego-browser 异常时可能返回 0 但脚本根本没跑完。没有 OK 块一律不算成功，
  # 否则 stage / draft / 卡死都会被汇总成「✅ 成功」。
  if [ "$EXIT_CODE" -eq 0 ] && [ -z "$OK_BLOCK" ]; then
    echo "  ⚠ 未见 === OK (...) === 块，判定为未确认（退出码 90）"
    EXIT_CODE=90
  fi

  if [ "$RISK" != standard ] && [ "$EXIT_CODE" -eq 0 ]; then
    if [ "$AUDIENCE_CHECKED" -eq 0 ] || [ "$P_STATE" = published ] ||
       { [ "$MODE" = publish ] && { [ "$AUDIENCE_CHECKED" -lt 2 ] || [ "$P_STATE" != submitted_pending_visibility ]; }; }; then
      echo "  ⚠ 可见范围缺少核验记录，先回查后台，禁止重发"
      EXIT_CODE=41
      P_STATE=visibility_unconfirmed
    elif [ "$P_STATE" = submitted_pending_visibility ]; then
      echo "  提交前已核实仅自己可见。请回查该作品实际权限，未确认前不要重发。"
    fi
  fi
  python3 "$SCRIPTS_DIR/release_receipt.py" record --risk "$RISK" --audience-checks "$AUDIENCE_CHECKED" \
     --video "$VIDEO" \
    --platform "$platform" --mode "$MODE" --state "${P_STATE:-failed}" \
    --exit "$EXIT_CODE" --url "${P_URL:-}" \
    || echo "  ⚠ 发布结果写入失败，请保留本次日志 $LOG"

  if [ "$EXIT_CODE" -eq 0 ]; then
    if [ "$P_STATE" = submitted_pending_visibility ]; then
      SUMMARY="$SUMMARY\n  $platform  已提交，后台可见范围待核实"
    else
      SUMMARY="$SUMMARY\n  $platform  ✅ ${P_STATE:-已确认}"
    fi
    [ -n "$P_URL" ] && SUMMARY="$SUMMARY  ${P_URL}"
    [ -n "$P_VF" ] && SUMMARY="$SUMMARY  核验=${P_VF}"
    [ -n "$P_MISS" ] && SUMMARY="$SUMMARY  未挂话题=${P_MISS}"
    [ -n "$P_COVER" ] && SUMMARY="$SUMMARY  封面=${P_COVER}"
  else
    if [ "$FIRST_FAIL_RC" -eq 0 ]; then FIRST_FAIL_RC=$EXIT_CODE; fi
    SUMMARY="$SUMMARY\n  $platform  ❌ 失败(退出码 $EXIT_CODE)"
    # 默认第一个平台失败就停，避免带着问题继续发下一个。
    # 想「能发的先发」就设 CONTINUE_ON_FAIL=1。
    if [ "${CONTINUE_ON_FAIL:-0}" != "1" ]; then
      SUMMARY="$SUMMARY\n  （已停止，后续平台未执行；要跳过失败继续发，设 CONTINUE_ON_FAIL=1）"
      break
    fi
  fi
done

echo ""
echo "=========================================="
echo -e "  结果${SUMMARY}"
echo "  日志: $LOG"
echo "=========================================="
exit "$FIRST_FAIL_RC"
