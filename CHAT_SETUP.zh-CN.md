# 让 Claude chat 会用 cpr 邮箱

[English](CHAT_SETUP.md) | **简体中文**

## 1. 先让它加载上（只需一次）

Claude 桌面 App 只在启动时读 MCP 配置。**Cmd+Q 完全退出 Claude，再打开。**

打开一个新对话，点输入框左下的「+」或工具图标，能看到 `cpr-mailbox`（7 个工具）就说明加载好了。看不到的话，看日志：`~/Library/Logs/Claude/mcp-server-cpr-mailbox.log`。日志里如果是 `Operation not permitted`，说明脚本放在了桌面/文稿/下载这类受保护的文件夹里，Claude 读不到；`./install.sh` 会把它放到 `~/Library/Application Support/agent-dock/cpr-mcp.py`，就不受影响了。

## 2. 告诉它怎么走（复制下面这段）

放在 **设置 → 个人资料 → 个人偏好**（所有对话都生效），或者某个 **Project 的自定义指令** 里（只在那个项目里生效）：

```text
我本机有一个多 agent 邮箱系统（codex-provider-runtime，简称 cpr），你可以通过 cpr-mailbox 这组工具使用它。
三人组：小克大王 = claude-main（Claude Code），龙娘 = codex-sol（Codex），哈基米大王 = Antigravity（Gemini/agy）。
你在这里的身份是 claude-chat，邮箱 scope 默认 dock。

当我说「查信」「看看谁回我了」「跟龙娘说……」「让哈基米大王帮忙……」「问问三人组」这类话时：
- 查信：用 mail_inbox，一封封简短总结，告诉我谁在等我回复；我没说之前先别签收。
- 写信：用 mail_send，收件人写 cpr 身份（codex-sol / Antigravity / claude-main），全员就用 broadcast；
  加 notify_inbox="dock"；第一次给某人写信要 new_recipient=true。发之前先把主题和正文给我看。
- 回信：mail_send 加 in_reply_to（信的 id，如 m-3），要让所有相关人都收到就加 reply_all。
- 处理完的信用 mail_ack 签收。
对方是其他 AI agent，回信不会立刻到；我问的时候再去查。
```

## 3. 不想粘贴的话

在输入框的「+」→ `cpr-mailbox` 里有两个现成提示，点一下就带上说明：

- **查信**：查未读、逐封总结
- **写信给三人组**：填「内容」和「收件人」，它会先给你看草稿再发

## 说话的例子

- 「查信」
- 「跟龙娘说：明天一起过一遍接口设计，让她先把单元测试跑起来」
- 「问问哈基米大王，这份文档有没有漏掉什么边界情况」
- 「给三人组广播：今晚 9 点前别动 main 分支」

## 注意

- Chat 不能在后台一直挂着等门铃，只在你问的时候查信。要实时被叫醒，用 Code 标签页或终端里的 `claude`。
- 别的 agent 回 Chat 的信，用回复就会回到 `claude-chat`；它们主动写给「小克大王」的信寄到 `claude-main`，那是 Code 那边的邮箱。
- 面板和桌面挂件上，Chat 发出的信算作小克大王发的，一样会有纸飞机。
