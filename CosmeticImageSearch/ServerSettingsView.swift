import CoreFoundation
import Foundation
import Security
import SwiftUI

struct ServerSettingsView: View {
    @AppStorage("beautyLensServerAddress")
    private var serverAddress = ""
    @State private var accessToken = ""
    @State private var statusMessage: String?
    @State private var statusIsError = false
    @State private var isTesting = false

    var body: some View {
        Form {
            Section {
                TextField("https://your-server.trycloudflare.com", text: $serverAddress)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .textContentType(.URL)

                SecureField("Access token", text: $accessToken)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
            } header: {
                Text("Server")
            } footer: {
                Text("Use the HTTPS address printed by Cloudflare Quick Tunnel.")
            }

            Section {
                Button {
                    testConnection()
                } label: {
                    if isTesting {
                        ProgressView("Testing connection…")
                    } else {
                        Text("Test connection")
                    }
                }
                .disabled(isTesting)

                if let statusMessage {
                    Text(statusMessage)
                        .foregroundStyle(statusIsError ? .red : .green)
                        .accessibilityLiveRegion(.polite)
                }
            }

            Section {
                Text("The access token is stored in this iPhone’s Keychain.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("Server settings")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear(perform: loadToken)
    }

    private func loadToken() {
        do {
            accessToken = try SecureTokenStore.read() ?? ""
        } catch {
            setStatus("Could not read the saved token from Keychain.", isError: true)
        }
    }

    private func testConnection() {
        guard let healthURL = makeHealthURL(from: serverAddress) else {
            setStatus("Enter a valid HTTPS server address.", isError: true)
            return
        }
        let token = accessToken.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !token.isEmpty else {
            setStatus("Enter the access token created on your server.", isError: true)
            return
        }

        isTesting = true
        statusMessage = nil
        Task {
            defer { isTesting = false }
            do {
                try SecureTokenStore.save(token)
                var request = URLRequest(url: healthURL)
                request.httpMethod = "GET"
                request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
                request.timeoutInterval = 15

                let configuration = URLSessionConfiguration.ephemeral
                configuration.timeoutIntervalForRequest = 15
                let session = URLSession(configuration: configuration)
                defer { session.invalidateAndCancel() }
                let (data, response) = try await session.data(for: request)

                guard let response = response as? HTTPURLResponse else {
                    setStatus("The server returned an unreadable response.", isError: true)
                    return
                }
                switch response.statusCode {
                case 200:
                    setStatus("Connected securely. The server is ready.", isError: false)
                case 401:
                    setStatus("The access token is wrong or has been revoked.", isError: true)
                case 503:
                    let detail = try? JSONDecoder()
                        .decode(HealthErrorResponse.self, from: data)
                        .detail
                    setStatus(
                        detail ?? "The server is loading or its OCR model is unavailable.",
                        isError: true
                    )
                default:
                    setStatus("The server returned HTTP \(response.statusCode).", isError: true)
                }
            } catch let error as URLError {
                switch error.code {
                case .timedOut:
                    setStatus("The connection timed out. Check that the PC and tunnel are running.", isError: true)
                case .notConnectedToInternet:
                    setStatus("This iPhone is offline. Connect to the internet and retry.", isError: true)
                default:
                    setStatus("Could not reach the server. Check its address and try again.", isError: true)
                }
            } catch {
                setStatus("Could not save the access token securely.", isError: true)
            }
        }
    }

    private struct HealthErrorResponse: Decodable {
        let detail: String
    }

    private func makeHealthURL(from address: String) -> URL? {
        let trimmedAddress = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: trimmedAddress),
              components.scheme?.lowercased() == "https",
              components.host != nil,
              components.user == nil,
              components.password == nil,
              components.query == nil,
              components.fragment == nil else {
            return nil
        }
        components.path = components.path
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        components.path = components.path.isEmpty
            ? "/health"
            : "/\(components.path)/health"
        return components.url
    }

    private func setStatus(_ message: String, isError: Bool) {
        statusMessage = message
        statusIsError = isError
    }
}

private enum SecureTokenStore {
    private static let account = "server-access-token"

    static func read() throws -> String? {
        var query = baseQuery
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne

        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound {
            return nil
        }
        guard status == errSecSuccess,
              let data = result as? Data,
              let token = String(data: data, encoding: .utf8) else {
            throw KeychainError(status: status)
        }
        return token
    }

    static func save(_ token: String) throws {
        if token.isEmpty {
            let status = SecItemDelete(baseQuery as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else {
                throw KeychainError(status: status)
            }
            return
        }

        let attributes: [String: Any] = [
            kSecValueData as String: Data(token.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        ]
        let updateStatus = SecItemUpdate(baseQuery as CFDictionary, attributes as CFDictionary)
        if updateStatus == errSecItemNotFound {
            var insertQuery = baseQuery
            attributes.forEach { insertQuery[$0.key] = $0.value }
            let addStatus = SecItemAdd(insertQuery as CFDictionary, nil)
            guard addStatus == errSecSuccess else {
                throw KeychainError(status: addStatus)
            }
        } else if updateStatus != errSecSuccess {
            throw KeychainError(status: updateStatus)
        }
    }

    private static var baseQuery: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: Bundle.main.bundleIdentifier ?? "BeautyLens",
            kSecAttrAccount as String: account
        ]
    }

    private struct KeychainError: Error {
        let status: OSStatus
    }
}
