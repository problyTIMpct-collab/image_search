import PhotosUI
import SwiftUI
import UIKit

struct ScanPreparationView: View {
    @AppStorage("beautyLensServerAddress")
    private var serverAddress = ""
    @State private var photos: [UIImage]
    @State private var backPhotoItem: PhotosPickerItem?
    @State private var cropTarget: CropTarget?
    @State private var isPhotoErrorPresented = false
    @State private var scanResult: ScanResponse?
    @State private var shouldAutoSearch = false
    @State private var isShowingResults = false
    @State private var scanTask: Task<Void, Never>?
    @StateObject private var scanModel: ScanViewModel

    private let onScanAnother: () -> Void

    init(initialPhotos: [UIImage], onScanAnother: @escaping () -> Void) {
        _photos = State(initialValue: initialPhotos)
        _scanModel = StateObject(wrappedValue: ScanViewModel())
        self.onScanAnother = onScanAnother
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Text("Review your product photos. Crop or rotate if the label is hard to read.")
                    .foregroundStyle(.secondary)

                ForEach(photos.indices, id: \.self) { index in
                    photoCard(at: index)
                }

                if photos.count < 2 {
                    PhotosPicker(
                        selection: $backPhotoItem,
                        matching: .images,
                        photoLibrary: .shared()
                    ) {
                        Label("Add a second photo (front or back)", systemImage: "plus")
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .buttonStyle(.bordered)
                }

                Text("When you tap Scan, your photo is sent over HTTPS to your PC server for OCR and keyword search. The server discards the uploaded photo after processing.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)

                if scanModel.phase.isRunning {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 10) {
                            if case .uploading(let fraction) = scanModel.phase {
                                ProgressView(value: fraction)
                                    .frame(width: 32)
                            } else {
                                ProgressView()
                            }
                            Text(scanModel.phase.message)
                                .font(.subheadline)
                        }
                        Button("Cancel scan", role: .cancel, action: cancelScan)
                            .buttonStyle(.bordered)
                    }
                    .padding()
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color.secondary.opacity(0.08))
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                    .accessibilityElement(children: .contain)
                } else if case .failed(let message) = scanModel.phase {
                    VStack(alignment: .leading, spacing: 10) {
                        Label(message, systemImage: "exclamationmark.triangle")
                            .foregroundStyle(.red)
                        Button("Retry scan", action: startScan)
                            .buttonStyle(.bordered)
                    }
                } else if case .cancelled = scanModel.phase {
                    Label("Scan cancelled. Your selected photo is still on this device.", systemImage: "xmark.circle")
                        .foregroundStyle(.secondary)
                }

                Button(action: startScan) {
                    Label("Scan product", systemImage: "text.viewfinder")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(photos.isEmpty || scanModel.phase.isRunning)

                NavigationLink {
                    ServerSettingsView()
                } label: {
                    Label("Server settings", systemImage: "server.rack")
                }
                .buttonStyle(.bordered)
            }
            .frame(maxWidth: 600, alignment: .leading)
            .frame(maxWidth: .infinity)
            .padding()
        }
        .navigationTitle("Prepare scan")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button("Cancel") {
                    cancelScan()
                    onScanAnother()
                }
            }
        }
        .navigationDestination(isPresented: $isShowingResults) {
            if let scanResult {
                ScanResultsView(
                    result: scanResult,
                    shouldAutoSearch: shouldAutoSearch,
                    onScanAnother: onScanAnother
                )
            }
        }
        .sheet(item: $cropTarget) { target in
            if photos.indices.contains(target.index) {
                CropEditorView(image: photos[target.index]) { updatedPhoto in
                    photos[target.index] = updatedPhoto
                }
            }
        }
        .task(id: backPhotoItem) {
            await loadBackPhoto()
        }
        .alert("Could not load photo", isPresented: $isPhotoErrorPresented) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("Try choosing a different image.")
        }
    }

    @ViewBuilder
    private func photoCard(at index: Int) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(index == 0 ? "Front photo" : "Back photo")
                .font(.headline)

            Image(uiImage: photos[index])
                .resizable()
                .scaledToFit()
                .frame(maxWidth: .infinity)
                .frame(maxHeight: 360)
                .background(Color.secondary.opacity(0.08))
                .clipShape(RoundedRectangle(cornerRadius: 16))
                .accessibilityLabel(index == 0 ? "Front product photo" : "Back product photo")

            HStack {
                Button("Crop and rotate") {
                    cropTarget = CropTarget(index: index)
                }
                .buttonStyle(.bordered)

                if photos.count > 1 {
                    Button("Remove", role: .destructive) {
                        photos.remove(at: index)
                    }
                    .buttonStyle(.bordered)
                }
            }
        }
    }

    @MainActor
    private func loadBackPhoto() async {
        guard let item = backPhotoItem else { return }
        do {
            guard let data = try await item.loadTransferable(type: Data.self),
                  let image = UIImage(data: data),
                  !Task.isCancelled else {
                if !Task.isCancelled {
                    isPhotoErrorPresented = true
                }
                return
            }
            photos.append(ImageProcessing.normalized(image))
            backPhotoItem = nil
        } catch is CancellationError {
            return
        } catch {
            isPhotoErrorPresented = true
        }
    }

    private func startScan() {
        guard !scanModel.phase.isRunning, !photos.isEmpty else { return }
        scanTask?.cancel()
        scanTask = Task {
            let result = await scanModel.scan(photos: photos, serverAddress: serverAddress)
            guard !Task.isCancelled, let result else { return }
            scanResult = result
            shouldAutoSearch = SearchQuality.shouldAutoSearch(result)
            isShowingResults = true
        }
    }

    private func cancelScan() {
        scanTask?.cancel()
        scanTask = nil
        if scanModel.phase.isRunning {
            scanModel.cancel()
        }
    }
}

private struct CropTarget: Identifiable {
    let index: Int
    var id: Int { index }
}
