#!/bin/bash
# Swap 安全扩容 —— fnOS 应用 CGI 后端
# 设计原则：只“追加”独立的 swap 文件，绝不关闭/重建系统现有 swap。
# 任何删除操作都只针对本应用记录在 managed.list 里的文件，并先做内存安全校验。

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
APPNAME="fn-swap-expand"
WWW_DIR="/var/apps/${APPNAME}/target/www"
ETC_DIR="${TRIM_PKGETC:-/var/apps/${APPNAME}/etc}"
CONF_FILE="${ETC_DIR}/swap.conf"
MANAGED_FILE="${ETC_DIR}/managed.list"
FSTAB="/etc/fstab"

D_CONFIG_SIZE=8192
D_CONFIG_PATH="/swapfile2"
D_CONFIG_AUTO=true
D_SWAPPINESS=10
SWAPPINESS_ORIG_FILE="${ETC_DIR}/swappiness.orig"
SYSCTL_FILE="/etc/sysctl.d/99-fnswap-swappiness.conf"
PORT_FILE="${ETC_DIR}/port.conf"

mkdir -p "${ETC_DIR}" 2>/dev/null
touch "${MANAGED_FILE}" 2>/dev/null

json_header() {
  echo "Content-Type: application/json; charset=utf-8"
  echo "Cache-Control: no-store"
  echo ""
}
esc() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' | tr '\n' ' '; }
fail() { json_header; printf '{"ok":false,"error":"%s"}\n' "$(esc "$1")"; exit 0; }
ok_json() { json_header; printf '%s\n' "$1"; exit 0; }

read_body() {
  local len="${CONTENT_LENGTH:-0}"
  [ "$len" -gt 0 ] 2>/dev/null || { echo ""; return; }
  head -c "$len"
}
# 从扁平 JSON body 里取字段（值为字符串/数字/布尔）
jget() {
  printf '%s' "$BODY" | grep -oE "\"$1\"[[:space:]]*:[[:space:]]*(\"[^\"]*\"|[0-9]+|true|false)" \
    | head -1 | sed -E 's/.*:[[:space:]]*//' | tr -d '"'
}

load_conf() {
  SIZE_MB="$D_CONFIG_SIZE"; SAVED_PATH="$D_CONFIG_PATH"; AUTO_ENABLE="$D_CONFIG_AUTO"
  if [ -r "${CONF_FILE}" ]; then
    local v
    v=$(grep -E '^size_mb=' "${CONF_FILE}" | head -1 | cut -d= -f2); [ -n "${v:-}" ] && SIZE_MB="$v"
    v=$(grep -E '^path=' "${CONF_FILE}" | head -1 | cut -d= -f2);    [ -n "${v:-}" ] && SAVED_PATH="$v"
    v=$(grep -E '^auto_enable=' "${CONF_FILE}" | head -1 | cut -d= -f2); [ -n "${v:-}" ] && AUTO_ENABLE="$v"
  fi
}
save_conf() {
  {
    echo "size_mb=${1}"
    echo "path=${2}"
    echo "auto_enable=${3}"
  } > "${CONF_FILE}"
}
# 读取安装向导设定的端口（仅记录/展示，不监听）；非法/缺失回落 8099
read_port() {
  local p=""
  [ -r "${PORT_FILE}" ] && p=$(grep -E '^port=' "${PORT_FILE}" | head -1 | cut -d= -f2)
  case "$p" in ''|*[!0-9]*) p=8099 ;; esac
  if ! { [ "$p" -ge 1 ] 2>/dev/null && [ "$p" -le 65535 ] 2>/dev/null; }; then p=8099; fi
  echo "$p"
}

valid_path() {
  # 绝对路径，仅 / 及 [A-Za-z0-9._-]，不允许 ..
  local p="$1"
  [ -n "$p" ] || return 1
  case "$p" in /*) : ;; *) return 1 ;; esac
  printf '%s' "$p" | grep -qE '^/[A-Za-z0-9._/-]+$' || return 1
  case "$p" in *..*) return 1 ;; esac
  [ "$p" != "/" ] || return 1
  return 0
}
is_active_swap() { grep -qE "^$1[[:space:]]" /proc/swaps 2>/dev/null; }
fstab_has_entry() { awk -v p="$1" '$1==p && $3=="swap"{f=1} END{exit !f}' "${FSTAB}" 2>/dev/null; }
mem_available_kb() { awk '/^MemAvailable:/{print $2}' /proc/meminfo; }

fstab_add_block() {
  local p="$1"
  cp -a "${FSTAB}" "${FSTAB}.fnswap.bak.$(date +%s)" 2>/dev/null || true
  [ -f "${FSTAB}.fnswap.bak" ] || cp -a "${FSTAB}" "${FSTAB}.fnswap.bak" 2>/dev/null || true
  # 已存在（含旧版粘连情形）就不再重复追加
  fstab_has_entry "${p}" && return 0
  grep -qxF "# fnswap:begin ${p}" "${FSTAB}" 2>/dev/null && return 0
  # 确保文件以换行结尾，避免新块被粘到上一行末尾
  [ -n "$(tail -c1 "${FSTAB}" 2>/dev/null)" ] && printf '\n' >> "${FSTAB}"
  {
    echo "# fnswap:begin ${p}"
    echo "${p} none swap sw,pri=5,nofail 0 0"
    echo "# fnswap:end ${p}"
  } >> "${FSTAB}"
}

fstab_remove_block() {
  local p="$1" tmp="${FSTAB}.fnswap.tmp.$$"
  cp -a "${FSTAB}" "${FSTAB}.fnswap.bak.$(date +%s)" 2>/dev/null || true
  # 先剥离“粘在其它行尾”的 begin 标记（只去掉标记、保留原行），再删除本路径的块
  awk -v p="$p" '
    {
      stripped = 0
      marker = "# fnswap:begin " p
      if (length($0) >= length(marker) && substr($0, length($0)-length(marker)+1) == marker) {
        $0 = substr($0, 1, length($0)-length(marker))
        sub(/[[:space:]]+$/, "", $0)
        stripped = 1
      }
      if (stripped && $0 == "") next
      if ($0 == "# fnswap:begin " p) next
      if ($0 == "# fnswap:end " p)   next
      if (index($0, p " ") == 1 && $0 ~ /(^|[[:space:]])swap([[:space:],]|$)/) next
      print
    }
  ' "${FSTAB}" > "${tmp}" 2>/dev/null && cat "${tmp}" > "${FSTAB}"
  rm -f "${tmp}"
}
managed_has() { grep -qxF "$1" "${MANAGED_FILE}" 2>/dev/null; }
managed_add() { managed_has "$1" || echo "$1" >> "${MANAGED_FILE}"; }
managed_del() {
  local p="$1" tmp="${MANAGED_FILE}.tmp.$$"
  awk -v p="$p" '$0!=p{print}' "${MANAGED_FILE}" > "${tmp}" 2>/dev/null && cat "${tmp}" > "${MANAGED_FILE}"
  rm -f "${tmp}"
}

build_status() {
  load_conf
  local port; port=$(read_port)
  local uid root=false; uid=$(id -u 2>/dev/null); [ "$uid" = "0" ] && root=true
  local swap_tot=0 swap_used=0 mem_tot=0 mem_avail=0
  mem_tot=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
  mem_avail=$(mem_available_kb)
  # /proc/swaps 汇总
  swap_tot=$(awk 'NR>1{s+=$3} END{print s+0}' /proc/swaps)
  swap_used=$(awk 'NR>1{s+=$4} END{print s+0}' /proc/swaps)
  local swlist="" first=1 f t sz us pri mark
  while read -r f t sz us pri; do
    [ "$f" = "Filename" ] && continue
    [ -z "${f:-}" ] && continue
    if managed_has "$f"; then mark="managed"; else mark="system"; fi
    local pst=false; fstab_has_entry "${f}" && pst=true
    [ $first -eq 0 ] && swlist="${swlist},"
    first=0
    swlist="${swlist}{\"file\":\"$(esc "$f")\",\"type\":\"$(esc "$t")\",\"size_kb\":${sz:-0},\"used_kb\":${us:-0},\"priority\":$( [ "${pri:-}" = "-1" ] && echo 0 || echo "${pri:-0}" ),\"managed\":\"${mark}\",\"persisted\":${pst}}"
  done < /proc/swaps
  local managed_json="" m firstm=1
  while IFS= read -r m; do
    [ -z "${m:-}" ] && continue
    [ $firstm -eq 0 ] && managed_json="${managed_json},"
    firstm=0
    managed_json="${managed_json}\"$(esc "$m")\""
  done < "${MANAGED_FILE}"
  local swappiness; swappiness=$(cat /proc/sys/vm/swappiness 2>/dev/null || echo "")
  local sw_orig=""; [ -r "${SWAPPINESS_ORIG_FILE}" ] && sw_orig=$(cat "${SWAPPINESS_ORIG_FILE}" 2>/dev/null)
  local sw_persist=false; [ -f "${SYSCTL_FILE}" ] && sw_persist=true
  local sw_orig_json="null"; case "${sw_orig:-}" in ''|*[!0-9]*) : ;; *) sw_orig_json="${sw_orig}" ;; esac
  local body
  body=$(cat <<JSON
{"ok":true,"root":${root},"port":${port},"swappiness":${swappiness:-0},"swappiness_original":${sw_orig_json},"swappiness_persist":${sw_persist},"mem_total_kb":${mem_tot:-0},"mem_available_kb":${mem_avail:-0},"swap_total_kb":${swap_tot:-0},"swap_used_kb":${swap_used:-0},"swaps":[${swlist}],"managed":[${managed_json}],"defaults":{"size_mb":${SIZE_MB:-0},"path":"$(esc "$SAVED_PATH")","auto_enable":${AUTO_ENABLE}}}
JSON
)
  ok_json "$body"
}

do_add() {
  [ "$(id -u)" = "0" ] || fail "需要 root 权限运行（请在应用内通过页面操作）。"
  BODY=$(read_body)
  local size p auto
  size=$(jget size_mb); p=$(jget path); auto=$(jget auto_enable)
  case "$size" in ''|*[!0-9]*) fail "大小必须是正整数（MB）。" ;; esac
  [ "$size" -ge 128 ] || fail "建议至少 128MB。"
  [ -n "${p:-}" ] || fail "路径不能为空。"
  valid_path "$p" || fail "路径非法：只允许绝对路径，字符限 / A-Za-z0-9 . _ -，且不能含 ..。"

  is_active_swap "$p" && fail "该路径已是活动 swap，请换一个路径（本应用不会改动现有 swap）。"
  [ -e "$p" ] && fail "文件已存在：${p}，请换路径或先确认它不是系统交换文件。"

  local dir; dir=$(dirname "$p")
  [ -d "$dir" ] || fail "目录不存在：${dir}"
  # ext4 在 coreutils 的 `stat -f -c %T` 里常被报成 "ext2/ext3"（同一魔数），
  # 因此优先用 findmnt 取真实类型，并对 "ext2/ext3" 视作 ext 家族放行。
  local fstype; fstype=$(findmnt -n -o FSTYPE -T "$dir" 2>/dev/null)
  [ -z "$fstype" ] && fstype=$(stat -f -c %T "$dir" 2>/dev/null)
  case "$fstype" in
    ext2|ext3|ext4|ext2/ext3|xfs) : ;;
    *) fail "文件系统 ${fstype:-未知} 不支持 swap（需 ext2/3/4 或 xfs）。" ;;
  esac

  local avail; avail=$(df -Pm "$dir" 2>/dev/null | awk 'NR==2{print $4}')
  case "$avail" in ''|*[!0-9]*) fail "无法读取可用空间。" ;; esac
  [ "$avail" -ge $((size + 256)) ] || fail "剩余空间不足：可用 ${avail}MB，需要 $((size + 256))MB。"

  umask 077
  if ! fallocate -l "${size}M" "$p" 2>/dev/null; then
    dd if=/dev/zero of="$p" bs=1M count="$size" status=none 2>/dev/null || { rm -f "$p"; fail "创建交换文件失败。"; }
  fi
  chmod 600 "$p"
  if ! mkswap "$p" >/dev/null 2>&1; then rm -f "$p"; fail "mkswap 失败。"; fi
  if ! swapon -p 5 "$p" >/dev/null 2>&1; then rm -f "$p"; fail "swapon 失败（内核拒绝启用交换）。"; fi

  fstab_add_block "$p"
  managed_add "$p"

  local auto_norm=false; [ "$auto" = "true" ] && auto_norm=true
  save_conf "$size" "$p" "$auto_norm"
  build_status
}

do_remove() {
  [ "$(id -u)" = "0" ] || fail "需要 root 权限。"
  BODY=$(read_body)
  local p; p=$(jget path)
  [ -n "${p:-}" ] || fail "缺少路径。"
  valid_path "$p" || fail "路径非法。"
  if ! is_active_swap "$p" && [ ! -e "$p" ]; then
    fail "该路径既不是活动 swap 也不存在：${p}"
  fi
  if is_active_swap "$p"; then
    local used avail other_free total_room
    used=$(awk -v f="$p" '$1==f{print $4}' /proc/swaps 2>/dev/null); used=${used:-0}
    avail=$(mem_available_kb); avail=${avail:-0}
    # swapoff 会把页迁到其它仍启用的 swap，故把“其它 swap 的空闲”也算作可承接空间
    other_free=$(awk -v f="$p" 'NR>1 && $1!=f {fr=$3-$4; if(fr>0) s+=fr} END{print s+0}' /proc/swaps)
    total_room=$((avail + other_free))
    if [ "$total_room" -lt $((used + 131072)) ]; then
      fail "空间不足以安全停用该 swap：已用 ${used}KB，可用内存 ${avail}KB + 其它 swap 空闲 ${other_free}KB 不足。已拒绝，避免 OOM。"
    fi
    swapoff "$p" 2>/dev/null || fail "swapoff 失败（可能仍需更多内存，请稍后再试）。"
  fi
  if [ -f "$p" ]; then rm -f "$p" 2>/dev/null; fi
  fstab_remove_block "$p"
  managed_del "$p"
  build_status
}

# 把当前所有活动 swap 文件补写进 /etc/fstab（修复“缺少开机自启”）
do_repair_fstab() {
  [ "$(id -u)" = "0" ] || fail "需要 root 权限运行（请在应用内通过页面操作）。"
  local f
  while read -r f _rest; do
    [ "$f" = "Filename" ] && continue
    [ -z "${f:-}" ] && continue
    case "$f" in /*) : ;; *) continue ;; esac
    [ -f "$f" ] || continue
    fstab_has_entry "${f}" || fstab_add_block "$f"
  done < /proc/swaps
  build_status
}

do_swappiness() {
  [ "$(id -u)" = "0" ] || fail "需要 root 权限运行（请在应用内通过页面操作）。"
  BODY=$(read_body)
  local val persist
  val=$(jget value); persist=$(jget persist)
  case "$val" in ''|*[!0-9]*) fail "swappiness 必须是 0-100 的整数。" ;; esac
  [ "$val" -le 100 ] || fail "swappiness 必须在 0-100 之间。"
  local cur; cur=$(cat /proc/sys/vm/swappiness 2>/dev/null || echo "")
  # 首次调整前记录原始值，供“恢复”使用
  if [ ! -f "${SWAPPINESS_ORIG_FILE}" ]; then printf '%s\n' "${cur:-60}" > "${SWAPPINESS_ORIG_FILE}" 2>/dev/null || true; fi
  echo "$val" > /proc/sys/vm/swappiness 2>/dev/null || fail "写入 swappiness 失败（需 root 且内核允许）。"
  if [ "$persist" = "true" ]; then
    mkdir -p "$(dirname "${SYSCTL_FILE}")" 2>/dev/null || true
    printf '# managed by fn-swap-expand\nvm.swappiness = %s\n' "$val" > "${SYSCTL_FILE}" 2>/dev/null || true
  else
    rm -f "${SYSCTL_FILE}" 2>/dev/null || true
  fi
  build_status
}

do_swappiness_restore() {
  [ "$(id -u)" = "0" ] || fail "需要 root 权限运行（请在应用内通过页面操作）。"
  local target=60
  [ -f "${SWAPPINESS_ORIG_FILE}" ] && target=$(cat "${SWAPPINESS_ORIG_FILE}" 2>/dev/null)
  case "${target:-}" in ''|*[!0-9]*) target=60 ;; esac
  [ "$target" -le 100 ] || target=60
  echo "$target" > /proc/sys/vm/swappiness 2>/dev/null || fail "恢复 swappiness 失败。"
  rm -f "${SYSCTL_FILE}" 2>/dev/null || true
  build_status
}

# 列出当前有数据驻留在 swap 中的进程（按 /proc/*/status 的 VmSwap），并给出按进程名聚合
do_swapusage() {
  local tmp; tmp=$(mktemp 2>/dev/null || echo "/tmp/fnswap.$$")
  : > "$tmp"
  local st name vm pid
  for st in /proc/[0-9]*/status; do
    [ -r "$st" ] || continue
    name=$(awk -F'\t' '/^Name:/{print $2; exit}' "$st" 2>/dev/null)
    vm=$(awk '/^VmSwap:/{print $2; exit}' "$st" 2>/dev/null)
    [ -n "${vm:-}" ] || continue
    [ "$vm" -gt 0 ] 2>/dev/null || continue
    pid=$(basename "$(dirname "$st")")
    printf '%s\t%s\t%s\n' "$name" "$pid" "$vm" >> "$tmp"
  done
  local cnt total
  cnt=$(wc -l < "$tmp" 2>/dev/null | tr -d ' ')
  total=$(awk -F'\t' '{s+=$3} END{print s+0}' "$tmp")
  local TAB; TAB=$(printf '\t')
  local procs byname
  procs=$(sort -t"$TAB" -k3,3nr "$tmp" 2>/dev/null | head -100 | awk -F'\t' 'BEGIN{first=1}{gsub(/\\/,"\\\\",$1);gsub(/"/,"\\\"",$1);if(!first)printf ",";first=0;printf "{\"name\":\"%s\",\"pid\":%s,\"swap_kb\":%s}",$1,$2,$3}')
  byname=$(awk -F'\t' '{s[$1]+=$3;c[$1]++} END{for(n in s) printf "%s\t%s\t%s\n",n,s[n],c[n]}' "$tmp" 2>/dev/null | sort -t"$TAB" -k2,2nr | head -60 | awk -F'\t' 'BEGIN{first=1}{gsub(/\\/,"\\\\",$1);gsub(/"/,"\\\"",$1);if(!first)printf ",";first=0;printf "{\"name\":\"%s\",\"swap_kb\":%s,\"procs\":%s}",$1,$2,$3}')
  rm -f "$tmp"
  local body
  body=$(printf '{"ok":true,"count":%s,"total_swap_kb":%s,"procs":[%s],"byname":[%s]}' "${cnt:-0}" "${total:-0}" "$procs" "$byname")
  ok_json "$body"
}

serve_static() {
  local f="$1"
  case "$f" in
    ""|"/"|"/index.html")
      echo "Content-Type: text/html; charset=utf-8"; echo ""
      cat "${WWW_DIR}/index.html" 2>/dev/null || echo "<h1>UI 资源缺失：${WWW_DIR}/index.html</h1>";;
    "/app.js")
      echo "Content-Type: application/javascript; charset=utf-8"; echo ""
      cat "${WWW_DIR}/app.js" 2>/dev/null || echo "";;
    "/style.css")
      echo "Content-Type: text/css; charset=utf-8"; echo ""
      cat "${WWW_DIR}/style.css" 2>/dev/null || echo "";;
    *)
      echo "Content-Type: text/plain; charset=utf-8"; echo ""; echo "404";;
  esac
}

ACTION="${PATH_INFO:-}"
[ -z "$ACTION" ] && ACTION="${QUERY_STRING:-}"
METHOD="${REQUEST_METHOD:-GET}"

case "$ACTION" in
  */api/status|/api/status) build_status ;;
  */api/add|/api/add)
      [ "$METHOD" = "POST" ] || fail "POST only"
      do_add ;;
  */api/remove|/api/remove)
      [ "$METHOD" = "POST" ] || fail "POST only"
      do_remove ;;
  */api/repair-fstab|/api/repair-fstab)
      [ "$METHOD" = "POST" ] || fail "POST only"
      do_repair_fstab ;;
  */api/swappiness/restore|/api/swappiness/restore)
      [ "$METHOD" = "POST" ] || fail "POST only"
      do_swappiness_restore ;;
  */api/swappiness|/api/swappiness)
      [ "$METHOD" = "POST" ] || fail "POST only"
      do_swappiness ;;
  */api/swapusage|/api/swapusage)
      do_swapusage ;;
  *)
      # 规范化静态路径：取 /api 之前的最后一段
      base=$(echo "$ACTION" | sed -E 's#^.*index\.cgi##')
      serve_static "${base:-/}" ;;
esac
exit 0
