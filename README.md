# Cosmetic Image Search

The first milestone is a small SwiftUI app that displays “Hello, world!”.
Image selection, Apple Vision OCR, query building, and Google search will be
added in later steps.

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
