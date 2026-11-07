# 用 Tailscale Serve 从公司 Windows 访问家里的 Mac

StoryWall 的服务只监听 `127.0.0.1`。公司电脑要录音，浏览器必须处在安全上下文里：`https://` 或 `localhost`。`http://100.x.x.x` 不是安全上下文，麦克风会被关掉。

## 要你自己做的事

这些步骤由你在家里的 Mac 上执行。安装脚本和开发过程都不会登录你的 Tailscale，也不会改 tailnet 策略。

1. 自己安装并登录 Tailscale。
2. 把机器名改成不含真实姓名、公司名或项目名的名字，然后再开 HTTPS。机器名会进入证书透明度日志。
3. 在 Tailscale 管理页打开 HTTPS。
4. 只对 StoryWall 的本机端口做 Serve，例如：

```bash
tailscale serve --bg 47231
```

Serve 把 `https://<机器名>.<tailnet>.ts.net` 转到 `127.0.0.1:47231`。它只在你的 tailnet 里可见。

5. 在 StoryWall 的环境里加上对应来源，否则浏览器的修改请求会被 Origin 检查拒绝：

```bash
export STORYWALL_EXTRA_ORIGINS="https://你的机器名.你的tailnet.ts.net"
```

6. 在公司浏览器打开那个 HTTPS 地址，再用应用自己的账户登录。Tailscale 身份头不能代替应用登录。

## 明确不要做的事

- 不要执行 `tailscale funnel`。Funnel 会把端口公开到公网。
- 只安装 Tailscale 或只使用 Serve，不会自动公开服务。
- 检查脚本只读 `tailscale serve status` / `tailscale funnel status`，不关闭你的其他服务，也不改策略。
- 不使用 Cloudflare Tunnel。v1 没有公网域名。

## 如果公司电脑不能装 Tailscale

v1 就没有远程访问。不能因此改成公网方案。这要在公司 Windows 上实际确认。

## 证书

用 Serve 申请的证书会自动续期。手动 `tailscale cert` 的证书大约 90 天到期，需要自己续。开启 HTTPS 之后，`http://机器名` 仍然可能不加密，录音不要走那个地址。
