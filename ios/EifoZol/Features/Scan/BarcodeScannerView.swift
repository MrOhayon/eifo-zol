import SwiftUI
import Vision
import VisionKit

/// Live barcode scanner: VisionKit `DataScannerViewController` wrapped for SwiftUI.
///
/// The camera runs only while `isActive` is true; the parent turns it off while a product is
/// shown, while another tab is selected and while the app is in the background.
/// `onBarcode` fires once per recognized barcode (already normalized, see `ScannedBarcode`).
/// After a pause the same code is ignored until it leaves the frame or a short cooldown passes,
/// so popping back from the product screen does not push it again. Tapping a highlighted
/// barcode always delivers it.
struct BarcodeScannerView: UIViewControllerRepresentable {
    var isActive: Bool
    var onBarcode: (String) -> Void
    /// Scanning could not start or stopped working (`nil` when the error was not a
    /// `ScanningUnavailable`).
    var onUnavailable: (DataScannerViewController.ScanningUnavailable?) -> Void

    /// Retail barcodes printed on Israeli supermarket products.
    static let symbologies: [VNBarcodeSymbology] = [.ean13, .ean8, .upce, .code128]

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(
            recognizedDataTypes: [.barcode(symbologies: Self.symbologies)],
            qualityLevel: .balanced,
            recognizesMultipleItems: false,
            isHighFrameRateTrackingEnabled: false,
            isPinchToZoomEnabled: true,
            isGuidanceEnabled: true,
            isHighlightingEnabled: true
        )
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) {
        context.coordinator.parent = self
        context.coordinator.apply(isActive: isActive, to: scanner)
    }

    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Coordinator) {
        if scanner.isScanning {
            scanner.stopScanning()
        }
        scanner.delegate = nil
    }

    @MainActor
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        var parent: BarcodeScannerView

        /// Minimum time between two deliveries, so a burst of frames yields one push.
        private let deliveryInterval: TimeInterval = 1.5
        /// How long after a restart the last delivered code stays ignored (unless it leaves the frame).
        private let repeatCooldown: TimeInterval = 1.5

        private var lastDeliveredCode: String?
        private var lastDeliveryAt: Date = .distantPast
        private var suppressedCode: String?
        private var suppressedUntil: Date = .distantPast
        private var didReportUnavailable = false

        init(parent: BarcodeScannerView) {
            self.parent = parent
        }

        /// Starts or stops the camera to match `isActive`. Safe to call on every SwiftUI update.
        func apply(isActive: Bool, to scanner: DataScannerViewController) {
            if isActive {
                guard !scanner.isScanning, !didReportUnavailable else { return }
                do {
                    try scanner.startScanning()
                    suppressedCode = lastDeliveredCode
                    suppressedUntil = Date().addingTimeInterval(repeatCooldown)
                } catch {
                    reportUnavailable(error as? DataScannerViewController.ScanningUnavailable)
                }
            } else if scanner.isScanning {
                scanner.stopScanning()
            }
        }

        // MARK: DataScannerViewControllerDelegate

        func dataScanner(
            _ dataScanner: DataScannerViewController,
            didAdd addedItems: [RecognizedItem],
            allItems: [RecognizedItem]
        ) {
            for item in addedItems where deliver(item, force: false) {
                return
            }
        }

        func dataScanner(_ dataScanner: DataScannerViewController, didTapOn item: RecognizedItem) {
            _ = deliver(item, force: true)
        }

        func dataScanner(
            _ dataScanner: DataScannerViewController,
            didRemove removedItems: [RecognizedItem],
            allItems: [RecognizedItem]
        ) {
            guard let suppressed = suppressedCode else { return }
            if removedItems.contains(where: { Self.code(of: $0) == suppressed }) {
                suppressedCode = nil
            }
        }

        func dataScanner(
            _ dataScanner: DataScannerViewController,
            becameUnavailableWithError error: DataScannerViewController.ScanningUnavailable
        ) {
            reportUnavailable(error)
        }

        // MARK: Private

        /// Delivers a recognized barcode to the parent. Returns true when it was delivered.
        private func deliver(_ item: RecognizedItem, force: Bool) -> Bool {
            guard let code = Self.code(of: item) else { return false }
            let now = Date()
            if !force {
                guard now.timeIntervalSince(lastDeliveryAt) >= deliveryInterval else { return false }
                if code == suppressedCode, now < suppressedUntil { return false }
            }
            lastDeliveredCode = code
            lastDeliveryAt = now
            suppressedCode = nil
            parent.onBarcode(code)
            return true
        }

        private func reportUnavailable(_ reason: DataScannerViewController.ScanningUnavailable?) {
            guard !didReportUnavailable else { return }
            didReportUnavailable = true
            let handler = parent.onUnavailable
            // Never mutate SwiftUI state from inside updateUIViewController.
            Task { @MainActor in
                handler(reason)
            }
        }

        private static func code(of item: RecognizedItem) -> String? {
            guard case .barcode(let barcode) = item, let payload = barcode.payloadStringValue else {
                return nil
            }
            return ScannedBarcode.normalize(payload, symbology: barcode.observation.symbology)
        }
    }
}

/// Barcode values as the API expects them (`products.barcode` = the ItemCode, leading zeros kept).
enum ScannedBarcode {
    /// Shortest and longest code accepted from manual entry.
    static let manualLengthRange = 4...14
    /// Shortest numeric Code 128 payload treated as a product code.
    static let minimumCode128Length = 8

    /// Normalizes a camera payload: trims whitespace and accepts digits only. EAN/UPC are numeric
    /// by definition; Code 128 is limited to numeric payloads so shelf and shipping labels with
    /// text are ignored. Returns nil for anything that cannot be a product code.
    static func normalize(_ payload: String, symbology: VNBarcodeSymbology) -> String? {
        let trimmed = payload.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              trimmed.count <= manualLengthRange.upperBound,
              trimmed.allSatisfy(isASCIIDigit) else {
            return nil
        }
        switch symbology {
        case .ean13:
            return trimmed.count == 13 ? trimmed : nil
        case .ean8:
            return trimmed.count == 8 ? trimmed : nil
        case .upce:
            return (6...8).contains(trimmed.count) ? trimmed : nil
        default:
            // Code 128: short numeric codes are usually shelf or price labels, not products.
            return trimmed.count >= minimumCode128Length ? trimmed : nil
        }
    }

    /// Keeps only digits from typed or pasted text (decimal digits of any script become ASCII),
    /// capped at the longest accepted length.
    static func digitsOnly(_ text: String) -> String {
        var digits = ""
        for character in text {
            guard character.isNumber, let value = character.wholeNumberValue, (0...9).contains(value) else {
                continue
            }
            digits.append(String(value))
            if digits.count == manualLengthRange.upperBound { break }
        }
        return digits
    }

    /// Whether a typed code can be looked up.
    static func isValidManual(_ digits: String) -> Bool {
        manualLengthRange.contains(digits.count) && digits.allSatisfy(isASCIIDigit)
    }

    private static func isASCIIDigit(_ character: Character) -> Bool {
        character.isASCII && character.isNumber
    }
}
