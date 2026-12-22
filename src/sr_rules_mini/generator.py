"""根据 cvr-parse/rules.yaml 生成 Shadowrocket 配置 sr-rules.conf。"""

import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml
from loguru import logger

ROOT = Path(__file__).resolve().parents[2]

CVR_PARSE_DIR = ROOT / "cvr-parse"
CVR_PARSE_REPO = "https://github.com/Ouka2020/cvr-parse.git"
CVR_PARSE_BRANCH = "main"
RULES_FILE = CVR_PARSE_DIR / "rules.yaml"
TEMPLATE_FILE = ROOT / "template.conf"
CONF_FILE = ROOT / "sr-rules.conf"

GEOSITE_DIR = ROOT / "domain-list-community"
GEOSITE_REPO = "https://github.com/v2fly/domain-list-community.git"
GEOSITE_BRANCH = "master"

GEOIP_DIR = ROOT / "geoip"
GEOIP_REPO = "https://github.com/Loyalsoldier/geoip.git"
GEOIP_BRANCH = "release"

# 未显式指定策略的规则默认使用此策略
DEFAULT_POLICY = "PROXY"
# reject 段条目未显式指定策略时补此策略
REJECT_POLICY = "REJECT"
# rules.yaml 不再提供兜底规则，统一追加在 [Rule] 段末尾
FINAL_RULE = "MATCH,DIRECT"

# debug 模式下显示调试信息（如正则转换过程）
DEBUG = False


def run(cmd: list[str], cwd: Path | None = None) -> None:
    """执行外部命令(10 分钟超时)；输出写入 debug 日志，失败时记录错误后抛出。"""
    try:
        result = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        logger.error(f"命令执行超时：{' '.join(cmd)}")
        raise
    except subprocess.CalledProcessError as exc:
        if exc.stderr:
            logger.error(exc.stderr.strip())
        raise
    for line in (result.stdout + result.stderr).splitlines():
        if line.strip():
            logger.debug(line)


def update_mirror(path: Path, branch: str) -> None:
    """把数据镜像同步到远端分支最新提交（镜像可重建，允许丢弃本地偏离）。"""
    # release 类分支会被周期性强推，浅克隆后无法快进，只能 fetch 后硬重置
    run(["git", "-C", str(path), "fetch", "--depth", "1", "origin", branch])
    run(["git", "-C", str(path), "reset", "--hard", "FETCH_HEAD"])


def ensure_cvr_parse() -> None:
    """确保 cvr-parse 规则源可用（仅检出 rules.yaml），缺失时稀疏克隆，已存在时同步到远端最新。"""
    if RULES_FILE.exists():
        logger.info("正在更新 cvr-parse 规则源...")
        update_mirror(CVR_PARSE_DIR, CVR_PARSE_BRANCH)
        logger.info("cvr-parse 规则源更新完成")
        return
    if (CVR_PARSE_DIR / ".git").exists():
        # 目录已存在但规则文件缺失（如上游分支暂无 rules.yaml），按镜像重新同步
        logger.info("正在恢复 cvr-parse 规则源...")
        update_mirror(CVR_PARSE_DIR, CVR_PARSE_BRANCH)
        logger.info("cvr-parse 规则源恢复完成")
        return
    logger.info("正在下载 cvr-parse 规则源...")
    run(
        [
            "git",
            "clone",
            "--filter=blob:none",
            "--sparse",
            "--depth",
            "1",
            "--no-checkout",
            "-b",
            CVR_PARSE_BRANCH,
            CVR_PARSE_REPO,
            str(CVR_PARSE_DIR),
        ]
    )
    run(
        [
            "git",
            "-C",
            str(CVR_PARSE_DIR),
            "sparse-checkout",
            "set",
            "--no-cone",
            "rules.yaml",
        ]
    )
    run(["git", "-C", str(CVR_PARSE_DIR), "checkout"])
    logger.info("cvr-parse 规则源下载完成")


def ensure_domain_list() -> None:
    """确保 domain-list-community 数据可用（仅 data 目录），缺失时稀疏克隆，已存在时拉取更新。"""
    # 以 data/0x0 作为仓库已存在的标记文件
    if (GEOSITE_DIR / "data" / "0x0").exists():
        logger.info("正在更新 geosite 数据...")
        update_mirror(GEOSITE_DIR, GEOSITE_BRANCH)
        logger.info("geosite 数据更新完成")
        return
    logger.info("正在下载 geosite 数据...")
    run(
        [
            "git",
            "clone",
            "--filter=blob:none",
            "--sparse",
            "--depth",
            "1",
            "--no-checkout",
            "-b",
            GEOSITE_BRANCH,
            GEOSITE_REPO,
            str(GEOSITE_DIR),
        ]
    )
    run(["git", "-C", str(GEOSITE_DIR), "sparse-checkout", "set", "--no-cone", "data/"])
    run(["git", "-C", str(GEOSITE_DIR), "checkout"])
    logger.info("geosite 数据下载完成")


def ensure_geoip() -> None:
    """确保 geoip 数据可用（仅 text 目录），缺失时稀疏克隆，已存在时拉取更新。"""
    # 以 text/cn.txt 作为仓库已存在的标记文件
    if (GEOIP_DIR / "text" / "cn.txt").exists():
        logger.info("正在更新 geoip 数据...")
        update_mirror(GEOIP_DIR, GEOIP_BRANCH)
        logger.info("geoip 数据更新完成")
        return
    logger.info("正在下载 geoip 数据...")
    run(
        [
            "git",
            "clone",
            "--filter=blob:none",
            "--sparse",
            "--depth",
            "1",
            "--no-checkout",
            "-b",
            GEOIP_BRANCH,
            GEOIP_REPO,
            str(GEOIP_DIR),
        ]
    )
    run(["git", "-C", str(GEOIP_DIR), "sparse-checkout", "set", "--no-cone", "text/"])
    run(["git", "-C", str(GEOIP_DIR), "checkout"])
    logger.info("geoip 数据下载完成")


def preprocess_regexp(regexp: str) -> str:
    """把 geosite 域名正则预处理为 URL-REGEX 规则值。"""
    # 域名开头或点子域 → 可选的任意子域前缀
    pattern = regexp.replace("(^|\\.)", "(.*\\.)?")
    # [a-z]{2,6} 一类量词字符类改为通配符，同时消除逗号
    pattern = re.sub(r"\[([^\]]+)\]\{\d+,\d+\}", r"[\1]*", pattern)
    # 开头的 ^ 由协议锚定替代
    pattern = pattern.removeprefix("^")
    # 末尾 $ 改为 /，匹配域名后的路径起始符
    if pattern.endswith("$"):
        pattern = pattern.removesuffix("$") + "/"
    return f"^https?://{pattern}"


def _transform_to_wildcard(fragment: str) -> str | None:
    """把不含分组的正则片段转为 DOMAIN-WILDCARD 文本；无法表达时返回 None。"""
    out: list[str] = []
    i, n = 0, len(fragment)
    while i < n:
        c = fragment[i]
        if c == "\\":
            if i + 1 >= n:
                return None
            nxt = fragment[i + 1]
            if nxt == ".":
                atom: str | None = "."
            elif nxt in "dwsS":
                atom = None  # \d \w \s \S 等字符类占位
            elif nxt in r"-_+*?()[]{}|^$":
                atom = nxt  # 转义字面字符
            else:
                return None
            i += 2
        elif c == "[":
            j = fragment.find("]", i + 1)
            # 取反字符类无法用通配符表达
            if j == -1 or fragment[i + 1 : i + 2] == "^":
                return None
            atom = None
            i = j + 1
        elif c in "()|^$*+?{}":
            return None
        elif c == ".":
            atom = "?"  # 任意单字符
            i += 1
        else:
            atom = c
            i += 1

        # 读取紧跟的量词
        quant = ""
        if i < n and fragment[i] in "*+?":
            quant = fragment[i]
            i += 1
        elif i < n and fragment[i] == "{":
            j = fragment.find("}", i)
            if j == -1:
                return None
            quant = fragment[i : j + 1]
            if not re.fullmatch(r"\{\d+(?:,\d*)?\}", quant):
                return None
            i = j + 1

        bounded = bool(quant) and ("," in quant)
        if atom is None or atom == "?":
            # 单字符原子（字符类 / 任意字符）：单次用 ?，可空或可变长度用 *，定长 {m} 用 m 个 ?
            if quant == "":
                out.append("?")
            elif quant in ("*", "+") or quant == "?" or bounded:
                out.append("*")
            else:
                out.append("?" * int(quant[1:-1]))
        else:
            if quant == "":
                out.append(atom)
            elif quant in ("*", "+") or quant == "?" or bounded:
                out.append(atom + "*")
            else:
                out.append(atom * int(quant[1:-1]))
    return re.sub(r"\*+", "*", "".join(out))


def regexp_to_wildcards(regexp: str) -> list[str] | None:
    """尝试把域名正则转换为 DOMAIN-WILDCARD 值列表；无法合理表达时返回 None。"""
    pattern = regexp
    subdomain = False
    if pattern.startswith("(^|\\.)"):
        subdomain = True
        pattern = pattern.removeprefix("(^|\\.)")
    elif pattern.startswith("^"):
        pattern = pattern.removeprefix("^")
    if pattern.endswith("$"):
        pattern = pattern.removesuffix("$")

    # 选择组按笛卡尔积展开（通配符语法不支持选择）
    results = [pattern]
    while True:
        expanded: list[str] = []
        changed = False
        for item in results:
            match = None
            for m in re.finditer(r"\(([^()]*\|[^()]*)\)", item):
                # (?:...) 等扩展语法无法转通配符，交给回退路径
                if not m.group(1).startswith("?"):
                    match = m
                    break
            if match is None:
                expanded.append(item)
                continue
            changed = True
            prefix, suffix = item[: match.start()], item[match.end() :]
            for option in match.group(1).split("|"):
                expanded.append(prefix + option + suffix)
        results = expanded
        if not changed:
            break

    values: list[str] = []
    for item in results:
        wc = _transform_to_wildcard(item)
        if wc is None or not re.fullmatch(r"[A-Za-z0-9.*?-]+", wc):
            return None
        values.append(wc)
        if subdomain:
            # (^|\.) 含裸域与子域两种形态，通配符需拆两条
            values.append(f"*.{wc}")
    return list(dict.fromkeys(values))


def expand_geosite(name: str) -> list[str]:
    """把 geosite 列表名（可带 @attr 过滤）展开为 Shadowrocket 规则条目。"""
    code, _, attr = name.partition("@")
    # domain-list-community 的文件名均为小写
    code = code.lower()
    cache: dict[str, list[tuple[str, str, frozenset[str]]]] = {}

    def walk(
        list_name: str, stack: tuple[str, ...] = ()
    ) -> list[tuple[str, str, frozenset[str]]]:
        """递归展开列表，返回（规则类型, 值, 属性集合）条目列表。"""
        if list_name in cache:
            return cache[list_name]
        if list_name in stack:
            return []
        path = GEOSITE_DIR / "data" / list_name
        if not path.exists():
            raise FileNotFoundError(
                f"domain-list-community 中不存在列表 {list_name}（由 {name} 引用）"
            )
        result: list[tuple[str, str, frozenset[str]]] = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            tokens = line.split()
            entry = tokens[0]
            entry_attrs = frozenset(tok.removeprefix("@") for tok in tokens[1:])
            if entry.startswith("include:"):
                sub = walk(entry.removeprefix("include:"), stack + (list_name,))
                # include 带属性时只引入子列表中带相应属性的条目
                if entry_attrs:
                    sub = [item for item in sub if item[2] & entry_attrs]
                result.extend(sub)
                continue
            if entry.startswith("full:"):
                result.append(("DOMAIN", entry.removeprefix("full:"), entry_attrs))
            elif entry.startswith("domain:"):
                result.append(
                    ("DOMAIN-SUFFIX", entry.removeprefix("domain:"), entry_attrs)
                )
            elif entry.startswith("keyword:"):
                result.append(
                    ("DOMAIN-KEYWORD", entry.removeprefix("keyword:"), entry_attrs)
                )
            elif entry.startswith("regexp:"):
                regexp = entry.removeprefix("regexp:")
                logger.debug(f"正则 [{list_name}]: {regexp}")
                wildcards = regexp_to_wildcards(regexp)
                if wildcards is not None:
                    for wc in wildcards:
                        logger.debug(f"  -> DOMAIN-WILDCARD,{wc}")
                        result.append(("DOMAIN-WILDCARD", wc, entry_attrs))
                else:
                    pattern = preprocess_regexp(regexp)
                    if "," in pattern:
                        # 逗号会破坏 Shadowrocket 规则的字段分隔
                        logger.warning(f"正则含逗号无法直接输出，已跳过：{pattern}")
                    else:
                        logger.debug(f"  -> URL-REGEX,{pattern}")
                        result.append(("URL-REGEX", pattern, entry_attrs))
            else:
                result.append(("DOMAIN-SUFFIX", entry, entry_attrs))
        cache[list_name] = result
        return result

    items = walk(code)
    # 顶层列表名带 @attr 时同样过滤
    if attr:
        items = [item for item in items if attr in item[2]]
    entries: list[str] = []
    for rule_type, value, _ in items:
        item = f"{rule_type},{value}"
        if item not in entries:
            entries.append(item)
    return entries


def expand_geoip(name: str) -> list[str]:
    """把 geoip 列表名展开为 Shadowrocket IP 规则条目。"""
    # geoip 的文件名均为小写，数据来自 text/<name>.txt
    code = name.lower()
    path = GEOIP_DIR / "text" / f"{code}.txt"
    if not path.exists():
        raise FileNotFoundError(f"geoip 中不存在列表 {code}")
    entries: list[str] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        # 含冒号的为 IPv6 地址，转 IP-CIDR6；否则为 IPv4，转 IP-CIDR
        item = f"{'IP-CIDR6' if ':' in line else 'IP-CIDR'},{line}"
        if item not in seen:
            seen.add(item)
            entries.append(item)
    return entries


def load_rule_lines() -> list[str]:
    """读取 cvr-parse/rules.yaml，返回按序排列的规则行：reject 段在前，proxy 段在后。"""
    if not RULES_FILE.exists():
        raise FileNotFoundError(f"未找到规则源文件 {RULES_FILE}")
    data = yaml.safe_load(RULES_FILE.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise TypeError(f"{RULES_FILE} 顶层应为映射结构")
    unknown = set(data) - {"reject", "proxy"}
    if unknown:
        raise ValueError(
            f"{RULES_FILE} 含未知分段：{', '.join(sorted(map(str, unknown)))}"
        )
    lines: list[str] = []
    for section in ("reject", "proxy"):
        entries = data.get(section)
        if entries is None:
            continue
        if not isinstance(entries, list):
            raise TypeError(f"{RULES_FILE} 的 {section} 段应为列表")
        for entry in entries:
            line = str(entry).strip()
            parts = [part.strip() for part in line.split(",")]
            # reject 段条目可能不含策略（第二段即策略的类型除外），补 REJECT
            if (
                section == "reject"
                and len(parts) == 2
                and parts[0].upper() not in {"FINAL", "MATCH"}
            ):
                line = f"{line},{REJECT_POLICY}"
            # proxy 条目不含策略，由 build_rules 补默认策略
            lines.append(line)
    return lines


def build_rules() -> list[str]:
    "解析 cvr-parse/rules.yaml，展开 GEOSITE 条目，返回 [Rule] 段的规则行（末尾补 FINAL,DIRECT）。"
    rules: list[str] = []
    seen: dict[str, str] = {}
    deduped = 0
    conflicts = 0

    def append(rule: str) -> None:
        """按 TYPE,VALUE 全局去重，保留首次出现的策略。"""
        nonlocal deduped, conflicts
        rule = rule.strip()
        key = ",".join(rule.split(",")[:2])
        if key in seen:
            deduped += 1
            if rule != seen[key]:
                conflicts += 1
            return
        seen[key] = rule
        rules.append(rule)

    for raw in load_rule_lines():
        line = raw.strip()
        if not line:
            continue
        parts = [part.strip() for part in line.split(",")]
        kind = parts[0].upper()
        if kind in {"GEOSITE", "GEOIP"}:
            if len(parts) == 2:
                parts.append(DEFAULT_POLICY)
            if len(parts) != 3:
                raise ValueError(f"规则条目格式应为 {kind},<列表名>[,<策略>]：{raw}")
            _, name, policy = parts
            expanded = expand_geosite(name) if kind == "GEOSITE" else expand_geoip(name)
            if not expanded:
                raise ValueError(f"规则条目 {kind},{name} 未展开出任何规则")
            logger.debug(f"{kind},{name} 展开为 {len(expanded)} 条规则 -> {policy}")
            for item in expanded:
                append(f"{item},{policy}")
        else:
            # 普通规则重新拼接各字段，保证逗号两侧无空格
            # 缺策略时补默认策略（FINAL/MATCH 的第二段即策略，不处理）
            if len(parts) == 2 and parts[0].upper() not in {"FINAL", "MATCH"}:
                parts.append(DEFAULT_POLICY)
            append(",".join(parts))
    # 兜底规则始终放在最后
    append(FINAL_RULE)
    if deduped:
        logger.debug(
            f"全局去重 {deduped} 条重复规则"
            + (
                f"（其中 {conflicts} 条策略冲突，保留首次出现的策略）"
                if conflicts
                else ""
            )
        )
    return rules


def write_conf(rules: list[str]) -> None:
    """以 template.conf 为骨架生成 sr-rules.conf, 刷新构建时间并填充 [Rule] 段。"""
    if not TEMPLATE_FILE.exists():
        raise FileNotFoundError(f"未找到配置模板 {TEMPLATE_FILE}")
    text = TEMPLATE_FILE.read_text(encoding="utf-8")

    utc_now = datetime.now(UTC)
    build_line = f"# build time: UTC {utc_now.strftime('%Y-%m-%d %H:%M:%S')}"
    if re.search(r"^# build time:.*$", text, flags=re.MULTILINE):
        text = re.sub(
            r"^# build time:.*$", build_line, text, count=1, flags=re.MULTILINE
        )
    else:
        text = f"{build_line}\n{text}"

    lines: list[str] = []
    in_rule = False
    replaced = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "[Rule]":
            in_rule = True
            replaced = True
            lines.append(line)
            lines.extend(rules)
            continue
        if in_rule:
            if stripped.startswith("["):
                in_rule = False
                lines.append("")
                lines.append(line)
            continue
        lines.append(line)
    if not replaced:
        raise ValueError(f"{TEMPLATE_FILE} 中未找到 [Rule] 段")
    CONF_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    global DEBUG
    DEBUG = any(arg in {"debug", "--debug"} for arg in sys.argv[1:])
    # 非 debug 模式只输出 INFO 及以上级别
    logger.remove()
    logger.add(
        sys.stderr,
        level="DEBUG" if DEBUG else "INFO",
        format=(
            "<green>{time:HH:mm:ss}</green> | "
            "<level>{level: <7}</level> | "
            "<level>{message}</level>"
        ),
    )
    try:
        ensure_cvr_parse()
        ensure_domain_list()
        ensure_geoip()
        write_conf(build_rules())
        logger.success("生成成功")
    except Exception as exc:
        logger.error(f"生成失败: {exc}")
        if DEBUG:
            raise
        raise SystemExit(1)
