# 变更记录（CHANGELOG）

## v1.1.6
- 「移除 swap」改为**后台迁移 + 前端轮询进度**：移除大 swap（需迁移较多已用数据）时不再因网关响应超时报“无法访问页面/非 JSON”，日志显示“正在迁移… / ✅ 已完成”。

## v1.1.5
- 新增「修复开机自启」按钮与「开机自启」状态列。
- 持久化判定改为按“是否真有 `xxx none swap` 条目”，修复旧版标记粘连导致 `/swapfile` 误判未持久化、以及可能重复写入的问题。
- 写入 fstab 前补换行，避免标记粘到上一行末尾。

## v1.1.4
- 补齐前端 UI：新增「修复开机自启」入口与「开机自启」列（v1.1.3 只有后端接口无按钮）。

## v1.1.3
- fstab 精确匹配（`grep -qxF`）修复 `/swapfile` 被 `/swapfile2` 前缀误命中。
- 新增 `api/repair-fstab`：把已启用但 fstab 缺失的 swap 补写进 fstab。
- 「移除」内存校验改为计入“其它活动 swap 的空闲容量”，便于迁移后删除。

## v1.1.2
- 允许移除**任意** swap（含系统/外部，不再限于本应用创建），保留内存安全校验。

## v1.1.1
- 「占用 Swap 的程序」列表支持展开全部 / 收起。

## v1.1.0
- 新增 swappiness 查看 / 调整 / 恢复（可持久化到 `/etc/sysctl.d`）。
- 新增「占用 Swap 的程序」列表（按进程名聚合）。

## v1.0.4
- 署名与文档：maintainer=Herman，补 README / LICENSE(MIT) / .gitignore / release 工作流。

## v1.0.3
- fstab 追加补换行、swap 行加 `nofail`、移除精准并清理粘连标记。

## v1.0.2
- 修复 ext4 被 `stat` 报成 `ext2/ext3` 导致的误判（改用 `findmnt` 取 FSTYPE）；补全 PATH 以确保 mkswap/swapon 可调用。

## v1.0.1
- 修复根路径静态页 CGI 缺少 `Content-Type` 头导致 nginx 500。

## v1.0.0
- 初版：安全追加独立 swap 文件。
