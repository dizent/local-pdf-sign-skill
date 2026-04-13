# eSign OpenAPI Notes

## Sandbox base URL
- `https://smlopenapi.esign.cn`

## Required API sequence
1. `GET /v1/oauth2/access_token`
2. `POST /v3/files/file-upload-url`
3. `PUT fileUploadUrl`
4. `POST /v3/sign-flow/create-by-file`
5. `POST /v3/sign-flow/{flowId}/sign-url`

## Required upload inputs
- `fileName`
- `fileSize`
- `contentType`
- `contentMd5`

## Skill constraints
- Must never guess signer identity information.
- Must ask user to confirm extracted signer candidates.
- Must return signing links for each signer.
- Must fail clearly for file, config, and API errors.
