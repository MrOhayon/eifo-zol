import AVFoundation
import Observation

/// Flashlight for scanning in dim aisles. `DataScannerViewController` has no torch API, so this
/// drives the back wide-angle camera directly; the torch only lights while the scanner's
/// capture session is running.
@MainActor
@Observable
final class TorchController {
    /// The device has a torch at all (hide the button otherwise).
    private(set) var isSupported: Bool
    private(set) var isOn = false

    init() {
        isSupported = Self.device?.hasTorch == true
    }

    func toggle() {
        setOn(!isOn)
    }

    /// Call whenever scanning stops: iOS turns the torch off with the capture session, and the
    /// button must not keep showing "on".
    func turnOff() {
        guard isOn else { return }
        setOn(false)
    }

    private func setOn(_ on: Bool) {
        guard let device = Self.device, device.hasTorch else {
            isOn = false
            return
        }
        do {
            try device.lockForConfiguration()
            defer { device.unlockForConfiguration() }
            if on {
                guard device.isTorchAvailable else {
                    isOn = false
                    return
                }
                try device.setTorchModeOn(level: AVCaptureDevice.maxAvailableTorchLevel)
            } else if device.torchMode != .off {
                device.torchMode = .off
            }
            isOn = on
        } catch {
            isOn = false
        }
    }

    private static var device: AVCaptureDevice? {
        AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back)
    }
}
