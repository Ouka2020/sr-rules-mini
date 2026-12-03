# sr-rules-mini

根据规则源自动生成 Shadowrocket 配置（`sr-rules.conf`）的小工具：以 [cfw-parse](https://github.com/Ouka2020/cfw-parse) 的 `rules.yaml` 为规则源，把 `GEOSITE` / `GEOIP` 规则展开为 Shadowrocket 的域名 / IP 规则，并定期从 v2fly 的 [domain-list-community](https://github.com/v2fly/domain-list-community) 与 Loyalsoldier 的 [geoip](https://github.com/Loyalsoldier/geoip) 同步数据。

## 工作原理

```mermaid
flowchart LR
    rules["cfw-parse/rules.yaml<br/>规则源"] --> gen["sr-rules-mini"]
    template["template.conf<br/>配置骨架"] --> gen
    data["geosite 域名数据<br/>解析"] --> gen
    ip["geoip IP 数据<br/>解析"] --> gen
    gen --> conf["sr-rules.conf<br/>生成产物"]
```

## 文件说明

| 文件 | 用途 |
| --- | --- |
| `cfw-parse/rules.yaml` | 规则源（仅检出 `rules.yaml` 的稀疏克隆），由工具自动拉取/更新；`reject` / `proxy` 两段，支持 `GEOSITE` 和 `GEOIP` 展开 |
| `template.conf` | 配置骨架，提供 `[General]`、`[URL Rewrite]`、`[MITM]` 等静态段 |
| `sr-rules.conf` | 生成产物，请勿手动编辑 |
| `domain-list-community/` | `GEOSITE` 数据（仅 `data` 目录，稀疏克隆），由工具自动管理，每次执行同步到远端最新 |
| `geoip/` | `GEOIP` 数据（仅 `text` 目录，稀疏克隆），由工具自动管理，每次执行同步到远端最新 |
| `cfw-parse/` | 规则源镜像（仅 `rules.yaml`，稀疏克隆），由工具自动管理，每次执行同步到远端最新 |

## 使用

要求：Python >= 3.12、[uv](https://docs.astral.sh/uv/)、git

```sh
uv run sr-rules-mini
```

需要查看调试信息（如正则到 `DOMAIN-WILDCARD`/`URL-REGEX` 的逐条转换过程）时，追加 `debug` 参数：

```sh
uv run sr-rules-mini debug
```

每次执行会：

1. 检查 `cfw-parse/rules.yaml`：不存在则以稀疏克隆方式拉取（仅检出 `rules.yaml`），已存在则同步到远端最新
2. 检查 `GEOSITE` 和 `GEOIP` 数据镜像：不存在则稀疏克隆，已存在则同步到远端最新
3. 解析 `cfw-parse/rules.yaml`，把 `GEOSITE` 和 `GEOIP` 条目展开为具体域名规则
4. 以 `template.conf` 为骨架填充 `[Rule]` 段，生成 `sr-rules.conf`，并更新构建时间（UTC 时间）

数据镜像采用 `fetch` + `reset --hard` 对齐远端：`geoip` 的 `release` 分支会被周期性强推，浅克隆后无法快进，直接丢弃本地偏离。镜像目录均已加入 `.gitignore`，可随时重建。

## rules.yaml 语法

规则源为 `cfw-parse/rules.yaml`，含两个列表分段，按 `reject`、`proxy` 的顺序原样输出到 `[Rule]` 段：

```yaml
# 固定走 REJECT 的完整规则
reject:
  - GEOSITE,category-ads-all,REJECT

# 需要走代理的规则前缀（不含目标策略组）
proxy:
  - GEOSITE,google
  - DOMAIN-SUFFIX,metacubex.one
```

`reject` 段条目自带策略，原样使用；`proxy` 段条目缺少策略，自动补默认策略 `Proxy`。

`GEOSITE,<列表名>[@<属性>][,<策略>]` 会展开为多条规则，映射关系：

| geo 条目 | 生成规则 |
| --- | --- |
| `example.com` / `domain:example.com` | `DOMAIN-SUFFIX,example.com,<策略>` |
| `full:www.example.com` | `DOMAIN,www.example.com,<策略>` |
| `keyword:xxx` | `DOMAIN-KEYWORD,xxx,<策略>` |
| `regexp:...` | 优先转 `DOMAIN-WILDCARD`：字面保留，`\d` `\w` `[...]` 等单字符转 `?`，可变长度转 `*`，选择组 `(a|b)` 拆多条，`(^|\.)` 拆裸域 + 子域两条；无法表达时回退 `URL-REGEX`：末尾 `$` 改为 `/`、补协议头锚定、量词字符类转 `[a-z]*`，含逗号跳过 |
| `include:other` | 递归展开子列表 |
| `@cn`、`@ads` 等属性 | 默认包含全部条目；`GEOSITE,google@cn` 仅取带该属性的条目 |

`GEOIP,<列表名>[,<策略>]` 从 `geoip/text/<列表名>.txt` 展开：IPv4 CIDR 转为 `IP-CIDR,<cidr>,<策略>`，IPv6 CIDR 转为 `IP-CIDR6,<cidr>,<策略>`。

生成结果按 `<类型>,<值>` 全局去重并保持声明顺序，策略冲突时保留首次出现的策略；`GEOSITE`/`GEOIP` 省略策略时默认使用 `Proxy`。

## 自动化

配置了 GitHub Actions：

- 每周一 03:19（北京时间）定时执行；`main` 分支上 `template.conf`、`src/sr_rules_mini/**` 或工作流文件变更时也会触发
- 生成前把 `rules.yaml`、geosite、geoip 同步到远端最新
- 产物有变化时由 `github-actions[bot]` 自动提交推送
