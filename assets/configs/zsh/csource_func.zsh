# csource - 在 zsh 中 source csh 脚本
# 用法: csource <csh-script> [args...]

csource() {
    if [ $# -eq 0 ]; then
        echo "Usage: csource <csh-script> [args...]" >&2
        return 1
    fi

    local script="$1"
    shift

    if [ ! -f "$script" ]; then
        echo "Error: script not found: $script" >&2
        return 1
    fi

    # 获取脚本绝对路径
    script=$(cd "$(dirname "$script")" && pwd)/$(basename "$script")

    # 有些系统只装了 tcsh，没有 csh 软链接，两个名字都试一下
    local csh_bin
    csh_bin=$(command -v csh 2>/dev/null)
    if [ -z "$csh_bin" ]; then
        csh_bin=$(command -v tcsh 2>/dev/null)
    fi
    if [ -z "$csh_bin" ]; then
        echo "Error: csh or tcsh not found" >&2
        return 1
    fi

    # 获取执行前的环境
    local before_env=$(mktemp)
    env > "$before_env"

    # 创建临时文件存储执行后的环境
    local after_env=$(mktemp)

    # 在 csh 中执行脚本
    "$csh_bin" << EOCSH > /dev/null 2>&1
source "$script" $@
env > "$after_env"
EOCSH

    # 比较环境变量
    typeset -A before_vars
    local key value
    while IFS='=' read -r key value; do
        if [ -n "$key" ]; then
            before_vars[$key]="$value"
        fi
    done < "$before_env"

    typeset -A after_vars
    while IFS='=' read -r key value; do
        if [ -n "$key" ]; then
            after_vars[$key]="$value"
        fi
    done < "$after_env"

    # 如果变量被新增或修改，导入到当前环境
    for key in "${(@k)after_vars}"; do
        case "$key" in
            PWD|OLDPWD|SHLVL|_|PPID|BASH_SUBSHELL|ZSH_SUBSHELL)
                continue
                ;;
        esac
        if [ "${before_vars[$key]}" != "${after_vars[$key]}" ]; then
            export "$key"="${after_vars[$key]}"
        fi
    done

    # 脚本里 unsetenv 掉的变量，zsh 侧也要 unset，否则会残留旧值
    for key in "${(@k)before_vars}"; do
        case "$key" in
            PWD|OLDPWD|SHLVL|_|PPID|BASH_SUBSHELL|ZSH_SUBSHELL)
                continue
                ;;
        esac
        if (( ! ${+after_vars[$key]} )); then
            unset "$key"
        fi
    done

    # 清理临时文件
    rm -f "$before_env" "$after_env"
}
