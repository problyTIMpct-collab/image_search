import Combine
import Foundation
import UIKit

enum ScanPhase: Equatable {
    case idle
    case preparing
    case uploading(Double)
    case waiting
    case readingText
    case findingKeywords
    case complete
    case cancelled
    case failed(String)

    var isRunning: Bool {
        switch self {
        case .preparing, .uploading, .waiting, .readingText, .findingKeywords:
            return true
        case .idle, .complete, .cancelled, .failed:
            return false
        }
    }

    var message: String {
        switch self {
        case .idle:
            return ""
        case .preparing:
            return "Preparing photos…"
        case .uploading(let fraction):
            return "Uploading photos… \(Int((fraction * 100).rounded()))%"
        case .waiting:
            return "Waiting for the server…"
        case .readingText:
            return "Reading text with Surya…"
        case .findingKeywords:
            return "Finding keywords with YAKE…"
        case .complete:
            return "Scan complete."
        case .cancelled:
            return "Scan cancelled."
        case .failed(let message):
            return message
        }
    }
}

@MainActor
final class ScanViewModel: ObservableObject {
    @Published private(set) var phase: ScanPhase = .idle
    private var activeScanID: UUID?

    func cancel() {
        activeScanID = nil
        phase = .cancelled
    }

    func scan(photos: [UIImage], serverAddress: String) async -> ScanResponse? {
        let scanID = UUID()
        activeScanID = scanID
        phase = .preparing
        defer {
            if activeScanID == scanID {
                activeScanID = nil
            }
        }

        do {
            try Task.checkCancellation()
            guard (1...2).contains(photos.count) else {
                throw ScanClientError.invalidPhotoCount
            }
            guard let scanURL = ServerURLBuilder.make(endpoint: "v1/scan", from: serverAddress) else {
                throw ScanClientError.invalidServerAddress
            }

            let token: String
            do {
                guard let storedToken = try SecureTokenStore.read(),
                      !storedToken.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                    throw ScanClientError.missingToken
                }
                token = storedToken.trimmingCharacters(in: .whitespacesAndNewlines)
            } catch let error as ScanClientError {
                throw error
            } catch {
                throw ScanClientError.tokenStoreUnavailable
            }

            let photoData = try photos.map { try ImageProcessing.jpegData(for: $0) }
            try Task.checkCancellation()
            let boundary = "BeautyLens-\(UUID().uuidString)"
            let requestBody = MultipartBody.make(images: photoData, boundary: boundary)

            var request = URLRequest(url: scanURL)
            request.httpMethod = "POST"
            request.timeoutInterval = 300
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
            request.setValue(scanID.uuidString, forHTTPHeaderField: "X-Scan-ID")

            let configuration = URLSessionConfiguration.ephemeral
            configuration.timeoutIntervalForRequest = 300
            configuration.timeoutIntervalForResource = 360
            let session = URLSession(configuration: configuration)
            let progressTask = Task { [weak self] in
                await self?.pollProgress(
                    serverAddress: serverAddress,
                    scanID: scanID,
                    token: token
                )
            }
            defer {
                progressTask.cancel()
                session.invalidateAndCancel()
            }

            phase = .uploading(0)
            let delegate = UploadProgressDelegate { [weak self] fraction in
                Task { @MainActor [weak self] in
                    guard let self, self.activeScanID == scanID else { return }
                    self.phase = fraction >= 1 ? .waiting : .uploading(fraction)
                }
            }
            let (data, response) = try await session.upload(
                for: request,
                from: requestBody,
                delegate: delegate
            )
            guard activeScanID == scanID else { return nil }
            guard let httpResponse = response as? HTTPURLResponse else {
                throw ScanClientError.invalidResponse
            }
            guard httpResponse.statusCode == 200 else {
                let detail = try? JSONDecoder().decode(APIErrorResponse.self, from: data).detail
                throw ScanClientError.server(
                    statusCode: httpResponse.statusCode,
                    detail: detail
                )
            }

            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            do {
                let scanResponse = try decoder.decode(ScanResponse.self, from: data)
                guard activeScanID == scanID else { return nil }
                phase = .complete
                return scanResponse
            } catch {
                throw ScanClientError.invalidResponse
            }
        } catch is CancellationError {
            if activeScanID == scanID {
                phase = .cancelled
            }
            return nil
        } catch let error as URLError where error.code == .cancelled {
            if activeScanID == scanID {
                phase = .cancelled
            }
            return nil
        } catch let error as ScanClientError {
            if activeScanID == scanID {
                phase = .failed(error.localizedDescription)
            }
            return nil
        } catch let error as URLError {
            if activeScanID == scanID {
                phase = .failed(error.userMessage)
            }
            return nil
        } catch {
            if activeScanID == scanID {
                phase = .failed("The scan could not be completed. Check the server and try again.")
            }
            return nil
        }
    }

    private func pollProgress(serverAddress: String, scanID: UUID, token: String) async {
        guard let progressURL = ServerURLBuilder.make(
            endpoint: "v1/scan/\(scanID.uuidString)/progress",
            from: serverAddress
        ) else {
            return
        }
        let session = URLSession(configuration: .ephemeral)
        defer { session.invalidateAndCancel() }

        while !Task.isCancelled {
            do {
                try await Task.sleep(nanoseconds: 600_000_000)
            } catch {
                return
            }
            guard activeScanID == scanID else { return }

            var request = URLRequest(url: progressURL)
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            request.timeoutInterval = 10
            do {
                let (data, response) = try await session.data(for: request)
                guard activeScanID == scanID else { return }
                guard let httpResponse = response as? HTTPURLResponse else { continue }
                if httpResponse.statusCode == 404 {
                    continue
                }
                guard httpResponse.statusCode == 200 else {
                    NSLog("Scan progress endpoint returned HTTP %ld", httpResponse.statusCode)
                    return
                }

                let progress = try JSONDecoder().decode(ScanProgressResponse.self, from: data)
                switch progress.stage {
                case "waiting":
                    phase = .waiting
                case "reading_text":
                    phase = .readingText
                case "finding_keywords":
                    phase = .findingKeywords
                case "complete":
                    return
                default:
                    NSLog("Scan progress endpoint returned an unknown stage.")
                    return
                }
            } catch is CancellationError {
                return
            } catch let error as URLError {
                if error.code == .cancelled || Task.isCancelled {
                    return
                }
                NSLog("Scan progress request failed (%ld).", error.code.rawValue)
            } catch {
                NSLog("Scan progress response could not be decoded.")
                return
            }
        }
    }
}

private final class UploadProgressDelegate: NSObject, URLSessionTaskDelegate {
    private let onProgress: (Double) -> Void

    init(onProgress: @escaping (Double) -> Void) {
        self.onProgress = onProgress
    }

    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64,
        totalBytesExpectedToSend: Int64
    ) {
        guard totalBytesExpectedToSend > 0 else { return }
        onProgress(min(1, Double(totalBytesSent) / Double(totalBytesExpectedToSend)))
    }
}

private struct MultipartBody {
    static func make(images: [Data], boundary: String) -> Data {
        var body = Data()
        for (index, imageData) in images.enumerated() {
            body.appendUTF8("--\(boundary)\r\n")
            body.appendUTF8("Content-Disposition: form-data; name=\"images\"; filename=\"photo-\(index + 1).jpg\"\r\n")
            body.appendUTF8("Content-Type: image/jpeg\r\n\r\n")
            body.append(imageData)
            body.appendUTF8("\r\n")
        }
        body.appendUTF8("--\(boundary)--\r\n")
        return body
    }
}

private struct APIErrorResponse: Decodable {
    let detail: String
}

private enum ScanClientError: LocalizedError {
    case invalidPhotoCount
    case invalidServerAddress
    case missingToken
    case tokenStoreUnavailable
    case invalidResponse
    case server(statusCode: Int, detail: String?)

    var errorDescription: String? {
        switch self {
        case .invalidPhotoCount:
            return "Choose one or two photos before scanning."
        case .invalidServerAddress:
            return "Enter a valid HTTPS server address in Server settings."
        case .missingToken:
            return "Add your server access token in Server settings."
        case .tokenStoreUnavailable:
            return "Could not read the saved token. Re-enter it in Server settings."
        case .invalidResponse:
            return "The server returned a response the app could not read."
        case .server(let statusCode, let detail):
            if let detail, !detail.isEmpty {
                return detail
            }
            switch statusCode {
            case 401:
                return "The server rejected the token. Check Server settings."
            case 413:
                return "The photo is too large. Choose a smaller image."
            case 415:
                return "The server could not read that photo. Try another image."
            case 429:
                return "The server is busy. Wait a moment and retry."
            case 503:
                return "The server is loading or unavailable. Wait and retry."
            default:
                return "The server returned HTTP \(statusCode). Try again."
            }
        }
    }
}

private extension Data {
    mutating func appendUTF8(_ string: String) {
        append(contentsOf: string.utf8)
    }
}

private extension URLError {
    var userMessage: String {
        switch code {
        case .timedOut:
            return "The scan timed out. Check that the PC and tunnel are running, then retry."
        case .notConnectedToInternet:
            return "This iPhone is offline. Connect to the internet and retry."
        case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed:
            return "Could not reach the server. Check its address and try again."
        default:
            return "The scan could not reach the server. Check the connection and retry."
        }
    }
}
