# Cosmetic Image Search

The current iOS milestone keeps the original SwiftUI screen and adds editable
server settings with an authenticated HTTPS connection test. Photo selection,
scanning, and Google search are added in later steps.

## YAKE keyword module

`server/keyword_extractor.py` accepts OCR text and returns cleaned text,
YAKE-ranked phrases (the lower the YAKE score, the better), a query of at most
12 words, and up to three alternative queries. Optional OCR boxes let large,
high-position text help rank keywords when a brand is not in the editable
catalogs in `server/data/brands.json` and `server/data/product_types.json`.
Catalog matching prioritizes known brands and product types but leaves
unmatched brands alone.

The module removes duplicate lines and HTML markup, filters ingredient,
warning, address, and batch-code lines, and retains shade, SPF, and volume
terms. Two-character Korean words are temporarily encoded for YAKE scoring,
then restored in the results because YAKE 0.7.3 otherwise filters tokens
shorter than three characters.

YAKE's upstream `LICENSE` states AGPL-3.0. The current PyPI 0.7.3 metadata
reports LGPLv3 (and a GPLv3 classifier), which conflicts with that license
file. This project follows the upstream license file and treats YAKE as
AGPL-3.0; the discrepancy should be reviewed before distribution. No paid
license has been obtained.

### Run the YAKE tests in WSL

From the Ubuntu 24.04 WSL shell, in the project directory:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r server/requirements.txt
python -m unittest discover -s server/tests -v
```

The keyword and API tests are tested independently of the iOS build.

## Local server and iPhone connection test

The server runs in WSL/Linux and listens only on `127.0.0.1:8000`. It uses
Surya's `RecognitionPredictor` with a list of images and reads recognized text
from each result's `blocks[].html`. The server starts one Surya manager at
startup and uses the NVIDIA/vLLM backend; the image-processing and API tests use
a fake OCR engine so they do not need the GPU.

From the Ubuntu 24.04 WSL terminal, run:

```bash
bash /mnt/c/Users/Adiin/Downloads/image_search_ios/server/start_server.sh
```

The first run creates a dedicated virtual environment and installs the pinned
requirements. If no access-token file exists, it creates an owner token and
prints it once. Copy that token into the iPhone app's **Server settings**.
The first Surya model startup can take several minutes; during that time the
health check responds that the model is loading, so retry **Test connection**
after a short wait.
In one local RTX 5060 Laptop GPU smoke test, model readiness took 335 seconds
and a generated two-line label took 32 seconds to scan; actual times vary.
Never put that token in GitHub or share it with anyone who should not use the
server. More tokens can be created, listed, or revoked from the project folder:

```bash
source "$HOME/.venvs/beautylens-server/bin/activate"
cd /mnt/c/Users/Adiin/Downloads/image_search_ios
python -m server.manage_tokens add --label tester-one
python -m server.manage_tokens list
python -m server.manage_tokens revoke --label tester-one
```

The token file is stored outside the project at
`~/.config/beautylens/access_tokens.json`; only token hashes are saved, and
revocation takes effect on the next request.

### HTTPS from mobile data with Cloudflare Quick Tunnel

Cloudflare's [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
does not require a Cloudflare account, domain, or payment card. With Docker
running in WSL and the server still running in the first terminal, open a
second WSL terminal and run:

```bash
docker run --rm --network host cloudflare/cloudflared:latest tunnel \
  --no-autoupdate --url http://127.0.0.1:8000
```

Copy the `https://....trycloudflare.com` address printed by that command into
**Server settings** on the iPhone, enter the access token, and tap **Test
connection**. The address changes when the tunnel restarts. Stop the tunnel
with Ctrl+C when finished.

**Exposure warning:** a Quick Tunnel makes the server reachable from the public
internet by anyone who learns its temporary URL. The app still requires a
revocable access token for both `/health` and `/v1/scan`; uploads are limited
to 20 MB per image, 24 megapixels, two images per request, and ten requests per
minute per token. Only one scan runs at a time; at most two more wait in the
queue. Photos are decoded in memory, resized to at most 2048 pixels per side,
and converted to a new image without location metadata. Temporary upload files
are closed after processing, and the server does not log image contents or
tokens. The URL itself should still be kept private. Cloudflare relays the
connection, so image traffic passes through Cloudflare; Quick Tunnels are for
testing, have no uptime guarantee, and stop working when the tunnel process
ends. Keep the PC awake and online while using the app.

### Server endpoints

- `GET /health` checks the token and confirms the OCR model is ready.
- `POST /v1/scan` accepts one or two multipart image fields named `images` and
  returns recognized lines, YAKE keywords and scores, the query, alternatives,
  detected brand/product type, language, and timing for upload, decoding, OCR,
  keyword extraction, and the total request.

The server verifies the decoded image format rather than trusting its filename,
accepts JPEG, PNG, WebP, and HEIC/HEIF, and rejects oversized or unreadable
images. GPU out-of-memory errors are reported as a service error without
terminating the API process.

Surya's current [repository documentation](https://github.com/datalab-to/surya)
labels its code Apache-2.0 and its model weights as modified OpenRAIL-M. The
weights are described as free for personal/research use and startups below
$5M funding/revenue; review the model license before broader use or
redistribution.

## Build with GitHub Actions

The `iOS Build` workflow runs on pushes, pull requests, or when started manually.
It uses a GitHub-hosted Mac to create an unsigned IPA and uploads it as the
`CosmeticImageSearch-unsigned-ipa` workflow artifact.

To use the workflow:

1. Put this project in a GitHub repository.
2. Push a commit or open a pull request.
3. Open the repository's **Actions** tab and wait for `iOS Build` to finish.
4. Download `CosmeticImageSearch-unsigned-ipa` from the completed run.

## Install with Sideloadly

The workflow artifact is unsigned. On a computer with Sideloadly installed:

1. Extract the downloaded artifact.
2. Open Sideloadly and select `CosmeticImageSearch.ipa`.
3. Connect your iPhone and follow Sideloadly's prompts to sign and install it.

Sideloading is for development/testing and is not App Store distribution.

## Build locally

Local iOS builds require macOS and Xcode. Open `CosmeticImageSearch.xcodeproj`
in Xcode and choose an iOS simulator destination to run the Hello World screen.
