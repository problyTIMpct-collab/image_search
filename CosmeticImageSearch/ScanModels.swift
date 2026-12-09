import Foundation

struct ScanResponse: Decodable {
    let lines: [ScanLine]
    let keywords: [ScanKeyword]
    let query: String
    let alternatives: [String]
    let brand: String?
    let productType: String?
    let language: String
    let timing: ScanTiming
}

struct ScanLine: Decodable {
    let text: String
    let confidence: Double?
    let imageIndex: Int
}

struct ScanKeyword: Decodable {
    let text: String
    let score: Double
    let rankScore: Double
}

struct ScanTiming: Decodable {
    let uploadMs: Double
    let decodeMs: Double
    let ocrMs: Double
    let keywordMs: Double
    let totalMs: Double
}

struct ScanProgressResponse: Decodable {
    let stage: String
}

enum ServerURLBuilder {
    static func make(endpoint: String, from address: String) -> URL? {
        let trimmedAddress = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !endpoint.isEmpty,
              var components = URLComponents(string: trimmedAddress),
              components.scheme?.lowercased() == "https",
              components.host != nil,
              components.user == nil,
              components.password == nil,
              components.query == nil,
              components.fragment == nil else {
            return nil
        }
        let basePath = components.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        components.path = basePath.isEmpty
            ? "/\(endpoint)"
            : "/\(basePath)/\(endpoint)"
        return components.url
    }
}

enum GoogleSearchURL {
    static func make(query: String) -> URL? {
        let cleanedQuery = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanedQuery.isEmpty else { return nil }
        var components = URLComponents()
        components.scheme = "https"
        components.host = "www.google.com"
        components.path = "/search"
        components.queryItems = [URLQueryItem(name: "q", value: cleanedQuery)]
        return components.url
    }
}

enum SearchQuality {
    static func shouldAutoSearch(_ result: ScanResponse) -> Bool {
        let query = result.query.trimmingCharacters(in: .whitespacesAndNewlines)
        let nonemptyLines = result.lines.filter {
            !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
        guard !query.isEmpty, !nonemptyLines.isEmpty else { return false }

        let usableConfidence = nonemptyLines.compactMap(\.confidence).filter {
            $0.isFinite && (0...1).contains($0)
        }
        if !usableConfidence.isEmpty {
            let average = usableConfidence.reduce(0, +) / Double(usableConfidence.count)
            return average >= 0.6
        }

        let recognizedText = nonemptyLines.map(\.text).joined(separator: " ")
        let tokenCount = recognizedText.split {
            !$0.isLetter && !$0.isNumber
        }.count
        let characterCount = recognizedText.filter { $0.isLetter || $0.isNumber }.count
        return tokenCount >= 2 && characterCount >= 8
    }
}
