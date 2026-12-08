# 历史短视频脚本

把历史话题做成 60 秒或 3 分钟的口播脚本，附逐条事实核查、史料出处、画面素材建议和发布标签。

## 安装

把整个 `history-short-video` 目录复制到 Agent 的 Skill 目录。下面以 WorkBuddy 为例。

```bash
git clone https://github.com/Songhonglei/better-office-work.git
cd better-office-work
mkdir -p ~/.workbuddy/skills
cp -R skills/history-short-video ~/.workbuddy/skills/
```

Codex 可复制到 `~/.agents/skills/`。事实核查需要 Agent 能搜索和阅读网页，也可以提供可核对的原文。

## 使用

> 用 history-short-video，把北宋汴京夜市写成 60 秒口播。核对脚本中的关键史实，并附上出处。

详细流程见 [SKILL.md](SKILL.md)。采用 [MIT 许可证](LICENSE)。
