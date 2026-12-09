import SwiftUI
import UIKit

struct CropEditorView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var image: UIImage
    @State private var cropScale: Double = 1
    @State private var cropCenter = CGPoint(x: 0.5, y: 0.5)
    @State private var cropErrorMessage: String?

    let onComplete: (UIImage) -> Void

    init(image: UIImage, onComplete: @escaping (UIImage) -> Void) {
        _image = State(initialValue: ImageProcessing.normalized(image))
        self.onComplete = onComplete
    }

    private var cropRect: CGRect {
        let size = CGFloat(cropScale)
        let originX = min(max(cropCenter.x - size / 2, 0), 1 - size)
        let originY = min(max(cropCenter.y - size / 2, 0), 1 - size)
        return CGRect(x: originX, y: originY, width: size, height: size)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                GeometryReader { geometry in
                    let imageRect = aspectFitRect(image.size, in: geometry.size)
                    ZStack {
                        Color.black.opacity(0.06)
                        Image(uiImage: image)
                            .resizable()
                            .scaledToFit()
                            .frame(width: geometry.size.width, height: geometry.size.height)
                        CropSelectionOverlay(
                            containerSize: geometry.size,
                            imageRect: imageRect,
                            cropRect: cropRect,
                            onCenterChange: { cropCenter = $0 }
                        )
                    }
                }
                .frame(maxHeight: 420)
                .clipShape(RoundedRectangle(cornerRadius: 16))

                Text("Drag the crop box to position it. Reduce its size to crop.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)

                VStack(alignment: .leading, spacing: 8) {
                    Text("Crop size")
                        .font(.subheadline.weight(.medium))
                    Slider(value: $cropScale, in: 0.25...1)
                        .accessibilityLabel("Crop size")
                }

                HStack {
                    Button {
                        image = ImageProcessing.rotatedClockwise(image)
                        cropScale = 1
                        cropCenter = CGPoint(x: 0.5, y: 0.5)
                    } label: {
                        Label("Rotate 90°", systemImage: "rotate.right")
                    }
                    .buttonStyle(.bordered)

                    Spacer()

                    Button("Use photo") {
                        applyCrop()
                    }
                    .buttonStyle(.borderedProminent)
                }
                Spacer(minLength: 0)
            }
            .padding()
            .navigationTitle("Crop and rotate")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") {
                        dismiss()
                    }
                }
            }
            .alert(
                "Could not crop photo",
                isPresented: Binding(
                    get: { cropErrorMessage != nil },
                    set: { if !$0 { cropErrorMessage = nil } }
                )
            ) {
                Button("OK", role: .cancel) {
                    cropErrorMessage = nil
                }
            } message: {
                Text(cropErrorMessage ?? "Try a larger crop area.")
            }
        }
    }

    private func applyCrop() {
        do {
            let croppedImage = try ImageProcessing.cropped(image, normalizedRect: cropRect)
            onComplete(croppedImage)
            dismiss()
        } catch {
            cropErrorMessage = error.localizedDescription
        }
    }

    private func aspectFitRect(_ imageSize: CGSize, in containerSize: CGSize) -> CGRect {
        guard imageSize.width > 0,
              imageSize.height > 0,
              containerSize.width > 0,
              containerSize.height > 0 else {
            return .zero
        }
        let scale = min(
            containerSize.width / imageSize.width,
            containerSize.height / imageSize.height
        )
        let fittedSize = CGSize(
            width: imageSize.width * scale,
            height: imageSize.height * scale
        )
        return CGRect(
            x: (containerSize.width - fittedSize.width) / 2,
            y: (containerSize.height - fittedSize.height) / 2,
            width: fittedSize.width,
            height: fittedSize.height
        )
    }
}

private struct CropSelectionOverlay: View {
    let containerSize: CGSize
    let imageRect: CGRect
    let cropRect: CGRect
    let onCenterChange: (CGPoint) -> Void

    @State private var dragStartCenter: CGPoint?

    var body: some View {
        let box = CGRect(
            x: imageRect.minX + cropRect.minX * imageRect.width,
            y: imageRect.minY + cropRect.minY * imageRect.height,
            width: cropRect.width * imageRect.width,
            height: cropRect.height * imageRect.height
        )
        let center = CGPoint(x: cropRect.midX, y: cropRect.midY)

        ZStack {
            Path { path in
                path.addRect(CGRect(origin: .zero, size: containerSize))
                path.addRect(box)
            }
            .fill(.black.opacity(0.48), style: FillStyle(eoFill: true))

            Rectangle()
                .stroke(.white, lineWidth: 2)
                .frame(width: box.width, height: box.height)
                .position(x: box.midX, y: box.midY)

            ForEach(0..<4, id: \.self) { index in
                Circle()
                    .fill(.white)
                    .frame(width: 10, height: 10)
                    .position(handlePosition(index, in: box))
            }

            Rectangle()
                .fill(.clear)
                .frame(width: box.width, height: box.height)
                .contentShape(Rectangle())
                .position(x: box.midX, y: box.midY)
                .gesture(
                    DragGesture(minimumDistance: 1)
                        .onChanged { value in
                            if dragStartCenter == nil {
                                dragStartCenter = center
                            }
                            guard let start = dragStartCenter else { return }
                            let halfWidth = cropRect.width / 2
                            let halfHeight = cropRect.height / 2
                            let nextCenter = CGPoint(
                                x: min(
                                    max(start.x + value.translation.width / imageRect.width, halfWidth),
                                    1 - halfWidth
                                ),
                                y: min(
                                    max(start.y + value.translation.height / imageRect.height, halfHeight),
                                    1 - halfHeight
                                )
                            )
                            onCenterChange(nextCenter)
                        }
                        .onEnded { _ in
                            dragStartCenter = nil
                        }
                )
        }
        .frame(width: containerSize.width, height: containerSize.height)
    }

    private func handlePosition(_ index: Int, in box: CGRect) -> CGPoint {
        switch index {
        case 0:
            return CGPoint(x: box.minX, y: box.minY)
        case 1:
            return CGPoint(x: box.maxX, y: box.minY)
        case 2:
            return CGPoint(x: box.minX, y: box.maxY)
        default:
            return CGPoint(x: box.maxX, y: box.maxY)
        }
    }
}
