import AVFoundation
import SwiftUI
import UIKit
import VisionKit

/// סריקה: live barcode scanner (VisionKit) that opens the product screen for the scanned code.
///
/// Falls back to typed barcode entry when the device cannot scan (`DataScannerViewController
/// .isSupported == false`, e.g. the simulator or phones older than iPhone XS/XR), when camera
/// access is denied or restricted, and when the camera is temporarily unavailable. The camera
/// is paused while a product is shown, while another tab is selected, while the manual entry
/// sheet is open and while the app is not active.
struct ScanTab: View {
    @Environment(AppNavigation.self) private var navigation
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL

    @State private var cameraState: ScanCameraState = .checking
    @State private var isRequestingAccess = false
    @State private var path = NavigationPath()
    @State private var torch = TorchController()
    @State private var isManualEntryPresented = false
    @State private var scanCount = 0

    init() {}

    /// The camera runs only when the scanner is on screen and nothing covers it.
    private var isScanningActive: Bool {
        cameraState == .ready
            && path.isEmpty
            && navigation.selectedTab == .scan
            && scenePhase == .active
            && !isManualEntryPresented
    }

    var body: some View {
        NavigationStack(path: $path) {
            root
                .navigationTitle(AppTab.scan.title)
                .navigationBarTitleDisplayMode(.inline)
                .navigationDestination(for: ScanDestination.self) { destination in
                    ProductDetailView(barcode: destination.barcode)
                }
        }
        .sensoryFeedback(.success, trigger: scanCount)
        .sheet(isPresented: $isManualEntryPresented) {
            manualEntrySheet
        }
        .task {
            await refreshCameraState(requestAccess: navigation.selectedTab == .scan)
        }
        .onChange(of: navigation.selectedTab) { _, tab in
            guard tab == .scan else { return }
            Task { await refreshCameraState(requestAccess: true) }
        }
        .onChange(of: scenePhase) { _, phase in
            // Returning from Settings (camera permission) or from another app using the camera.
            guard phase == .active else { return }
            Task { await refreshCameraState(requestAccess: false) }
        }
        .onChange(of: isScanningActive) { _, isActive in
            if !isActive {
                torch.turnOff()
            }
        }
    }

    // MARK: Screens

    @ViewBuilder
    private var root: some View {
        switch cameraState {
        case .checking:
            ProgressView()
                .controlSize(.large)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .themeScreenBackground()
                .accessibilityLabel("בודקים גישה למצלמה")
        case .ready:
            scannerScreen
        case .notDetermined, .denied, .restricted, .unsupported, .unavailable:
            ManualBarcodeEntryView(
                notice: cameraState.notice,
                onNoticeAction: noticeAction(for: cameraState),
                onSubmit: showProduct
            )
        }
    }

    private var scannerScreen: some View {
        ZStack {
            Color.black
                .ignoresSafeArea()

            BarcodeScannerView(
                isActive: isScanningActive,
                onBarcode: handleScanned,
                onUnavailable: handleScannerUnavailable
            )
            .ignoresSafeArea()
            .accessibilityLabel("מצלמה לסריקת ברקוד")

            VStack {
                Spacer()
                scannerControls
            }
        }
        .toolbarBackground(.visible, for: .navigationBar)
        .toolbarBackground(.visible, for: .tabBar)
    }

    private var scannerControls: some View {
        VStack(spacing: Theme.Spacing.m) {
            Text("כוונו את המצלמה לברקוד שעל האריזה")
                .font(Theme.Typography.callout.weight(.semibold))
                .foregroundStyle(Color.white)
                .multilineTextAlignment(.center)
                .padding(.horizontal, Theme.Spacing.l)
                .padding(.vertical, Theme.Spacing.s)
                .background(Capsule().fill(Color.black.opacity(0.6)))
                .accessibilityAddTraits(.isStaticText)

            HStack(spacing: Theme.Spacing.m) {
                if torch.isSupported {
                    torchButton
                }
                Button {
                    isManualEntryPresented = true
                } label: {
                    Label("הקלדת ברקוד", systemImage: "keyboard")
                        .font(Theme.Typography.bodyEmphasis)
                        .padding(.horizontal, Theme.Spacing.l)
                        .frame(minHeight: 52)
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .foregroundStyle(Color.white)
                .background(Capsule().fill(Color.black.opacity(0.6)))
            }
        }
        .padding(.horizontal, Theme.Spacing.screen)
        .padding(.bottom, Theme.Spacing.l)
    }

    private var torchButton: some View {
        Button {
            torch.toggle()
        } label: {
            Image(systemName: torch.isOn ? "flashlight.on.fill" : "flashlight.off.fill")
                .font(Font.system(.title3, design: .default, weight: .semibold))
                .frame(width: 52, height: 52)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(torch.isOn ? Theme.Colors.onAccent : Color.white)
        .background(Circle().fill(torch.isOn ? Theme.Colors.accent : Color.black.opacity(0.6)))
        .accessibilityLabel(torch.isOn ? "כיבוי פנס" : "הדלקת פנס")
        .accessibilityAddTraits(torch.isOn ? .isSelected : [])
    }

    private var manualEntrySheet: some View {
        NavigationStack {
            ManualBarcodeEntryView(autoFocus: true, onSubmit: { barcode in
                isManualEntryPresented = false
                showProduct(barcode)
            })
            .navigationTitle("הקלדת ברקוד")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("ביטול") {
                        isManualEntryPresented = false
                    }
                }
            }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .environment(\.layoutDirection, .rightToLeft)
        .environment(\.locale, AppLocale.hebrew)
    }

    // MARK: Actions

    private func handleScanned(_ barcode: String) {
        guard path.isEmpty, navigation.selectedTab == .scan, !isManualEntryPresented else { return }
        scanCount += 1
        showProduct(barcode)
    }

    private func showProduct(_ barcode: String) {
        torch.turnOff()
        path.append(ScanDestination(barcode: barcode))
    }

    private func handleScannerUnavailable(_ reason: DataScannerViewController.ScanningUnavailable?) {
        torch.turnOff()
        switch reason {
        case .unsupported?:
            cameraState = .unsupported
        case .cameraRestricted?:
            // Access was revoked or restricted while scanning; show the matching explanation.
            let current = Self.currentCameraState()
            cameraState = current == .ready ? .restricted : current
        default:
            cameraState = .unavailable
        }
    }

    private func noticeAction(for state: ScanCameraState) -> (() -> Void)? {
        switch state {
        case .notDetermined:
            return { Task { await refreshCameraState(requestAccess: true) } }
        case .denied:
            return openAppSettings
        case .unavailable:
            return { Task { await refreshCameraState(requestAccess: false) } }
        case .checking, .ready, .restricted, .unsupported:
            return nil
        }
    }

    private func openAppSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        openURL(url)
    }

    /// Order matters: `isAvailable` is false until access is granted, so the permission prompt
    /// has to come before the availability check.
    @MainActor
    private func refreshCameraState(requestAccess: Bool) async {
        guard !isRequestingAccess else { return }
        var state = Self.currentCameraState()
        if state == .notDetermined && requestAccess {
            isRequestingAccess = true
            cameraState = .checking
            _ = await AVCaptureDevice.requestAccess(for: .video)
            isRequestingAccess = false
            state = Self.currentCameraState()
        }
        if cameraState != state {
            cameraState = state
        }
    }

    @MainActor
    private static func currentCameraState() -> ScanCameraState {
        guard DataScannerViewController.isSupported else { return .unsupported }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            return DataScannerViewController.isAvailable ? .ready : .unavailable
        case .notDetermined:
            return .notDetermined
        case .denied:
            return .denied
        case .restricted:
            return .restricted
        @unknown default:
            return .unavailable
        }
    }
}

// MARK: - Private types

/// Navigation value for the scan stack (a wrapper so it never collides with `String`
/// destinations registered by the product screen).
private struct ScanDestination: Hashable {
    let barcode: String
}

private enum ScanCameraState: Equatable {
    /// Looking up permission / waiting for the system permission prompt.
    case checking
    /// Camera authorized and the scanner can run.
    case ready
    /// The user has not been asked for camera access yet.
    case notDetermined
    case denied
    /// Blocked by Screen Time or device management.
    case restricted
    /// The device cannot run DataScanner (no A12+ chip, simulator).
    case unsupported
    /// Authorized but the camera cannot be used right now.
    case unavailable

    var notice: ScanNotice? {
        switch self {
        case .checking, .ready:
            return nil
        case .notDetermined:
            return ScanNotice(
                systemImage: "camera",
                title: "סריקת ברקוד במצלמה",
                message: "כדי לסרוק ברקוד צריך לאשר לאפליקציה גישה למצלמה. המצלמה משמשת רק לקריאת הברקוד.",
                actionTitle: "אישור גישה למצלמה",
                actionSystemImage: "camera.fill"
            )
        case .denied:
            return ScanNotice(
                systemImage: "camera",
                title: "אין גישה למצלמה",
                message: "כדי לסרוק ברקודים, פתחו את ההגדרות, הפעילו את המתג „מצלמה” וחזרו לכאן. בינתיים אפשר להקליד את מספר הברקוד.",
                actionTitle: "פתיחת ההגדרות",
                actionSystemImage: "gearshape"
            )
        case .restricted:
            return ScanNotice(
                systemImage: "lock",
                title: "הגישה למצלמה חסומה",
                message: "המצלמה חסומה במכשיר הזה (הגבלות זמן מסך או ניהול מכשיר), ולכן אי אפשר לסרוק. אפשר להקליד את מספר הברקוד."
            )
        case .unsupported:
            return ScanNotice(
                systemImage: "barcode.viewfinder",
                title: "אין סריקה במצלמה במכשיר הזה",
                message: "סריקת ברקוד במצלמה דורשת iPhone XS או XR ומעלה. אפשר להקליד את מספר הברקוד ולקבל את כל המחירים."
            )
        case .unavailable:
            return ScanNotice(
                systemImage: "exclamationmark.triangle",
                title: "המצלמה לא זמינה כרגע",
                message: "ייתכן שאפליקציה אחרת משתמשת במצלמה. נסו שוב בעוד רגע, או הקלידו את מספר הברקוד.",
                actionTitle: "ניסיון חוזר",
                actionSystemImage: "arrow.clockwise"
            )
        }
    }
}
