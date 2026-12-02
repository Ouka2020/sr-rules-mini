"""根据 rules.txt 生成 Shadowrocket 配置 sr-rules.conf。"""

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOMAIN_LIST_DIR = ROOT / "domain-list-community"
DOMAIN_LIST_REPO = "https://github.com/v2fly/domain-list-community.git"
RULES_FILE = ROOT / "rules.txt"
TEMPLATE_FILE = ROOT / "template.conf"
CONF_FILE = ROOT / "sr-rules.conf"
# 未显式指定策略的规则默认使用此策略
DEFAULT_POLICY = "Proxy"


def ensure_domain_list() -> None:
    """确保 domain-list-community 数据可用，缺失时克隆仓库，已存在时拉取更新。"""
    # 以 data/0x0 作为仓库已存在的标记文件
    if (DOMAIN_LIST_DIR / "data" / "0x0").exists():
        print(f"正在更新 geosite 数据...", end="")
        subprocess.run(
            ["git", "-C", str(DOMAIN_LIST_DIR), "pull", "--ff-only"],
            check=True,
        )
    else:
        print(f"正在下载 geosite 数据...", end="")
        subprocess.run(
            ["git", "clone", "--depth", "1",
             DOMAIN_LIST_REPO, str(DOMAIN_LIST_DIR)],
            check=True,
        )

    print("完成")


def expand_geosite(name: str) -> list[str]:
    """把 geosite 列表名（可带 @attr 过滤）展开为 Shadowrocket 规则条目。"""
    code, _, attr = name.partition("@")
    # domain-list-community 的文件名均为小写
    code = code.lower()
    entries: list[str] = []
    seen_names: set[str] = set()
    seen_entries: set[str] = set()
    skipped_regexp = 0

    def add(rule_type: str, value: str) -> None:
        item = f"{rule_type},{value}"
        if item not in seen_entries:
            seen_entries.add(item)
            entries.append(item)

    def walk(list_name: str) -> None:
        nonlocal skipped_regexp
        if list_name in seen_names:
            return
        seen_names.add(list_name)
        path = DOMAIN_LIST_DIR / "data" / list_name
        if not path.exists():
            raise FileNotFoundError(
                f"domain-list-community 中不存在列表 {list_name}（由 {name} 引用）"
            )
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            tokens = line.split()
            entry, attrs = tokens[0], tokens[1:]
            if entry.startswith("include:"):
                walk(entry.removeprefix("include:"))
                continue
            # 指定 @attr 时只保留带该属性的条目
            if attr and f"@{attr}" not in attrs:
                continue
            if entry.startswith("full:"):
                add("DOMAIN", entry.removeprefix("full:"))
            elif entry.startswith("domain:"):
                add("DOMAIN-SUFFIX", entry.removeprefix("domain:"))
            elif entry.startswith("keyword:"):
                add("DOMAIN-KEYWORD", entry.removeprefix("keyword:"))
            elif entry.startswith("regexp:"):
                skipped_regexp += 1
            else:
                add("DOMAIN-SUFFIX", entry)

    walk(code)
    if skipped_regexp:
        print(
            f"警告：GEOSITE,{name} 中有 {skipped_regexp} 条 regexp 规则，"
            "Shadowrocket 不支持域名正则，已跳过"
        )
    return entries


def build_rules() -> list[str]:
    """解析 rules.txt，展开 GEOSITE 行，返回 [Rule] 段的规则行。"""
    if not RULES_FILE.exists():
        raise FileNotFoundError(f"未找到规则源文件 {RULES_FILE}")
    rules: list[str] = []
    for lineno, raw in enumerate(
        RULES_FILE.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            rules.append(line)
            continue
        parts = [part.strip() for part in line.split(",")]
        if parts[0].upper() == "GEOSITE":
            if len(parts) == 2:
                parts.append(DEFAULT_POLICY)
            if len(parts) != 3:
                raise ValueError(
                    f"rules.txt 第 {lineno} 行格式应为 GEOSITE,<列表名>[,<策略>]：{raw}"
                )
            _, name, policy = parts
            expanded = expand_geosite(name)
            if not expanded:
                raise ValueError(
                    f"rules.txt 第 {lineno} 行 GEOSITE,{name} 未展开出任何规则"
                )
            print(f"GEOSITE,{name} 展开为 {len(expanded)} 条规则 -> {policy}")
            rules.extend(f"{item},{policy}" for item in expanded)
        else:
            # 普通规则缺策略时补默认策略（FINAL/MATCH 的第二段即策略，不处理）
            if len(parts) == 2 and parts[0].upper() not in {"FINAL", "MATCH"}:
                rules.append(f"{parts[0]},{parts[1]},{DEFAULT_POLICY}")
            else:
                rules.append(line)
    return rules


def write_conf(rules: list[str]) -> None:
    """以 template.conf 为骨架生成 sr-rules.conf，刷新构建时间并填充 [Rule] 段。"""
    if not TEMPLATE_FILE.exists():
        raise FileNotFoundError(f"未找到配置模板 {TEMPLATE_FILE}")
    text = TEMPLATE_FILE.read_text(encoding="utf-8")

    utc_now = datetime.now(timezone.utc)
    build_line = f"# build time: UTC {utc_now.strftime('%Y-%m-%d %H:%M:%S')}"
    if re.search(r"^# build time:.*$", text, flags=re.M):
        text = re.sub(r"^# build time:.*$", build_line,
                      text, count=1, flags=re.M)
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
    ensure_domain_list()
    rules = build_rules()
    write_conf(rules)
    print(f"生成成功")
