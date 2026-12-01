# Swap 安全扩容（fn-swap-expand）

> 开发者 / Developer: **Herman**

面向飞牛 fnOS 的第三方应用：**安全地给 NAS 追加 swap**，并管理 swap 的查看、调整与移除。

## 它解决什么

NAS 内存吃紧时，系统自带 swap 往往已满。本应用只做一件事：**新增独立 swap 文件并启用**，
**绝不 `swapoff`、绝不重建系统现有的 `/swapfile`**，避免低内存换页时把系统搞崩（OOM）。

## 功能

- **安全追加**：目标必须是未被使用的新文件路径；追加前校验文件系统（ext2/3/4、xfs）、剩余空间、是否已存在/已启用。
- **开机自启**：写入 `/etc/fstab` 的独立标记块（`# fnswap:begin/end`，带 `nofail`），并保留 fstab 备份；提供「修复开机自启」一键补写缺失条目。
- **移除任意 swap**：含系统/外部 swap；带内存安全校验（可用内存 + 其它活动 swap 空闲是否足够承接已用数据）；移除改为**后台迁移 + 前端轮询**，大 swap 不再因网关响应超时报错。
- **swappiness 调整 / 恢复**：0–100，可写入 `/etc/sysctl.d` 持久化，支持恢复首次调整前的原值。
- **占用 Swap 的程序**：读取 `/proc/*/status` 的 `VmSwap`，按进程名聚合，可展开全部。

## 安全设计

- 只追加、不覆盖；remove 仅清理自身写入的 fstab 标记块/条目，不影响 `/boot/efi` 等系统行。
- fstab 操作前自动备份；写入前确保换行，避免标记粘连到上一行。
- 停止 swap 前做内存安全校验，避免 OOM；中断时 swapoff 会安全回退，不会丢数据/半残。

## 安装

1. 在应用中心「手动安装」，上传 `fn-swap-expand.fpk`（未签名包，系统可能提示“未经验证”，确认来源后继续）。
2. 打开「Swap 安全扩容」，设置大小（默认 8192 MB）与路径（默认 `/swapfile2`），点「追加并启用」。
3. 状态表「开机自启」列显示是否已写入 fstab；若旧数据缺条目，点「修复开机自启」。

## 构建

需要 fnOS 自带的 `fnpack`：

```bash
fnpack build -d fn-swap-expand --nosign   # 无开发者证书时加 --nosign（未签名，自用/调试）
# 有 fnOS 开发者证书时可省略 --nosign
```

## 目录结构

```
manifest              # 应用元数据
config/               # privilege(run-as root)、resource
cmd/                  # 生命周期脚本（无后台进程，start/stop 为空操作）
wizard/install        # 安装向导提示
app/ui/index.cgi      # CGI 后端：status / add / remove / repair-fstab / swappiness / swapusage
app/ui/config         # iframe 入口配置
app/www/              # 前端 index.html / app.js / style.css
app/ui/images/        # 图标 64/128/256
```

## 变更记录

见 [CHANGELOG.md](CHANGELOG.md)（当前 **v1.1.6**）。

## 许可

MIT，见 [LICENSE](LICENSE)。

---

（本项目由 Herman 开发并维护；欢迎 issue / PR。）
