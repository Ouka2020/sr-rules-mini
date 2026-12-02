# sr-rules-mini

根据规则源文件自动生成 Shadowrocket 配置（`sr-rules.conf`）的小工具：支持把 `GEOSITE` 规则展开为 Shadowrocket 的 `DOMAIN` / `DOMAIN-SUFFIX` 规则，并定期从 v2fly 的 [domain-list-community](https://github.com/v2fly/domain-list-community) 同步域名数据。

## 工作原理

```mermaid
flowchart LR
    rules["rules.txt<br/>规则源"] --> gen["sr-rules-mini"]
    template["template.conf<br/>配置骨架"] --> gen
    data["domain-list-community<br/>v2fly 域名数据<br/>自动克隆 / 更新"] --> gen
    gen --> conf["sr-rules.conf<br/>生成产物"]
```

## 文件说明

| 文件 | 用途 |
| --- | --- |
| `rules.txt` | 规则源，支持 `GEOSITE` 展开 |
| `template.conf` | 配置骨架，提供 `[General]`、`[URL Rewrite]`、`[MITM]` 等静态段 |
| `sr-rules.conf` | 生成产物，请勿手动编辑 |
| `domain-list-community/` | v2fly 域名数据，由工具自动管理（已 gitignore） |

## 使用

要求：Python >= 3.12、[uv](https://docs.astral.sh/uv/)、git

```sh
uv run sr-rules-mini
```

每次执行会：

1. 检查 `domain-list-community`：不存在则 `git clone`（浅克隆），已存在则 `git pull` 更新
2. 解析 `rules.txt`，把 `GEOSITE` 行展开为具体域名规则
3. 以 `template.conf` 为骨架填充 `[Rule]` 段，生成 `sr-rules.conf`，并刷新首行 `# build time`（UTC）

## rules.txt 语法

普通规则行原样输出到 `[Rule]` 段，`#` 开头的行为注释：

```
# 示例
DOMAIN-SUFFIX,metacubex.one,Proxy
GEOSITE,google,Proxy
FINAL,Direct
```

`GEOSITE,<列表名>[@<属性>],<策略>` 会展开为多条规则，映射关系：

| domain-list-community 条目 | 生成规则 |
| --- | --- |
| `example.com` / `domain:example.com` | `DOMAIN-SUFFIX,example.com,<策略>` |
| `full:www.example.com` | `DOMAIN,www.example.com,<策略>` |
| `keyword:xxx` | `DOMAIN-KEYWORD,xxx,<策略>` |
| `regexp:...` | 跳过（Shadowrocket 不支持域名正则） |
| `include:other` | 递归展开子列表 |
| `@cn`、`@ads` 等属性 | 默认包含全部条目；`GEOSITE,google@cn` 仅取带该属性的条目 |

生成结果自动去重并保持声明顺序。

## 自动化

配置了 GitHub Actions：

- 每周一 03:19（北京时间）在 `main` 分支自动执行
- 产物有变化时由 `github-actions[bot]` 自动提交推送
