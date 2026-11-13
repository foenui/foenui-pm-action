# Foenui PM Upload Action

A reusable GitHub composite action that uploads a build artifact to [Foenui PM](https://pm.foenui.net) and verifies the server-reported SHA-256 checksum.

## Usage

```yaml
- name: Upload release artifact to Foenui PM
  uses: foenui/foenui-pm-action@v1
  with:
    source: dist/my-tool_linux_amd64.tar.gz
    package: my-tool
    version: 1.2.3
    os: linux
    arch: amd64
    token: ${{ secrets.FOENUI_UPLOAD_TOKEN }}
```

The action detects the owner and whether it is a user or organization from the calling repository. Normally, `owner` and `organization` do not need to be set.

### Inputs

| Input | Required | Description |
|---|---:|---|
| `source` | Yes | Artifact path in the GitHub Actions workspace |
| `package` | Yes | Package name |
| `version` | Yes | Version, preferably without a leading `v` |
| `os` | Yes | Target OS, e.g. `linux` or `darwin` |
| `arch` | Yes | Target architecture, e.g. `amd64` or `arm64` |
| `token` | Yes | Foenui PM API token; pass a GitHub Actions secret |
| `owner` | No | Legacy owner override; defaults to calling repository owner |
| `organization` | No | `auto` (default), `true`, or `false` |
| `overwrite` | No | Legacy compatibility input; must remain `false` |
| `filename` | No | Destination filename; defaults to source basename |
| `api_url` | No | API base URL; defaults to `https://pm.foenui.net/api/v1` |

### Outputs

- `url`: public artifact download URL
- `checksum_url`: public `.sha` checksum URL
- `sha256`: server-computed SHA-256 digest
- `size`: artifact size in bytes

The runner needs Bash, curl, Python 3, and `sha256sum`. Published artifact tuples are immutable; publish a new version or target instead of replacing an existing artifact.

## Security

- Store the upload token in GitHub Actions secrets. Never hard-code it in workflow YAML.
- Use a token scoped to the intended Foenui PM namespace and grant only the required permissions.
- Pin this action to a reviewed version tag or, for stronger supply-chain protection, a full commit SHA.

## Development

Run the offline integration tests with:

```sh
bash -n action/upload.sh
python3 scripts/test_upload_action.py
```
