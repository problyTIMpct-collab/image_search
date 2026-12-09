import AVFoundation
import PhotosUI
import SwiftUI
import UIKit

struct ContentView: View {
    @State private var selectedPhotoItem: PhotosPickerItem?
    @State private var selectedPhoto: UIImage?
    @State private var isLoadingPhoto = false
    @State private var isCameraPresented = false
    @State private var isScanFlowPresented = false
    @State private var activeAlert: HomeAlert?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    HStack(spacing: 16) {
                        Image("BeautyLensMark")
                            .resizable()
                            .scaledToFit()
                            .frame(width: 84, height: 84)
                            .accessibilityHidden(true)

                        VStack(alignment: .leading, spacing: 6) {
                            Text("BeautyLens")
                                .font(.largeTitle.bold())
                            Text("Find a product from its label.")
                                .font(.body)
                                .foregroundStyle(.secondary)
                        }
                    }

                    VStack(spacing: 12) {
                        Button {
                            Task {
                                await prepareCamera()
                            }
                        } label: {
                            Label("Take photo", systemImage: "camera.fill")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.large)

                        PhotosPicker(
                            selection: $selectedPhotoItem,
                            matching: .images,
                            photoLibrary: .shared()
                        ) {
                            if isLoadingPhoto {
                                ProgressView("Loading photo…")
                                    .frame(maxWidth: .infinity)
                            } else {
                                Label("Choose photo", systemImage: "photo.on.rectangle.angled")
                                    .frame(maxWidth: .infinity)
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.large)
                        .disabled(isLoadingPhoto)
                    }

                    if let selectedPhoto {
                        VStack(alignment: .leading, spacing: 12) {
                            Text("Photo selected")
                                .font(.headline)

                            Image(uiImage: selectedPhoto)
                                .resizable()
                                .scaledToFit()
                                .frame(maxWidth: .infinity)
                                .frame(maxHeight: 360)
                                .background(Color.secondary.opacity(0.08))
                                .clipShape(RoundedRectangle(cornerRadius: 16))
                                .accessibilityLabel("Selected cosmetic product photo")

                            Text("Review the photo, crop or rotate it, and scan the label.")
                                .font(.footnote)
                                .foregroundStyle(.secondary)

                            Button {
                                isScanFlowPresented = true
                            } label: {
                                Label("Continue to scan", systemImage: "text.viewfinder")
                                    .frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.borderedProminent)
                            .controlSize(.large)

                            Button {
                                self.selectedPhoto = nil
                                selectedPhotoItem = nil
                            } label: {
                                Label("Choose another photo", systemImage: "arrow.triangle.2.circlepath")
                            }
                            .buttonStyle(.bordered)
                        }
                    }

                    NavigationLink {
                        ServerSettingsView()
                    } label: {
                        Label("Server settings", systemImage: "server.rack")
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .buttonStyle(.bordered)
                }
                .frame(maxWidth: 560, alignment: .leading)
                .frame(maxWidth: .infinity)
                .padding()
            }
            .navigationTitle("BeautyLens")
            .navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $isCameraPresented) {
                CameraPicker(
                    onImagePicked: { image in
                        selectedPhoto = image
                        selectedPhotoItem = nil
                        isCameraPresented = false
                    },
                    onCancel: {
                        isCameraPresented = false
                    }
                )
                .ignoresSafeArea()
            }
            .fullScreenCover(isPresented: $isScanFlowPresented) {
                NavigationStack {
                    if let selectedPhoto {
                        ScanPreparationView(initialPhotos: [selectedPhoto]) {
                            self.selectedPhoto = nil
                            selectedPhotoItem = nil
                            isScanFlowPresented = false
                        }
                    } else {
                        Text("Choose a photo before scanning.")
                            .padding()
                    }
                }
            }
            .task(id: selectedPhotoItem) {
                await loadSelectedPhoto()
            }
            .alert(item: $activeAlert) { alert in
                switch alert {
                case .cameraAccessDenied:
                    Alert(
                        title: Text("Camera access is off"),
                        message: Text("Allow camera access in Settings to take a product photo. You can still choose a photo."),
                        primaryButton: .default(Text("Open Settings"), action: openAppSettings),
                        secondaryButton: .cancel(Text("Cancel"))
                    )
                case .cameraUnavailable:
                    Alert(
                        title: Text("Camera unavailable"),
                        message: Text("This device has no available camera. Choose a photo instead."),
                        dismissButton: .default(Text("OK"))
                    )
                case .photoLoadFailed:
                    Alert(
                        title: Text("Could not load photo"),
                        message: Text("Try choosing a different image."),
                        dismissButton: .default(Text("OK"))
                    )
                }
            }
        }
    }

    @MainActor
    private func prepareCamera() async {
        guard UIImagePickerController.isSourceTypeAvailable(.camera) else {
            activeAlert = .cameraUnavailable
            return
        }

        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            isCameraPresented = true
        case .notDetermined:
            isCameraPresented = await AVCaptureDevice.requestAccess(for: .video)
            if !isCameraPresented {
                activeAlert = .cameraAccessDenied
            }
        case .denied, .restricted:
            activeAlert = .cameraAccessDenied
        @unknown default:
            activeAlert = .cameraAccessDenied
        }
    }

    @MainActor
    private func loadSelectedPhoto() async {
        guard let item = selectedPhotoItem else { return }
        isLoadingPhoto = true
        defer { isLoadingPhoto = false }

        do {
            guard let data = try await item.loadTransferable(type: Data.self),
                  let image = UIImage(data: data),
                  !Task.isCancelled else {
                if !Task.isCancelled {
                    activeAlert = .photoLoadFailed
                }
                return
            }
            selectedPhoto = image
        } catch is CancellationError {
            return
        } catch {
            activeAlert = .photoLoadFailed
        }
    }

    private func openAppSettings() {
        guard let settingsURL = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(settingsURL)
    }
}

private enum HomeAlert: String, Identifiable {
    case cameraAccessDenied
    case cameraUnavailable
    case photoLoadFailed

    var id: String { rawValue }
}
