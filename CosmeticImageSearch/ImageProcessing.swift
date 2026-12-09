import UIKit

enum ImageProcessingError: Error, LocalizedError {
    case imageCouldNotBePrepared
    case cropCouldNotBeApplied

    var errorDescription: String? {
        switch self {
        case .imageCouldNotBePrepared:
            return "The selected photo could not be prepared."
        case .cropCouldNotBeApplied:
            return "The crop could not be applied. Try a larger crop area."
        }
    }
}

enum ImageProcessing {
    static let maximumDimension: CGFloat = 2048

    static func normalized(_ image: UIImage) -> UIImage {
        guard image.imageOrientation != .up else { return image }
        let format = UIGraphicsImageRendererFormat()
        format.scale = image.scale
        let renderer = UIGraphicsImageRenderer(size: image.size, format: format)
        return renderer.image { _ in
            image.draw(in: CGRect(origin: .zero, size: image.size))
        }
    }

    static func rotatedClockwise(_ image: UIImage) -> UIImage {
        let upright = normalized(image)
        let outputSize = CGSize(width: upright.size.height, height: upright.size.width)
        let format = UIGraphicsImageRendererFormat()
        format.scale = upright.scale
        let renderer = UIGraphicsImageRenderer(size: outputSize, format: format)
        return renderer.image { context in
            context.cgContext.translateBy(x: outputSize.width / 2, y: outputSize.height / 2)
            context.cgContext.rotate(by: .pi / 2)
            upright.draw(
                in: CGRect(
                    x: -upright.size.width / 2,
                    y: -upright.size.height / 2,
                    width: upright.size.width,
                    height: upright.size.height
                )
            )
        }
    }

    static func cropped(_ image: UIImage, normalizedRect: CGRect) throws -> UIImage {
        let upright = normalized(image)
        guard let cgImage = upright.cgImage else {
            throw ImageProcessingError.cropCouldNotBeApplied
        }

        let bounds = CGRect(
            x: 0,
            y: 0,
            width: CGFloat(cgImage.width),
            height: CGFloat(cgImage.height)
        )
        let cropRect = CGRect(
            x: normalizedRect.minX * bounds.width,
            y: normalizedRect.minY * bounds.height,
            width: normalizedRect.width * bounds.width,
            height: normalizedRect.height * bounds.height
        )
        .integral
        .intersection(bounds)

        guard cropRect.width >= 1,
              cropRect.height >= 1,
              let croppedImage = cgImage.cropping(to: cropRect) else {
            throw ImageProcessingError.cropCouldNotBeApplied
        }
        return UIImage(cgImage: croppedImage, scale: upright.scale, orientation: .up)
    }

    static func jpegData(for image: UIImage) throws -> Data {
        let upright = normalized(image)
        guard let cgImage = upright.cgImage else {
            throw ImageProcessingError.imageCouldNotBePrepared
        }

        let largestDimension = CGFloat(max(cgImage.width, cgImage.height))
        let scale = min(1, maximumDimension / largestDimension)
        let outputSize = CGSize(
            width: max(1, (CGFloat(cgImage.width) * scale).rounded(.down)),
            height: max(1, (CGFloat(cgImage.height) * scale).rounded(.down))
        )
        let pixelImage = UIImage(cgImage: cgImage, scale: 1, orientation: .up)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let renderer = UIGraphicsImageRenderer(size: outputSize, format: format)
        let resized = renderer.image { _ in
            pixelImage.draw(in: CGRect(origin: .zero, size: outputSize))
        }
        guard let data = resized.jpegData(compressionQuality: 0.88) else {
            throw ImageProcessingError.imageCouldNotBePrepared
        }
        return data
    }
}
