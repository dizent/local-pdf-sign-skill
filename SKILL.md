---
name: local-pdf-sign
description: 当用户要求选择本地 PDF 并发起签署、补齐签署方信息、上传文件并返回签署链接时触发；不处理合同起草、法律咨询、平台选型、验签、下载已签文件等请求。
---

# Local PDF Sign Skill

## When

### 应触发
- 用户明确要求选择本地 PDF 并发起签署。
- 用户要求上传本地 PDF，创建签署流程并返回签署链接。
- 用户已提供本地 PDF 路径，并希望继续完成签署流程。

### 不应触发
- 合同起草、合同内容编写、法律条款咨询。
- 平台选型、产品对比、方案评估。
- 验签、下载已签文件、归档、查询历史流程。
- 仅询问“签署流程怎么做”但未要求执行。

## How

### 输入
Skill 需要以下最小输入：
- 本地 PDF 文件路径。
- 至少 1 位签署方的信息：姓名、手机号、主体类型（`PERSONAL` 或 `ORGANIZATION`）。
- 发起签署所需的开放平台凭证：`appId`、`appSecret`。

可选输入：
- `baseUrl`，默认 `https://smlopenapi.esign.cn`。
- 流程配置 JSON。
- 签署区配置 JSON。

### 默认执行步骤
1. 校验文件是否存在且扩展名为 `.pdf`。
2. 调用 `scripts/extract_pdf_signers.py` 提取 PDF 文本，并识别签署方候选信息。
3. 若姓名、手机号、主体类型等关键信息缺失或识别不确定，必须向用户追问或让用户确认，不得自行猜测。
4. 收集并确认签署方列表、流程配置、签署区配置。
5. 调用 `scripts/create_sign_flow.py`：
   - 获取 access token。
   - 获取文件上传地址。
   - PUT 上传 PDF。
   - 创建签署流程。
   - 为每位签署方获取签署链接。
6. 将签署结果、`fileId`、`signFlowId`、签署方信息与签署链接返回给用户。

### 输入校验
- 文件不存在：立即失败，提示用户重新提供本地路径。
- 非 PDF：立即失败。
- PDF 可读取但文本为空：允许继续，但必须要求用户补充签署方信息。
- 签署方缺姓名、手机号、主体类型：停止执行并追问。
- `signFields` 数量与签署方不匹配：停止执行并提示修正配置。
- 缺少 `appId` 或 `appSecret`：停止执行并提示补充。

### 失败处理
- **文件不存在**：返回结构化错误，说明缺失文件路径。
- **文件格式错误**：返回仅支持 PDF 的错误。
- **关键信息缺失**：列出缺失字段，要求用户补充。
- **签署配置错误**：指出 signer 与 signFields 的不一致或非法字段。
- **接口调用失败**：返回失败接口名、HTTP 状态码、错误摘要；stderr 输出诊断信息。
- **无法从 PDF 提取有效文本**：告知用户改为手工提供签署方信息，不做猜测。

### 输出
成功时输出：
- `status`
- `fileId`
- `signFlowId`
- `upload`
- `signers`
- `signUrls`

失败时输出：
- `status: error`
- `error.code`
- `error.message`
- `missingFields`（如适用）
- `nextAction`（如适用）

## What

向用户返回：
- 是否已成功发起签署。
- 识别并确认后的签署方信息。
- 文件上传结果与 `fileId`。
- 签署流程 `signFlowId`。
- 每位签署方对应的签署链接。

## Script contract

### `scripts/extract_pdf_signers.py`
- 输入：`--pdf <path>`
- stdout：JSON，包含 `textPreview`、`signerCandidates`、`missingFields`
- stderr：诊断信息

### `scripts/create_sign_flow.py`
- 输入：
  - `--pdf <path>`
  - `--base-url <url>`
  - `--app-id <id>`
  - `--app-secret <secret>`
  - `--signers-json <json 或 @文件路径>`
  - `--flow-config-json <json 或 @文件路径>`
  - `--sign-fields-json <json 或 @文件路径>`
- stdout：JSON，包含 `fileId`、`signFlowId`、`signUrls`
- stderr：HTTP 诊断与失败上下文

## Out of scope
- 合同正文生成
- 法律解释与条款审查
- 平台选型建议
- 验签
- 下载已签文件
- 流程归档或历史查询
