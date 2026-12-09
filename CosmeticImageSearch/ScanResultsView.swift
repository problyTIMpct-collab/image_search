import SafariServices
import SwiftUI

struct ScanResultsView: View {
    let result: ScanResponse
    let shouldAutoSearch: Bool
    let onScanAnother: () -> Void

    @State private var editableQuery: String
    @State private var activeSearch: SearchSheet?
    @State private var didAttemptAutomaticSearch = false

    init(
        result: ScanResponse,
        shouldAutoSearch: Bool,
        onScanAnother: @escaping () -> Void
    ) {
        self.result = result
        self.shouldAutoSearch = shouldAutoSearch
        self.onScanAnother = onScanAnother
        _editableQuery = State(initialValue: result.query)
    }

    private var keywordTexts: [String] {
        var seen = Set<String>()
        return result.keywords
            .map(\.text)
            .filter { seen.insert($0.lowercased()).inserted }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if shouldAutoSearch {
                    Label(
                        "A confident scan opened Google automatically.",
                        systemImage: "checkmark.circle.fill"
                    )
                    .foregroundStyle(.green)
                    .font(.subheadline)
                } else {
                    Label(
                        "Review the uncertain scan and edit the query before searching.",
                        systemImage: "exclamationmark.circle"
                    )
                    .foregroundStyle(.orange)
                    .font(.subheadline)
                }

                if let brand = result.brand, !brand.isEmpty {
                    Text([brand, result.productType].compactMap { $0 }.joined(separator: " · "))
                        .font(.headline)
                } else if let productType = result.productType, !productType.isEmpty {
                    Text(productType)
                        .font(.headline)
                }

                VStack(alignment: .leading, spacing: 10) {
                    Text("Search query")
                        .font(.headline)
                    TextField("Edit your search query", text: $editableQuery, axis: .vertical)
                        .lineLimit(1...4)
                        .textFieldStyle(.roundedBorder)
                        .accessibilityLabel("Editable Google search query")

                    Button {
                        openGoogleSearch(editableQuery)
                    } label: {
                        Label("Search again", systemImage: "magnifyingglass")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(GoogleSearchURL.make(query: editableQuery) == nil)
                }

                if !keywordTexts.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Keywords — tap to add")
                            .font(.headline)
                        ChipWrapLayout(spacing: 8) {
                            ForEach(keywordTexts, id: \.self) { keyword in
                                Button(keyword) {
                                    addKeyword(keyword)
                                }
                                .buttonStyle(.bordered)
                                .accessibilityHint("Adds this keyword to the search query")
                            }
                        }
                    }
                }

                if !result.alternatives.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Alternative queries")
                            .font(.headline)
                        ChipWrapLayout(spacing: 8) {
                            ForEach(Array(result.alternatives.prefix(3)), id: \.self) { alternative in
                                Button(alternative) {
                                    editableQuery = alternative
                                }
                                .buttonStyle(.bordered)
                            }
                        }
                    }
                }

                VStack(alignment: .leading, spacing: 10) {
                    Text("Recognized text")
                        .font(.headline)
                    if result.lines.isEmpty {
                        Text("No readable text was detected. Type a search query above.")
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(result.lines.indices, id: \.self) { index in
                            Text(result.lines[index].text)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .textSelection(.enabled)
                        }
                    }
                }

                Button {
                    onScanAnother()
                } label: {
                    Label("Scan another", systemImage: "camera")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
            .frame(maxWidth: 600, alignment: .leading)
            .frame(maxWidth: .infinity)
            .padding()
        }
        .navigationTitle("Scan results")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear(perform: openAutomaticSearchIfAllowed)
        .sheet(item: $activeSearch) { search in
            SafariSearchView(url: search.url)
        }
    }

    private func addKeyword(_ keyword: String) {
        let currentWords = editableQuery.split(whereSeparator: { $0.isWhitespace })
        guard !currentWords.contains(where: {
            $0.localizedCaseInsensitiveCompare(keyword) == .orderedSame
        }) else {
            return
        }
        let currentQuery = editableQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        editableQuery = currentQuery.isEmpty ? keyword : "\(currentQuery) \(keyword)"
    }

    private func openAutomaticSearchIfAllowed() {
        guard shouldAutoSearch, !didAttemptAutomaticSearch else { return }
        didAttemptAutomaticSearch = true
        openGoogleSearch(editableQuery)
    }

    private func openGoogleSearch(_ query: String) {
        guard let url = GoogleSearchURL.make(query: query) else { return }
        activeSearch = SearchSheet(url: url)
    }
}

private struct SearchSheet: Identifiable {
    let id = UUID()
    let url: URL
}

private struct SafariSearchView: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> SFSafariViewController {
        SFSafariViewController(url: url)
    }

    func updateUIViewController(_ controller: SFSafariViewController, context: Context) {}
}

private struct ChipWrapLayout: Layout {
    let spacing: CGFloat

    func sizeThatFits(
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) -> CGSize {
        let width = proposal.width ?? 0
        guard width > 0 else { return .zero }
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0

        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
        return CGSize(width: width, height: y + rowHeight)
    }

    func placeSubviews(
        in bounds: CGRect,
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) {
        var x = bounds.minX
        var y = bounds.minY
        var rowHeight: CGFloat = 0

        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x > bounds.minX, x + size.width > bounds.maxX {
                x = bounds.minX
                y += rowHeight + spacing
                rowHeight = 0
            }
            subview.place(
                at: CGPoint(x: x, y: y),
                proposal: ProposedViewSize(width: size.width, height: size.height)
            )
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}
