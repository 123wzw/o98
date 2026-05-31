# Code Impact Analyzer

基于 Python + FastAPI + Ollama + Tree-sitter 的代码变更影响分析工具。

## 功能特性

- **Git 集成**: 自动解析 Git commit 差异，识别变更文件和函数
- **多语言 AST 解析**: 使用 Tree-sitter 解析 Python/JavaScript/TypeScript/Java/Go 等语言的抽象语法树
- **调用图提取**: 构建函数调用图，识别函数间依赖关系
- **LLM 智能分析**: 通过本地 Ollama (Llama3/CodeLlama) 智能评估变更影响范围
- **风险评估**: 自动评估变更风险等级（low/medium/high/critical）
- **API 服务**: 提供 FastAPI 后端接口
- **CLI 工具**: 命令行界面，支持本地分析和历史查看
- **Git Hook**: 可作为 pre-commit 钩子，在提交前自动分析
- **历史存储**: SQLite 存储分析历史

## 项目结构

```
o98/
├── code_analyzer/
│   ├── __init__.py          # 包初始化
│   ├── config.py            # 配置文件
│   ├── database.py          # SQLite 数据库模型
│   ├── git_utils.py         # Git diff 解析工具
│   ├── ast_parser.py        # Tree-sitter AST 解析器
│   ├── llm_analyzer.py      # Ollama LLM 分析模块
│   └── analysis_service.py  # 核心分析服务
├── hooks/
│   └── pre-commit           # Git pre-commit 钩子脚本
├── main.py                  # FastAPI 服务入口
├── cli.py                   # CLI 工具入口
├── requirements.txt         # Python 依赖
└── README.md                # 本文件
```

## 安装

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 安装 Ollama

1. 从 [ollama.ai](https://ollama.ai/) 下载并安装 Ollama
2. 拉取 Llama3 或 CodeLlama 模型:

```bash
ollama pull llama3
# 或
ollama pull codellama
```

3. 启动 Ollama 服务（默认端口 11434）

## 使用方法

### CLI 工具

#### 分析单个 commit

```bash
# 分析 HEAD commit
python cli.py analyze /path/to/repo

# 分析指定 commit
python cli.py analyze /path/to/repo --commit abc123

# 不使用 LLM，只做快速静态分析
python cli.py analyze /path/to/repo --no-llm

# 输出 JSON 格式
python cli.py analyze /path/to/repo -o json
```

#### 查看分析历史

```bash
# 查看所有历史
python cli.py history

# 筛选指定仓库
python cli.py history --repo /path/to/repo

# 显示最近 50 条
python cli.py history -n 50
```

#### 查看详细结果

```bash
python cli.py show 1  # 查看 ID 为 1 的分析结果
```

#### 启动 API 服务

```bash
python cli.py server
# 或
python cli.py server --host 0.0.0.0 --port 8000
```

#### 安装 Git Hook

```bash
python cli.py install-hook /path/to/repo
```

### API 服务

启动服务后，访问 `http://localhost:8000/docs` 查看 Swagger 文档。

#### 分析 Commit

```http
GET /analyze?repo_path=/path/to/repo&commit_hash=abc123
POST /analyze
Content-Type: application/json

{
  "repo_path": "/path/to/repo",
  "commit_hash": "abc123",
  "use_llm": true
}
```

#### 查看历史

```http
GET /history?repo_path=/path/to/repo&limit=20
```

#### 获取结果

```http
GET /results/{id}
```

## 配置环境变量

```bash
# Ollama 服务地址
export OLLAMA_BASE_URL=http://localhost:11434

# 使用的模型
export OLLAMA_MODEL=llama3

# 数据库路径
export DATABASE_URL=sqlite:///./analysis.db

# API 地址（用于 Git Hook）
export CODE_ANALYZER_API=http://localhost:8000
```

## 支持的语言

- Python (.py)
- JavaScript (.js)
- TypeScript (.ts)
- Java (.java)
- Go (.go)
- C/C++ (.c, .cpp)
- Rust (.rs)

## 工作原理

1. **Git 差异解析**: 提取 commit 中变更的文件和代码行
2. **AST 解析**: 使用 Tree-sitter 解析源代码，提取函数定义和调用关系
3. **调用图构建**: 构建全局函数调用图，识别依赖关系
4. **变更函数识别**: 确定哪些函数被修改（基于行号匹配）
5. **LLM 分析**: 将变更信息和调用图传给 LLM，评估:
   - 公共函数签名是否变更
   - 返回值变化是否影响调用者
   - 函数行为是否有重大改变
   - 受影响的模块列表和风险等级
6. **结果存储**: 将分析结果存入 SQLite 数据库

## 风险等级说明

- **Low**: 仅内部/私有函数变更，无外部影响
- **Medium**: 可能影响少量调用方，需简单测试
- **High**: 公共 API 变更，可能影响多个模块
- **Critical**: 核心基础库变更，需全面回归测试

## 示例输出

```
======================================================================
CODE IMPACT ANALYSIS REPORT
======================================================================

Commit: abc12345
Branch: main
Author: John Doe <john@example.com>
Message: Add user authentication feature

Overall Risk: [HIGH]
Summary: Modified 3 files, 2 public functions. 5 modules may be affected.

Changed Files:
  • auth.py (python)
    Functions: login, verify_token
  • database.py (python)
    Functions: create_user

Impacted Modules:
  [HIGH] api/users.py
    Reason: Calls verify_token() which changed signature
    Functions: get_user_profile, update_user
  [MEDIUM] api/admin.py
    Reason: Uses login() for admin authentication
    Functions: admin_login

⚠️  WARNING: High risk changes detected!
Please review the impacted modules before merging.
```

## 故障排除

### Ollama 连接失败

确保 Ollama 服务正在运行：
```bash
ollama serve
```

检查模型是否已下载：
```bash
ollama list
```

### Tree-sitter 语言加载失败

首次使用时会自动下载语言解析器，如遇问题可手动安装：
```bash
pip install tree-sitter-languages
```

## 许可证

MIT License
